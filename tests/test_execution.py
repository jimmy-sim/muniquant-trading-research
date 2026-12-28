"""Offline feed, race and risk checks. No organizer modules needed."""
from datetime import date
from threading import Event, current_thread, main_thread
import unittest

from mq.execution import Execution, Halt, at_hour


class Refusal(Exception):
    status = 422


def tick(i, target=None, **changes):
    data = dict(type="tick", step=i, round=1, state="running",
                qualifier={"bar": f"2026-03-02 {13+i:02d}:00"},
                bid=999, ask=1001, target=target)
    return data | changes


def decide(msg, lots):
    return msg["target"], "synthetic"


def plan(bar, lots):
    return 4 if bar.hour == 13 else None


class Venue:
    feed_account = "solo"
    throttled = 0

    def __init__(self):
        self.now = 0
        self.pos = self.reads = 0
        self.messages = []
        self.orders = []
        self.log = []
        self.extra = {}
        self.refusals = set()
        self.read_started = Event()
        self.allow_read = Event()
        self.allow_read.set()

    def account(self):
        self.reads += 1
        if current_thread() != main_thread():
            self.read_started.set()
            if not self.allow_read.wait(3):
                raise AssertionError("Feed stalled during background check")
        return dict(position=self.pos, bot=dict(position=self.pos), equity=1e6,
                    max_clip=5, position_limit=20, extra="PRIVATE") | self.extra

    def stream(self, on_reconnect):
        yield dict(type="snapshot", state="ready")
        for item in self.messages:
            if callable(item):
                item()
            elif item == "disconnect":
                on_reconnect(None)
            else:
                yield item
        yield {"type": "finished"}

    def order(self, side, qty):
        assert current_thread() == main_thread()
        self.orders.append((side, qty))
        if len(self.orders) in self.refusals:
            raise Refusal()
        self.pos += qty if side == "buy" else -qty
        return {"filled": qty, "resting": 0, "fills": [{"qty": qty, "misc": "PRIVATE"}]}

    def events(self, name):
        return [fields for kind, fields in self.log if kind == name]

    def session(self, **kwargs):
        return Execution(self, lambda kind, **fields: self.log.append((kind, fields)),
                         rejected=Refusal, first=date(2026, 3, 2), last=date(2026, 3, 3),
                         now=lambda: self.now, version="fixture", **(dict(solo=True) | kwargs))


class ExpiryTests(unittest.TestCase):
    def setUp(self):
        self.v = Venue()

    def slow(self, read=4, seconds=2.341, recheck=None):
        v, account = self.v, self.v.account

        def delayed():
            if v.reads + 1 == read:
                v.now += seconds
            elif v.reads == read and recheck:
                recheck(v)
            return account()

        v.account = delayed

    def run_session(self, *frames, **kwargs):
        self.v.messages = frames
        self.v.session(flatten_on_expiry=True, **kwargs).run(decide)

    def test_expiry_exit_requires_exclusive_control(self):
        for args in (dict(solo=False, flatten_on_expiry=True), dict(flatten_on_expiry=1)):
            with self.assertRaises(ValueError):
                self.v.session(**args)
        self.slow()
        self.v.messages = [tick(0, -1), tick(1, 1)]
        with self.assertRaisesRegex(Halt, "Decision too old"):
            self.v.session().run(decide)
        self.assertEqual(self.v.orders, [("sell", 1)])

    def test_close_short_then_wait_for_fresh_ticks(self):
        v = self.v
        self.slow()
        def pause():
            v.now += 0.5
        opening = tick(7, 0, qualifier={"bar": "2026-03-03 08:00"})
        self.run_session(tick(0, -1), tick(1, 1), pause, tick(2, 1), tick(3, 1),
                         tick(4, 1), pause, tick(5, 1), pause, tick(6, -1), opening)
        self.assertEqual(v.orders, [("sell", 1), ("buy", 1), ("sell", 1), ("buy", 1)])
        self.assertEqual(v.reads, 10)  # initial, four pairs and the discarded read
        self.assertEqual(v.events("expired_decision")[0]["elapsed_ms"], 2341)
        self.assertEqual([r["step"] for r in v.events("intent")], [0, 1, 6, 7])
        exit_order = v.events("intent")[1]
        self.assertEqual((exit_order["target"], exit_order["source"], exit_order["expiry_exit"]),
                         (0, "fresh", True))
        self.assertEqual(v.events("finished")[0]["last_verified_lots"], 0)

    def test_long_exit_matches_existing_lots_only(self):
        self.slow()
        self.run_session(tick(0, 2), tick(1, -1), lot_cap=2)
        self.assertEqual(self.v.orders, [("buy", 2), ("sell", 2)])
        self.assertEqual(self.v.pos, 0)

    def test_no_order_from_flat_or_queued_ticks(self):
        self.slow(read=2)
        self.run_session(tick(0, 1), tick(1, -1), tick(2, 1))
        self.assertEqual(self.v.orders, [])
        self.assertEqual(self.v.reads, 2)
        self.assertEqual(len(self.v.events("expired_decision")), 1)

    def test_at_deadline_regular_reversal_is_unchanged(self):
        self.slow(seconds=2)
        self.run_session(tick(0, -1), tick(1, 1), tick(2, 0))
        self.assertEqual(self.v.orders, [("sell", 1), ("buy", 2), ("sell", 1)])
        self.assertFalse(self.v.events("expired_decision"))

    def test_refresh_cannot_switch_feed_identity(self):
        self.slow(recheck=lambda v: setattr(v, "feed_account", "another"))
        with self.assertRaisesRegex(Halt, "identity"):
            self.run_session(tick(0, -1), tick(1, 1))
        self.assertEqual(self.v.orders, [("sell", 1)])

    def test_stale_recovery_keeps_rate_limit(self):
        e = self.v.session(flatten_on_expiry=True)
        self.slow(recheck=lambda v: e.actions.extend([v.now] * 5))
        self.v.messages = [tick(0, -1), tick(1, 1)]
        with self.assertRaisesRegex(Halt, "action budget"):
            e.run(decide)
        self.assertEqual(self.v.orders, [("sell", 1)])

    def test_slow_check_on_exit_is_replaced_once(self):
        self.slow(seconds=3.2)
        self.run_session(tick(0, 1), tick(1, 0))
        self.assertEqual(self.v.orders, [("buy", 1), ("sell", 1)])
        self.assertEqual(self.v.reads, 6)

    def test_second_stale_read_halts_without_looping(self):
        self.slow(recheck=lambda v: setattr(v, "now", v.now+3.1))
        with self.assertRaisesRegex(Halt, "check too old"):
            self.run_session(tick(0, 1), tick(1, -1))
        self.assertEqual(self.v.reads, 5)
        self.assertEqual(self.v.orders, [("buy", 1)])
        self.assertEqual(self.v.events("stopped")[0]["last_verified_lots"], 1)

    def test_recheck_rejects_account_or_limit_changes(self):
        for extra in (dict(bot=dict(position=0)), dict(position=-1), dict(stop=2),
                      dict(open_orders=[{}]), dict(take_profit=3), dict(max_clip=1)):
            self.v = Venue()
            self.slow(recheck=lambda v: v.extra.update(extra))
            with self.subTest(extra=extra), self.assertRaises(Halt):
                self.run_session(tick(0, 2), tick(1, -1), lot_cap=2)
            self.assertEqual(self.v.orders, [("buy", 2)])

    def test_failed_refresh_does_not_trade(self):
        def fail(v):
            raise TimeoutError("PRIVATE")
        self.slow(recheck=fail)
        with self.assertRaises(TimeoutError):
            self.run_session(tick(0, 1), tick(1, -1))
        self.assertEqual(self.v.orders, [("buy", 1)])
        self.assertNotIn("PRIVATE", str(self.v.log))

    def test_expiry_during_log_cancels_reversal(self):
        e = self.v.session(flatten_on_expiry=True)
        original = e.record
        def stall(kind, **fields):
            original(kind, **fields)
            if kind == "intent" and fields["target"] == 1:
                self.v.now += 2.1
        e.record = stall
        self.v.messages = [tick(0, -1), tick(1, 1)]
        e.run(decide)
        self.assertEqual(self.v.orders, [("sell", 1), ("buy", 1)])
        self.assertEqual(self.v.events("cancelled_intent"), [dict(step=1, target=1)])

    def test_exit_refused_retries_zero_once(self):
        self.slow()
        self.v.refusals = {2}
        self.run_session(tick(0, -1), tick(1, 1), tick(2, 1))
        self.assertEqual(self.v.orders, [("sell", 1), ("buy", 1), ("buy", 1)])
        self.assertEqual(self.v.pos, 0)

    def test_second_refusal_stops(self):
        self.slow()
        self.v.refusals = {2, 3}
        with self.assertRaisesRegex(Halt, "refused"):
            self.run_session(tick(0, -1), tick(1, 1), tick(2, 1), tick(3, 1))
        self.assertEqual(len(self.v.orders), 3)
        self.assertEqual(self.v.pos, -1)

    def test_ambiguous_fill_never_retried(self):
        self.slow()
        submit = self.v.order
        def lose_reply(side, qty):
            response = submit(side, qty)
            if len(self.v.orders) == 2:
                raise TimeoutError()
            return response
        self.v.order = lose_reply
        with self.assertRaisesRegex(Halt, "Unknown order outcome"):
            self.run_session(tick(0, -1), tick(1, 1), tick(2, 1))
        self.assertEqual(self.v.orders, [("sell", 1), ("buy", 1)])
        self.assertEqual(self.v.events("reconciled")[0]["position"], 0)


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.v = Venue()

    def replay(self, *messages, early=True, **kwargs):
        self.v.messages = messages
        self.v.session(**kwargs).run(decide, plan=plan if early else None)

    def personal_account(self):
        read = self.v.account
        def account():
            data = read()
            data.pop("bot")
            return data
        self.v.account = account

    def test_personal_access_is_explicit_and_fresh_only(self):
        v = self.v
        for args in (dict(account_only=True, solo=False), dict(account_only=True, rolling=True),
                     dict(account_only=1)):
            with self.assertRaises(ValueError):
                v.session(**args)
        with self.assertRaises(ValueError):
            v.session(account_only=True).run(decide, plan=plan)
        self.assertEqual(v.reads, 0)
        with self.assertRaises(Halt):
            self.replay(tick(0,1), early=False, account_only=True)
        v.extra["bot"] = None
        with self.assertRaises(Halt):
            self.replay(tick(0,1), early=False, account_only=True)
        self.personal_account()
        with self.assertRaises(Halt):
            self.replay(tick(0,1), early=False)
        self.assertFalse(v.orders)

    def test_same_orders_for_personal_and_bot_on_exclusive_account(self):
        path = [tick(0), tick(1,1), tick(2,1), tick(3,-1), tick(4,0)]
        self.replay(*path, early=False)
        baseline = self.v
        self.v = Venue()
        self.personal_account()
        self.replay(*path, early=False, account_only=True)
        v = self.v
        self.assertEqual(v.orders, [("buy",1),("sell",2),("buy",1)])
        self.assertEqual((v.orders,v.pos,v.reads), (baseline.orders,0,baseline.reads))
        self.assertEqual(v.events("initial")[0]["scope"],"team")
        self.assertEqual(baseline.events("initial")[0]["scope"],"bot")
        self.assertEqual([r["source"] for r in v.events("intent")], ["fresh"]*3)
        self.assertEqual([r["position"] for r in v.events("confirmed")], [1,-1,0])
        self.assertFalse(any("own" in fields for _, fields in v.log))
        self.assertNotIn("PRIVATE", str(v.log))

    def test_personal_checks_before_and_after_action(self):
        for change in ({"position":1},{"position":False},{"stop":{"price":2}},
                       {"open_orders":[{}]}, {"take_profit":{"price":5}}):
            self.v = Venue()
            self.personal_account()
            with self.assertRaises(Halt):
                self.replay(tick(0),lambda: self.v.extra.update(change),tick(1,1),
                            early=False,account_only=True)
            self.assertFalse(self.v.orders)
        self.v = Venue()
        self.personal_account()
        submit = self.v.order
        def interrupted(*args):
            reply = submit(*args)
            self.v.pos = 2
            return reply
        self.v.order = interrupted
        with self.assertRaises(Halt):
            self.replay(tick(0,1),tick(1,0),early=False,account_only=True)
        self.assertEqual(self.v.orders,[("buy",1)])

    def test_personal_scope_must_be_stable_after_start(self):
        v = self.v
        original = v.account
        self.personal_account()
        with self.assertRaises(Halt):
            self.replay(tick(0),lambda: setattr(v,"account",original),tick(1,1),
                        early=False,account_only=True)
        self.assertFalse(v.orders)

    def test_no_early_or_worker_order(self):
        v = self.v
        v.allow_read.clear()

        def check():
            self.assertTrue(v.read_started.wait(2))
            self.assertEqual(v.orders, [])
            v.allow_read.set()

        self.replay(tick(0), tick(1), tick(2), tick(3), check, tick(4, -1))
        self.assertEqual(v.orders, [("sell", 1)])
        self.assertEqual(v.reads, 3)   # initial, prepared, post-fill
        self.assertIn(v.events("intent")[0]["source"], ("ready", "wait"))
        self.assertEqual(v.events("confirmed")[0]["position"], -1)
        self.assertEqual(v.events("finished")[0]["last_verified_lots"], -1)
        self.assertNotIn("PRIVATE", str(v.log))

    def test_opt_in_and_single_session(self):
        e = self.v.session(solo=False)
        with self.assertRaises(ValueError):
            e.run(decide, plan=plan)
        self.assertEqual(self.v.reads, 0)
        e.run(decide)
        with self.assertRaises(ValueError):
            e.run(decide)

    def test_four_bar_default_requires_eligible_time(self):
        for hour in (8, 20):
            with self.assertRaises(ValueError):
                at_hour(hour, eligible=lambda bar, lots: True)
        for eligible in (False, True):
            v = Venue()
            v.messages = [tick(i) for i in range(6)] + [tick(6, 1)]
            v.session().run(decide, plan=at_hour(19, eligible=lambda bar, lots: eligible))
            self.assertEqual(v.events("scheduled"), [{"step": 2, "due": 6}] if eligible else [])
            self.assertEqual(v.events("intent")[0]["source"] == "fresh", not eligible)

    def test_reversal_and_exit_only_after_target_changes(self):
        self.replay(tick(0, 1), tick(1, 1), tick(2, -1), tick(3, 0), early=False)
        self.assertEqual(self.v.orders, [("buy", 1), ("sell", 2), ("buy", 1)])
        self.assertEqual(self.v.pos, 0)
        self.assertEqual(self.v.reads, 7)

    def test_intervening_trade_forces_new_check(self):
        self.replay(tick(0), tick(1, 1), tick(2), tick(3), tick(4, -1))
        self.assertEqual([r["source"] for r in self.v.events("intent")], ["fresh", "fresh"])
        self.assertEqual(self.v.orders, [("buy", 1), ("sell", 2)])

    def test_rolling_covers_only_the_first_change(self):
        for k in range(1,5):
            v=Venue()
            v.messages=[tick(i) for i in range(k)] + [tick(k,-1),tick(k+1,0)]
            v.session(rolling=True).run(decide,plan=plan)
            checks=v.events("intent")
            self.assertEqual([a["lead"] for a in checks],[k,0])
            self.assertEqual(checks[1]["source"],"fresh")
            self.assertEqual(v.events("scheduled"),[{"step":0,"due":4}])
        with self.assertRaises(ValueError):
            self.v.session(solo=False,rolling=True)

    def test_rolling_session_transition_and_calendar_gap(self):
        for day, expected_orders in (("2026-03-09",1),("2026-03-10",0)):
            v=Venue()
            v.messages=[tick(0,qualifier={"bar":"2026-03-06 19:00"}),
                        tick(1,-1,qualifier={"bar":day+" 08:00"})]
            engine=v.session(rolling=True)
            engine.last=date(2026,3,10)
            engine.run(decide,plan=lambda bar,lots:4)
            self.assertEqual(len(v.orders),expected_orders)
            if v.orders:self.assertEqual(v.events("intent")[0]["lead"],1)

    def test_rolling_expired_result_renews_before_order(self):
        e=self.v.session(rolling=True)
        def expire():
            e.pending.job.result(timeout=2)
            self.v.now=2.1
        self.v.messages=[tick(0),expire,tick(1,-1)]
        e.run(decide,plan=plan)
        self.assertEqual(self.v.events("intent")[0]["lead"],0)
        self.assertEqual(self.v.events("intent")[0]["source"],"expired")
        self.assertEqual(self.v.events("intent")[0]["expired_lead"], 1)
        self.assertEqual(self.v.events("intent")[0]["expired_age_ms"], 2100)

    def test_expired_timing_kept_separate_from_current_permission(self):
        v = self.v
        engine = v.session()
        old_account = v.account

        def query():
            if current_thread() != main_thread():
                v.now += .4
                return old_account() | dict(equity=123456)
            return old_account()

        def finish():
            engine.pending.job.result(timeout=2)
            v.now = 2.5

        v.account = query
        v.messages = [tick(0), finish, tick(1), tick(2), tick(3), tick(4, 1), tick(5, 0)]
        engine.run(decide, plan=plan)
        first, second = v.events("intent")
        self.assertEqual((first["source"], first["expired_lead"]), ("expired", 4))
        self.assertEqual((first["expired_read_ms"], first["expired_age_ms"]), (400, 2100))
        self.assertEqual((first["read_ms"], first["age_ms"], first["equity"]), (0, 0, 1e6))
        self.assertEqual(second["source"], "fresh")
        self.assertFalse(any(k.startswith("expired_") for k in second))
        self.assertEqual(v.orders, [("buy", 1), ("sell", 1)])
        self.assertNotIn("PRIVATE", str(v.log))

    def test_noop_cannot_leak_to_next_step(self):
        self.replay(*(tick(i) for i in range(5)), tick(5, 1))
        self.assertEqual(self.v.events("intent")[0]["source"], "fresh")

    def test_expiry(self):
        e = self.v.session()

        def advance():
            e.pending.job.result(timeout=2)
            self.v.now = 2.01

        self.v.messages = [tick(0), tick(1), tick(2), tick(3), advance, tick(4, 1)]
        e.run(decide, plan=plan)
        self.assertEqual(self.v.reads, 4)
        self.assertEqual(self.v.events("intent")[0]["source"], "expired")

    def test_age_includes_time_in_flight(self):
        original = self.v.account

        def slow_read():
            if current_thread() != main_thread():
                self.v.now += 3.01
            return original()

        self.v.account = slow_read
        e = self.v.session()
        self.v.messages = [tick(0), lambda: e.pending.job.result(timeout=2),
                           tick(1), tick(2), tick(3), tick(4, 1)]
        e.run(decide, plan=plan)
        self.assertEqual(self.v.events("intent")[0]["source"], "expired")
        self.assertEqual(self.v.events("intent")[0]["expired_read_ms"], 3010)
        self.assertEqual(self.v.events("intent")[0]["expired_age_ms"], 0)
        self.assertEqual(self.v.reads, 4)

    def test_slow_journal_cannot_send_stale_order(self):
        e = self.v.session()
        self.v.messages = [tick(0, 1)]
        def stall(kind, **fields):
            if kind == "intent":
                self.v.now += 2.01
        e.record = stall
        with self.assertRaises(Halt):
            e.run(decide)
        self.assertFalse(self.v.orders)

    def test_worker_read_failure_and_credential_change(self):
        original = self.v.account
        def failure():
            if current_thread() != main_thread():
                raise TimeoutError("PRIVATE")
            return original()
        self.v.account = failure
        with self.assertRaises(TimeoutError):
            self.replay(tick(0), tick(1), tick(2), tick(3), tick(4, 1))
        self.assertFalse(self.v.orders)
        self.assertNotIn("PRIVATE", str(self.v.log))
        self.v = Venue()
        with self.assertRaises(Halt):
            self.replay(tick(0), lambda: setattr(self.v, "feed_account", "other"), tick(1, 1))
        self.assertFalse(self.v.orders)

    def test_status_invalidates_plan_and_hold_after_gap_preserves_position(self):
        pause = dict(type="status", state="paused")
        self.replay(tick(0), tick(1), pause, tick(2), tick(3), tick(4, 1), pause, tick(5))
        self.assertEqual(self.v.events("intent")[0]["source"], "fresh")
        self.assertEqual(self.v.orders, [("buy", 1)])
        self.assertEqual(self.v.pos, 1)

    def test_gap_recovered_reconnect_and_invalid_clock(self):
        for event in [tick(3, 1, recovered=True), "disconnect", dict(type="hello"),
                      tick(3, 1, qualifier={}), tick(3, 1, state="paused"), None]:
            with self.subTest(event=event):
                self.v = Venue()
                self.replay(tick(0), tick(1), tick(2), *([] if event is None else [event]),
                            tick(4, 1), tick(5, -1))
                self.assertEqual(self.v.orders, [("sell", 1)])
                self.assertEqual(self.v.events("intent")[0]["source"], "fresh")

    def test_duplicate_and_out_of_order(self):
        self.replay(tick(0), tick(1), tick(1, -1), tick(2), tick(3), tick(4, 1),
                    tick(4, -1), tick(2, 0))
        self.assertEqual(self.v.orders, [("buy", 1)])
        self.assertEqual(self.v.events("intent")[0]["source"], "fresh")

    def test_terminal_tick_is_logged_once_and_never_traded(self):
        for final_step in (0, 1):
            v = Venue()
            v.messages = [tick(0), tick(final_step, -1, state="finished"), tick(2, 1)]
            seen = []
            def strategy(msg, lots):
                seen.append(msg["step"])
                return decide(msg, lots)
            v.session().run(strategy, plan=plan)
            self.assertEqual(seen, [0])
            self.assertEqual([r["step"] for r in v.events("tick")], list(range(final_step+1)))
            self.assertFalse(v.orders)
            self.assertEqual(v.events("finished")[0]["terminal"], "tick")
            self.assertEqual(v.events("finished")[0]["last_step"], final_step)

    def test_status_finish_does_not_manufacture_a_mark(self):
        self.replay(tick(0), dict(type="status", state="finished", step=1), tick(1, 1))
        self.assertEqual(len(self.v.events("tick")), 1)
        self.assertFalse(self.v.orders)
        self.assertEqual(self.v.events("finished")[0]["last_step"], 0)
        self.assertEqual(self.v.events("finished")[0]["terminal"], "status")

    def test_round_auth_date(self):
        for bad in [tick(1, 1, round=2), tick(1, 1, qualifier={"bar": "2026-03-04 14:00"}),
                    lambda: setattr(self.v, "feed_account", None)]:
            self.v = Venue()
            with self.assertRaises(Halt):
                self.replay(tick(0), bad, tick(2, 1))
            self.assertFalse(self.v.orders)

    def test_reject_surprise_account_even_without_trade(self):
        v = self.v
        v.allow_read.clear()

        def intervene():
            v.extra = {"position": 1}
            v.allow_read.set()

        with self.assertRaises(Halt):
            self.replay(tick(0), lambda: self.assertTrue(v.read_started.wait(2)),
                        intervene, tick(1), tick(2), tick(3), tick(4, 1))
        self.assertFalse(v.orders)

    def test_bad_account_or_limits(self):
        for extra in (dict(position=-1), dict(bot={}), dict(bot={"position": True}),
                      dict(equity=float("nan")), dict(open_orders=[{}]),
                      dict(max_clip=0), dict(position_limit=None), dict(equity=10)):
            self.v = Venue()
            self.v.extra = extra
            with self.assertRaises(Halt):
                self.replay(tick(0, 1))
            self.assertFalse(self.v.orders)
        for bad in [tick(0, 1, bid=None), tick(0, 1, ask=10), tick(0, True), tick(0, 2)]:
            with self.assertRaises(Halt):
                self.replay(bad)
            self.assertFalse(self.v.orders)

    def test_rate_limit_and_no_splitting(self):
        with self.assertRaises(Halt):
            self.replay(tick(0, 6), lot_cap=6)
        self.assertFalse(self.v.orders)
        with self.assertRaises(Halt):
            self.replay(*(tick(i, (-1)**i) for i in range(6)))
        self.assertEqual(len(self.v.orders), 5)

    def test_explicit_refusal_only_one_exit_retry(self):
        self.v.refusals = {2}
        self.replay(tick(0, 1), tick(1, 0), tick(1, 1), tick(2, -1))
        self.assertEqual(self.v.orders, [("buy", 1), ("sell", 1), ("sell", 1)])
        self.assertEqual(self.v.pos, 0)
        for rejects, count in [({1}, 1), ({2, 3}, 3)]:
            self.v = Venue()
            self.v.refusals = rejects
            with self.assertRaises(Halt):
                self.replay(tick(0, 1), tick(1, 0), tick(2, 0), tick(3, 0))
            self.assertEqual(len(self.v.orders), count)

    def test_lost_reply_after_fill_stops_even_if_reconciled(self):
        v = self.v
        send = v.order

        def lost(side, qty):
            send(side, qty)
            raise TimeoutError("PRIVATE")

        v.order = lost
        with self.assertRaises(Halt):
            self.replay(tick(0, 1), tick(1, -1))
        self.assertEqual(v.orders, [("buy", 1)])
        self.assertEqual(v.events("reconciled")[0]["own"], 1)
        self.assertNotIn("PRIVATE", str(v.log))

    def test_malformed_order_response_still_checks_position(self):
        send = self.v.order
        def malformed(side, qty):
            send(side, qty)
            return None
        self.v.order = malformed
        with self.assertRaises(Halt):
            self.replay(tick(0, 1), tick(1, -1))
        self.assertEqual(self.v.orders, [("buy", 1)])
        self.assertEqual(self.v.events("confirmed")[0]["own"], 1)

    def test_partial_or_inconsistent_fill_stops(self):
        for move in (True, False):
            self.v = Venue()
            send = self.v.order

            def broken(side, qty):
                if move:
                    return send(side, qty) | dict(filled=0)
                return dict(filled=qty, resting=0)

            self.v.order = broken
            with self.assertRaises(Halt):
                self.replay(tick(0, 1), tick(1, 0))
            self.assertEqual(len(self.v.events("intent")), 1)
            self.assertEqual(len(self.v.events("confirmed")), 1)
