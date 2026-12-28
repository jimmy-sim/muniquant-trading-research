"""One-round, single-writer market execution. No connection or keys here.

Inject the organizer's Client, Rejected exception and a private record callback.
Only the feed thread chooses targets or submits orders. An optional worker
checks lots ahead of one scheduled bar or a short, explicitly enabled
window. No strategy or news runs ahead.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from time import monotonic


class Halt(RuntimeError):
    """Stop submitting. Check the actual position separately."""


class _Expired(Halt):
    """A local deadline passed before the client received any order."""


def numbers(row, *names):
    return {k: row[k] for k in names if type(row.get(k)) in (float, int)
            and isfinite(row[k])}


def bar_time(msg):
    try:
        value = datetime.fromisoformat(msg["qualifier"]["bar"])
    except (KeyError, TypeError, ValueError):
        return None
    if not 8 <= value.hour <= 19 or value.minute or value.second or value.microsecond:
        return None
    return value.replace(tzinfo=None)


@dataclass(frozen=True)
class Check:
    start: float
    end: float
    fields: dict
    account_only: bool = False

    def verify(self, lots):
        if self.fields["position"] != lots or (not self.account_only and self.fields["own"] != lots):
            raise Halt("Unexpected bot or team lots")
        return self


@dataclass(frozen=True)
class Plan:
    step: int
    bar: datetime
    job: Future
    started: int


def advance(bar, count):
    """Advance through the 12-hour weekday calendar, including Friday's close."""
    for _ in range(count):
        if bar.hour == 19:
            bar = bar.replace(hour=8) + timedelta(days=3 if bar.weekday() == 4 else 1)
        else:
            bar += timedelta(hours=1)
    return bar


def ms(seconds):
    return round(1000 * seconds, 3)


def at_hour(hour, *, eligible, lead=4):
    """Prepare for one simulated close. Eligibility sees only this bar and lots."""
    if (type(hour) is not int or type(lead) is not int or not 1 <= lead <= 4
            or not 8 <= hour - lead < hour <= 19):
        raise ValueError("Cannot prepare within this trading day")

    def schedule(bar, lots):
        if bar.hour == hour - lead and eligible(bar, lots):
            return lead
        return None
    return schedule


class Execution:
    """Run once, from a verified flat account. Default to synchronous checks.

    decide(tick, confirmed_lots) -> (signed target or None, short reason code)
    plan(bar_datetime, confirmed_lots) -> bars until decision or None.
    With rolling=True only, the next 1..lead bars may consume the check once.
    A plan is just a read hint. It cannot create, size or time an order.
    By default, require a bot position distinct from the team's position.
    Personal-key mode requires explicit exclusive control and fresh reads.
    No missing field, key error or rejection can switch between the two.
    With exclusive control, flatten_on_expiry can drop a stale entry and
    separately verify an exit. A stateful strategy must reset on self.gap.
    """

    # Local bounds, in wall seconds. Both must hold at use. One bar is 0.5s.
    MAX_READ_AGE = 3.0
    MAX_RESULT_AGE = 2.0
    MAX_DECISION_AGE = 2.0
    BAR_SECONDS = 0.5

    def __init__(self, client, record, *, rejected, first, last, version,
                 solo=False, lot_cap=1, now=monotonic, rolling=False, account_only=False,
                 flatten_on_expiry=False):
        if type(lot_cap) is not int or not 1 <= lot_cap <= 20 or first > last:
            raise ValueError("Invalid position cap or session dates")
        self.client, self.record, self.now = client, record, now
        if type(rolling) is not bool or (rolling and solo is not True):
            raise ValueError("Rolling reads require explicit sole control")
        if type(account_only) is not bool or (account_only and (solo is not True or rolling)):
            raise ValueError("Personal access requires sole control and fresh checks")
        if type(flatten_on_expiry) is not bool or (flatten_on_expiry and solo is not True):
            raise ValueError("Expiry exits require explicit sole control")
        self.flatten_on_expiry = flatten_on_expiry
        self.drain_since = None
        self.drain_through = -1
        self.account_only = account_only
        self.rolling, self.read_lead = rolling, 0
        self.rejected, self.solo, self.lot_cap = rejected, solo, lot_cap
        self.first, self.last, self.version = first, last, version
        self.lots = 0
        self.pending = None
        self.last_step = self.last_bar = self.round_id = self.feed_name = None
        self.gap = self.retry_exit = self.used = False
        self.actions = deque(maxlen=5)

    def _read(self):
        start = self.now()
        a = self.client.account()
        end = self.now()
        if not isinstance(a, dict):
            raise Halt("Incomplete account or limits")
        bot = a.get("bot")
        if self.account_only:
            if "bot" in a:
                raise Halt("Expected personal access, found a bot field")
        elif not isinstance(bot, dict) or type(bot.get("position")) is not int:
            raise Halt("Bot position unavailable")
        data = numbers(a, "position", "equity", "cash", "trades", "pnl",
                       "completed_trades", "max_clip", "position_limit")
        if ("equity" not in data or type(data.get("position")) is not int
                or any(type(data.get(k)) is not int or data[k] < 1
                       for k in ("max_clip", "position_limit"))):
            raise Halt("Incomplete account or limits")
        if a.get("open_orders") or a.get("stop") or a.get("take_profit"):
            raise Halt("Unexpected resting orders or protection")
        if not self.account_only:
            data["own"] = bot["position"]
        return Check(start, end, data, account_only=self.account_only)

    def _discard(self):
        # Drain an already-running read before a different REST call. A stale
        # position mismatch is still a stop signal, never a reason to trade.
        plan, self.pending = self.pending, None
        if plan and not plan.job.cancel():
            plan.job.result().verify(self.lots)

    def _disconnect(self, _):
        self.gap = True
        self.record("disconnect")
        self._discard()

    def _before(self, step, bar):
        plan = self.pending
        self.read_lead = 0
        expired = {}
        if (plan and not self.retry_exit and plan.started < step <= plan.step and
                (self.rolling or step == plan.step) and advance(bar, plan.step-step) == plan.bar):
            self.pending = None
            source = "ready" if plan.job.done() else "wait"
            check = plan.job.result().verify(self.lots)
            now = self.now()
            if (now - check.start <= self.MAX_READ_AGE and
                    now - check.end <= self.MAX_RESULT_AGE):
                self.read_lead = step - plan.started
                return check, source, expired
            # Keep only the original timing. The replacement check supplies
            # all permissions, account fields and risk limits for the order.
            expired = dict(expired_read_ms=ms(check.end - check.start),
                           expired_age_ms=ms(now - check.end),
                           expired_lead=step - plan.started)
            source = "expired"
        else:
            self._discard()
            source = "fresh"
        return self._read().verify(self.lots), source, expired

    def _auth(self):
        if not self.client.feed_account:
            raise Halt("Feed authentication missing")
        if self.feed_name is None:
            self.feed_name = self.client.feed_account
        if self.client.feed_account != self.feed_name:
            raise Halt("Feed identity changed")

    def _guard(self, tick, target, check, received):
        a = check.fields
        self._auth()
        if abs(target - self.lots) > min(5, a["max_clip"]):
            raise Halt("Change exceeds one market clip")
        if abs(target) > min(self.lot_cap, a["position_limit"]):
            raise Halt("Position cap exceeded")
        if target:
            quote = numbers(tick, "bid", "ask")
            if not 0 < quote.get("bid", 0) <= quote.get("ask", 0):
                raise Halt("Invalid quote")
            price = quote["ask" if target > 0 else "bid"]
            if abs(target) * 25 * price > a["equity"]:
                raise Halt("Insufficient equity")
        now = self.now()
        if now - check.start > self.MAX_READ_AGE or now - check.end > self.MAX_RESULT_AGE:
            raise _Expired("Account check too old")
        if target and now - received > self.MAX_DECISION_AGE:
            raise _Expired("Decision too old for entry")
        if len(self.actions) == 5 and now - self.actions[0] <= 1:
            raise Halt("Order action budget exhausted")

    def _prepare(self, tick, target, received, check, source, expired):
        step = tick["step"]
        self._guard(tick, target, check, received)
        delta = target - self.lots
        side, qty = ("buy" if delta > 0 else "sell"), abs(delta)
        self.record("intent", step=step, side=side, qty=qty, target=target,
                    source=source, read_ms=ms(check.end - check.start),
                    age_ms=ms(self.now() - check.end), **check.fields, **expired,
                    **({"lead": self.read_lead} if self.rolling else {}))
        # Include local decision and journal time in the submit measurement.
        try:
            self._guard(tick, target, check, received)
        except _Expired:
            self.record("cancelled_intent", step=step, target=target)
            raise
        return side, qty

    def _drain(self, step, received):
        self.gap = True
        self.drain_since = self.now()
        elapsed = self.drain_since - received
        self.drain_through = max(self.drain_through, step + int(elapsed / self.BAR_SECONDS))

    def _submit(self, tick, bar, target, received):
        step = tick["step"]
        check, source, expired = self._before(step, bar)
        try:
            side, qty = self._prepare(tick, target, received, check, source, expired)
        except _Expired:
            # Only an unsent decision may be replaced. Never catch an order,
            # reconciliation, authentication or position error here.
            if not self.flatten_on_expiry:
                raise
            self.record("expired_decision", step=step, discarded=target, lots=self.lots,
                        elapsed_ms=ms(self.now() - received), read_ms=ms(check.end - check.start))
            self._drain(step, received)
            if not self.lots:
                return
            # One new synchronous read. A second expiry is a hard stop.
            target = 0
            self.read_lead = 0
            fresh = self._read().verify(self.lots)
            side, qty = self._prepare(tick, target, received, fresh, "fresh", {"expiry_exit": True})
        sent = self.now()
        self.actions.append(sent)
        refused = False
        try:
            reply = self.client.order(side, qty)
        except self.rejected as exc:
            refused = True
            self.record("rejected", step=step, status=exc.status)
        except Exception:
            # The official client already retries with the original ID.
            # Even a matching reconciliation cannot authorize another order.
            self.record("uncertain", step=step)
            self.record("reconciled", step=step, **self._read().fields)
            raise Halt("Unknown order outcome") from None
        else:
            elapsed = ms(self.now() - sent)
            reply = reply if isinstance(reply, dict) else {}
            raw_fills = reply.get("fills")
            fills = [numbers(f, "step", "qty", "price", "fee", "mid")
                     for f in raw_fills if isinstance(f, dict)] if isinstance(raw_fills, list) else []
            self.record("reply", step=step, fills=fills, ms=elapsed,
                        submit_ms=ms(sent - received), **numbers(reply, "filled", "resting"))
        after = self._read()
        self.record("confirmed", step=step, target=target, throttled=self.client.throttled,
                    total_ms=ms(after.end - received), **after.fields)
        if self.drain_since is not None:
            self._drain(step, received)
        if refused:
            after.verify(self.lots)
            if target == 0 and not self.retry_exit:
                self.retry_exit = True
                return
            raise Halt("Order refused")
        after.verify(target)
        if (type(reply.get("filled")) is not int or reply["filled"] != qty
                or type(reply.get("resting")) is not int or reply["resting"] != 0):
            raise Halt("Unexpected market fill")
        self.lots, self.retry_exit = target, False

    def _record_tick(self, msg):
        step, bar = msg.get("step"), bar_time(msg)
        recovered = bool(msg.get("recovered"))
        self.record("tick", bar=bar.isoformat() if bar else None, recovered=recovered,
                    **numbers(msg, "step", "seq", "bid", "ask", "mid"))
        return step, bar, recovered

    def _tick(self, msg, decide, plan, pool):
        received = self.now()
        step, bar, recovered = self._record_tick(msg)
        if (recovered or bar is None or type(step) is not int or step < 0
                or msg.get("state", "running") != "running"):
            self.gap = True
            self._discard()
            return
        if not self.first <= bar.date() <= self.last:
            raise Halt("Unexpected trading date")
        self._auth()
        if self.last_step is not None:
            if step <= self.last_step or bar <= self.last_bar:
                self._discard()
                return
            if (step != self.last_step + 1 or
                    (self.rolling and bar != advance(self.last_bar, 1)) or
                    (bar - self.last_bar != timedelta(hours=1)
                     and (self.last_bar.hour, bar.hour) != (19, 8))):
                self.gap = True
                self._discard()
        self.last_step, self.last_bar = step, bar
        if self.drain_since is not None:
            # Queued ticks can appear brand new immediately after a slow
            # request. Skip at least the elapsed bars and wait for a pause
            # of half a bar before allowing the following tick to trade.
            self.gap = True
            paced = received - self.drain_since >= self.BAR_SECONDS / 2
            self.drain_since = None if paced and step >= self.drain_through else received
        if self.pending and self.pending.job.done():
            self.pending.job.result().verify(self.lots)

        target, reason = decide(msg, self.lots)
        if self.retry_exit:
            target, reason = 0, "retry refused exit"
        elif self.gap and target is not None:
            # At a decision after a gap, allow only a verified reduction to flat.
            # A strategy hold (None) must never initiate an order.
            target, reason = 0, "gap"
        self.gap = False
        if target is not None:
            if type(target) is not int:
                raise Halt("Expected whole signed lots")
            self.record("decision", step=step, at=bar.isoformat(), want=target,
                        prior=self.lots, reason=reason)
            if target != self.lots:
                self._submit(msg, bar, target, received)
                return

        if self.drain_since is not None:
            return

        if self.pending and self.pending.step <= step:
            self._discard()
        if plan and self.pending is None:
            lead = plan(bar, self.lots)
            if lead is None:
                return
            if (type(lead) is not int or not 1 <= lead <= 4 or
                    (not self.rolling and bar.hour + lead > 19)):
                raise Halt("Expected a nearby decision within the permitted window")
            self.pending = Plan(step + lead, advance(bar, lead), pool.submit(self._read), step)
            self.record("scheduled", step=step, due=step + lead)

    def run(self, decide, *, plan=None):
        if self.account_only and plan is not None:
            raise ValueError("No advance reads with personal access")
        if self.used or (plan is not None and self.solo is not True):
            raise ValueError("Use a new session and opt into sole control for early reads")
        self.used = True
        try:
            initial = self._read().verify(0)
            self.record("initial", version=self.version, early=plan is not None,
                        flatten_on_expiry=self.flatten_on_expiry,
                        lot_cap=self.lot_cap, scope="team" if self.account_only else "bot",
                        **initial.fields)
            with ThreadPoolExecutor(max_workers=1) as pool:
                for msg in self.client.stream(on_reconnect=self._disconnect):
                    kind = msg.get("type")
                    if kind == "finished" or msg.get("state") == "finished":
                        # A terminal message may itself be the last market tick.
                        # Preserve that observation without calling the strategy.
                        if (kind == "tick" and type(msg.get("step")) is int
                                and (self.last_step is None or msg["step"] > self.last_step)):
                            self._record_tick(msg)
                            self.last_step = msg["step"]
                        self._discard()
                        # The account may already have reset. Keep the last
                        # in-session confirmation separate from the platform result.
                        terminal = kind if kind in ("tick", "finished", "status", "hello", "snapshot") else "other"
                        self.record("finished", last_verified_lots=self.lots,
                                    terminal=terminal, last_step=self.last_step)
                        return
                    if msg.get("round") is not None:
                        if self.round_id is not None and msg["round"] != self.round_id:
                            raise Halt("Round changed")
                        self.round_id = msg["round"]
                    if kind in ("hello", "snapshot"):
                        self._discard()
                        self.gap = self.gap or self.last_step is not None
                        self.record("connected", reconnect=self.gap)
                    elif kind == "status" and msg.get("state") in ("ready", "paused"):
                        self._discard()
                        self.gap = self.gap or self.last_step is not None
                    elif kind == "tick":
                        self._tick(msg, decide, plan, pool)
            raise Halt("Feed ended without finish")
        except (Exception, KeyboardInterrupt) as exc:
            self.record("stopped", error=type(exc).__name__, last_verified_lots=self.lots,
                        step=self.last_step)
            raise
