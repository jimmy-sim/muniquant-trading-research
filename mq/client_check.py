"""Offline integration check. Requires a reviewed copy of the organizer client.

Both transports are in memory. The optional benchmark injects fixed delays
locally and measures elapsed time to the mock HTTP handler.
"""
import argparse
from datetime import date
import json
import logging
from statistics import median
from time import monotonic, sleep

from .execution import Execution, at_hour, ms


class Feed:
    def __init__(self, interval):
        self.interval = interval
        self.rows = iter(self.frames())
        self.signal_time = None

    def send(self, _):
        pass

    def recv(self):
        return next(self.rows)

    def close(self):
        pass

    def frames(self):
        yield json.dumps(dict(type="auth", ok=True, name="fixture"))
        yield json.dumps(dict(type="snapshot", state="ready", round=1, seq=0))
        start = monotonic()
        for i in range(5):
            if self.interval:
                sleep(max(0, start + i * self.interval - monotonic()))
            msg = json.dumps(dict(type="tick", state="running", step=i, seq=i+1, round=1,
                                  qualifier={"bar": f"2026-03-02 {15+i}:00"},
                                  bid=999, mid=1000, ask=1001))
            if i == 4:
                self.signal_time = monotonic()
            yield msg
        yield json.dumps(dict(type="finished"))


def run_once(early, *, measure=False, lose_reply=False, account_only=False):
    import httpx
    from muniquant_client import Client, Rejected

    feed = Feed(.5 if early and measure else 0)
    payloads, times, journal = [], [], []
    reads = fills = 0

    def handler(request):
        nonlocal reads, fills
        if request.method == "GET" and request.url.path == "/account":
            reads += 1
            if measure and reads > 1:
                sleep(.777 if reads == 2 else .260)
            account = dict(position=fills, equity=1e6, position_limit=20, max_clip=5,
                           open_orders=[], stop=None, take_profit=None)
            if not account_only:
                account["bot"] = dict(position=fills)
            return httpx.Response(200, json=account)
        assert request.method == "POST" and request.url.path == "/orders"
        times.append(ms(monotonic() - feed.signal_time))
        body = json.loads(request.content)
        assert (body["side"], body["qty"], body["type"]) == ("buy", 1, "market")
        assert body["request_id"]
        payloads.append(body)
        if len(payloads) == 1:
            fills += 1
            if lose_reply:
                raise httpx.ReadTimeout("Injected lost reply")
        else:
            assert payloads[0] == body
        if measure:
            sleep(.261)
        return httpx.Response(200, json=dict(filled=1, resting=0, fills=[dict(qty=1, price=1001)]))

    def decide(msg, lots):
        return (1, "synthetic") if msg["step"] == 4 else (None, "hold")

    plan = at_hour(19, eligible=lambda bar, lots: True)

    def record(kind, **values):
        journal.append(json.dumps(dict(kind=kind, **values)))

    url = "https://offline.invalid"
    with httpx.Client(transport=httpx.MockTransport(handler), base_url=url) as http:
        with Client(url, "offline-fixture", http=http, connect=lambda _: feed, sleep=lambda _: None) as c:
            day = date(2026, 3, 2)
            engine = Execution(c, record, first=day, last=day, solo=early or account_only,
                               account_only=account_only,
                               version="transport-test", rejected=Rejected)
            engine.run(decide, plan=plan if early else None)
    assert (reads, fills, len(payloads)) == (3, 1, 2 if lose_reply else 1)
    assert "offline-fixture" not in str(journal)
    records = [json.loads(line) for line in journal]
    assert records[-1] == {"kind": "finished", "last_verified_lots": 1,
                           "terminal": "finished", "last_step": 4}
    assert [r["position"] for r in records if r["kind"] == "confirmed"] == [1]
    if account_only:
        assert records[0]["scope"] == "team" and all("own" not in r for r in records)
    else:
        assert [r["own"] for r in records if r["kind"] == "confirmed"] == [1]
    source = next(r["source"] for r in records if r["kind"] == "intent")
    if measure and early:
        assert source == "ready"
    return times[0]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--benchmark", action="store_true", help="five pairs, about 20 seconds")
    args = p.parse_args()
    # The timeout below is intentional and the mock never leaves this process.
    logging.getLogger("muniquant_client").setLevel(logging.ERROR)
    run_once(False)
    run_once(True)
    run_once(True, lose_reply=True)
    run_once(False, account_only=True)
    run_once(False, account_only=True, lose_reply=True)
    print("Offline client passed for bot and personal access. One fill per lost-reply test.")
    if args.benchmark:
        print("Local mock only. 777 ms read, 261 ms reply, 260 ms confirmation injected.")
        results = {False: [], True: []}
        for i in range(5):
            for early in (bool(i % 2), not bool(i % 2)):
                results[early].append(run_once(early, measure=True))
        for early, times in results.items():
            print("Scheduled" if early else "Synchronous", "tick to mock order ms", times,
                  "median", median(times))


if __name__ == "__main__":
    main()
