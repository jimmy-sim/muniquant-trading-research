import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from mq import fills, research, selection
from mq.backtest import Infeasible, Timing, hourly_sharpe, marks
from mq.history import Event, fixture, response_fixture
from mq.signals import Rule


WARM = fills.Fresh(((0, 700),), ((2, 1500),))


class IncrementalSizingTests(unittest.TestCase):
    def test_resize_partial_reduction_and_reversal(self):
        base, extra = fills.split_size({1: 1, 5: 2, 7: 1, 8: 2, 11: -2, 20: 0})
        self.assertEqual(base, {1: 1, 11: -1, 20: 0})
        self.assertEqual(extra, {5: 1, 7: 0, 8: 1, 11: -1, 20: 0})
        self.assertEqual(fills.combine(base, extra), {1: 1, 5: 2, 7: 1, 8: 2, 11: -2, 20: 0})

    def test_bad_or_missing_exit(self):
        for plan in ({1: 2}, {4: 1, 3: 0}, {1: True, 5: 0}, {0: 1, 2: 0}):
            with self.assertRaises(ValueError):
                fills.split_size(plan)

    def test_one_lot_plans_do_not_get_extra_evidence(self):
        self.assertIsNone(fills.sizing_check([], {1: -1, 5: 1, 10: 0}, WARM, []))

    def test_one_profitable_episode_is_concentrated(self):
        p = tuple(2000+i for i in range(37))
        row = fills.sizing_check(p, {1: 2, 12: 1, 24: 0}, WARM, fills.draws(3, 3, 1))
        self.assertEqual((row['episodes'], row['closes'], row['cap_orders']), (1, 1, 2))
        self.assertFalse(row['supported'])
        self.assertAlmostEqual(row['ex_best'], 0)
        # A two-bar first delay. The resize stays warm.
        self.assertAlmostEqual(row['extra_cost'], (2003+2012)*25*.00025)
        self.assertAlmostEqual(row['extra_net'], 9*25-row['extra_cost'])

    def test_reduced_plan_recomputes_idle_bucket(self):
        # Alternating fluctuations keep the Sharpe comparison below its cap.
        p = tuple(2000+i+12*(i%2) for i in range(97))
        full = {1: 2, 40: 1, 80: 0}
        result = fills.sizing_check(p, full, WARM, fills.draws(8, 3, 1))
        self.assertAlmostEqual(result['cap_sr'], fills.observed(p, {3: 1, 82: 0}).sr)
        self.assertNotAlmostEqual(result['cap_sr'], fills.observed(p, {3: 1, 80: 0}).sr)
        self.assertAlmostEqual(result['extra_net'], (p[40]-p[3])*25-(p[40]+p[3])*25*.00025)

    def test_multiple_positions_and_joint_timing_draws(self):
        p = tuple(2000+abs(i-18) for i in range(61))
        plan = {1: -2, 18: 2, 48: 0}
        profile = fills.Fresh(((0, 600), (1, 760)), ((1, 1400),))
        samples = fills.draws(5, 9, 4)
        _, runs = fills.evaluate(p, plan, profile, samples)
        a = fills.sizing_check(p, plan, profile, samples)
        b = fills.sizing_check(p, plan, profile, samples, runs)
        self.assertEqual(a, b)
        self.assertEqual(a['episodes'], 2)
        self.assertGreater(a['ex_best'], 0)
        self.assertEqual(a['closes'], 2)
        with self.assertRaises(ValueError):
            fills.sizing_check(p, plan, profile, samples, runs[:-1])
        with self.assertRaisesRegex(ArithmeticError, "Sizing"):
            fills.sizing_check(p, plan, profile, samples, [replace(r, costs=9999) for r in runs])

    def test_same_target_has_same_trade_count_for_either_cap(self):
        spec = list(selection.prior_specs([Rule("streak3")], None))[0]
        pair = dict(label="pair", kind="pair", family="pair", legs=[spec, spec])
        rows, _ = selection.assess(fixture(30).days, {"streak3": [0, 1, -1]*10}, [0], 30,
                                   [pair], WARM, 3, 23)
        r = rows["rows"]["pair"][0]
        self.assertEqual(r["sizing"]["closes"], r["closes"])
        self.assertEqual(r["sizing"]["episodes"], r["closes"])
        self.assertIn("review one-lot cap", selection.checks(dict(r, sizing=dict(supported=False))))


class SerialFillTests(unittest.TestCase):
    def test_first_day_and_last_day(self):
        self.assertEqual(fills.changes([(0, 1), (4, 1), (12, -1), (24, 0)], 3),
                         {1: 1, 12: -1, 24: 0})
        with self.assertRaises(Infeasible):
            fills.changes([(0, 1), (1, 0)], 3)
        for items in ([(0, 1)], [(24, 1)], [(7, 1), (6, 0)], [(2, 1), (25, 0)]):
            with self.assertRaises(ValueError):
                fills.changes(items, 3)

    def test_long_idle_is_after_confirmation_and_not_decision(self):
        # First decision at t=1 is confirmed at t=4. 63 is still warm.
        # Next confirmation at 64.4 leaves 30.3 seconds idle before t=125.
        orders, cold, waits = fills.schedule({1: 1, 63: 0, 125: 1, 128: 0}, WARM, [0]*150)
        self.assertEqual(orders, {3: 1, 63: 0, 127: 1, 128: 0})
        self.assertEqual((cold, waits), (2, 0))
        self.assertEqual(fills.schedule({1: 1, 64: 0}, WARM, [0]*80)[1], 2)

    def test_blocked_exit_keeps_signal_clock(self):
        # At t=3 the earlier purchase fills and its confirmation still blocks
        # the exit. Same-side touches never trigger another confirmation.
        orders, cold, waits = fills.schedule({1: 1, 3: 0}, WARM, [0]*12)
        self.assertEqual((orders, cold, waits), ({3: 1, 4: 0}, 1, 1))

    def test_delays_and_confirmation_stay_paired(self):
        profile = fills.Fresh(((0, 500),), ((0, 500), (2, 2000)))
        u = [0.0] * 20
        self.assertEqual(fills.schedule({1: 1, 3: 0}, profile, u)[0], {1: 1, 3: 0})
        u[1] = .6
        self.assertEqual(fills.schedule({1: 1, 3: 0}, profile, u)[0], {3: 1, 5: 0})

    def test_bad_profile_or_impossible_path(self):
        for sample in ((), ((4, 500),), ((0, 0),), ((True, 400),), ((0, 0.1),)):
            with self.assertRaises(ValueError):
                fills.Fresh(sample, WARM.long_idle)
        with self.assertRaises(Infeasible):
            fills.schedule({1: 1}, WARM, [0]*4)
        with self.assertRaises(Infeasible):
            fills.schedule({1: 1, 2: -1}, fills.Fresh(WARM.reusable, ((0, 3000),)), [0]*50)
        with self.assertRaises(ValueError):
            fills.draws(20, 2, 20)

    def test_hand_calculated_delayed_fill_and_marks(self):
        # Invest one lot at 110 after the move from 90. Only 110 to 112 is ours.
        p = [90, 90, 90, 110] + [112]*21
        orders = fills.schedule({1: 1, 3: 0}, WARM, [0]*len(p))[0]
        result = fills.observed(p, orders)
        profit = 25 * (2 - (110+112)*.00025)
        self.assertAlmostEqual(result.net_pct*10_000, profit)
        self.assertEqual(result.closes, 1)
        self.assertEqual(len(result.returns), 23)
        self.assertEqual(result.returns[:2], (0., 0.))
        self.assertAlmostEqual(result.returns[2], (50-110*25*.00025)/1e6)
        self.assertLess(result.returns[3], 0)
        self.assertEqual(result.sr, hourly_sharpe(result.returns))
        with self.assertRaises(Infeasible):
            fills.observed(p, {3: 1, 24: 0})

    def test_same_tick_netting_and_reversal(self):
        a = {2: 1, 5: 0, 6: -1, 9: 0}
        b = {2: -1, 3: 0, 5: 1, 6: 0}
        net = fills.combine(a, b)
        self.assertEqual(net, {3: 1, 6: -1, 9: 0})
        r = fills.fixed([2000.]*25, net, 0)
        self.assertEqual((r.orders, r.closes), (3, 2))
        self.assertEqual(r.costs, 50)

    def test_one_price_path_varies_only_execution(self):
        plan = {5: 1, 8: 0}
        p = marks(fixture(4).days)
        sample = fills.draws(4, 5, 14)
        summary, runs = fills.evaluate(p, plan, WARM, sample)
        self.assertEqual(runs[0], runs[-1])
        self.assertEqual(summary["long_idle"], 1)
        self.assertEqual(summary["sr_p10"], summary["sr_p90"])
        self.assertEqual(len(summary["points"]), 3)
        self.assertEqual(len(summary["lag_sr"]), 4)


class EventSelectionTests(unittest.TestCase):
    def test_fixture_starts_one_hour_after_the_signal(self):
        before = fixture(8)
        after = response_fixture(8)
        for i, (old, new) in enumerate(zip(before.days, after.days)):
            event = old.events[-1]
            self.assertEqual(event.slot, 3)
            self.assertEqual(new.events, old.events)
            if i:
                self.assertEqual(after.days[i-1].prices[-1], new.prices[0])
            for j in range(12):
                extra = (new.prices[j+1] - new.prices[j]) - (old.prices[j+1] - old.prices[j])
                self.assertAlmostEqual(extra, 2 * event.sentiment if j in (4,5,6) else 0)

    def test_old_blend_cannot_bypass_the_incremental_test(self):
        specs = list(selection.prior_specs([Rule("streak3", other="sma20"), Rule("streak3")], None))[:2]
        a,b = (s["label"] for s in specs)
        r = dict(net_pct=.5, sr=2, sr_p10=1, ex_best_pct=.3, closes=20, orders=40, points=[60]*3)
        rows = {a:[dict(r, points=[97]*3)]*2, b:[r]*2}
        info = dict(rows={k: dict(supported=True) for k in rows})
        d = selection.select(info, dict(rows=rows), {}, specs, a, 5)
        self.assertEqual(d["lead"], b)
        self.assertIsNone(d["fallback"])

    def test_first_hit_uses_eligibility_and_leaves_reserve(self):
        days = fixture(5).days
        events = (Event(6, "X", .3, "intraday"), Event(4, "X", .4, "intraday"),
                  Event(3, "X", -.7, "intraday"), Event(0, "X", .6, "pre_open"))
        ds = [replace(d, events=events) for d in days]
        self.assertEqual(selection.pulse_slots(ds, 0, 5, "X", 1, 11, 14), (16, 28, 40))
        self.assertEqual(selection.pulse_slots(ds, 0, 5, "X", -1, 11, 14), (15, 27, 39))
        ds[-2] = replace(ds[-2], events=(Event(10, "X", .7, "intraday"),))
        self.assertEqual(selection.pulse_slots(ds, 0, 5, "X", 1, 15, 19), ())
        with self.assertRaises(ValueError):
            selection.pulse_slots(ds, 0, 5, "X", 1, 7, 23)

    def test_overnight_renewal_and_no_day_one(self):
        ds = list(fixture(5).days)
        for i, k in ((0, 9), (1, 11), (2, 1), (4, 1)):
            ds[i] = replace(ds[i], events=(Event(k, "X", .7, "intraday"),))
        specs = [s for s in selection.pulse_specs(ds) if s["sign"] == 1 and s["category"] == "X"
                 and s["side"] == -1 and (s["lo"], s["hi"]) == (9, 19)]
        self.assertEqual(len(specs), 2)
        for spec in specs:
            q = selection.decisions(spec, ds, {}, 0, 5)
            self.assertEqual(q, {23: -1, 25+spec["hold"]: 0})

    def test_paired_resampling_is_reproducible_and_symmetric(self):
        p = marks(fixture(20).days)
        a, b = ([[fills.fixed(p, {3: k, 210: 0}, j) for j in (1, 2)]] for k in (-1, 1))
        ab = selection.resample(a, b, 79)
        self.assertEqual(ab, selection.resample(a, b, 79))
        self.assertAlmostEqual(ab["median"], -selection.resample(b, a, 79)["median"])
        self.assertEqual(selection.resample(a, a, 42)["win"], 0)

    def test_weak_pair_cannot_supplant_supported_lead(self):
        legs = [dict(label=k, family=k, kind="daily", rule=dict(exit="signal")) for k in ("A","B")]
        pair = dict(label="P", kind="pair", family="pair", legs=legs)
        metrics = dict(net_pct=1, closes=10, orders=20, sr=1.2, sr_p10=.2, ex_best_pct=.1,
                       points=[55, 56, 57])
        rows = {"A": [metrics]*2, "B": [dict(metrics, sr_p10=-.1)]*2,
                "P": [dict(metrics, sr=3, points=[98]*3)]*2}
        discovery = dict(rows={k: dict(supported=True) for k in rows})
        decision = selection.select(discovery, dict(rows=rows), {}, legs+[pair], "B", 5)
        self.assertEqual(decision["lead"], "A")
        self.assertIsNone(decision["fallback"])
        self.assertFalse(decision["pair"]["accepted"])
        self.assertEqual([s["label"] for s in decision["shortlist"]], ["A","B"])

    def test_positive_pair_must_beat_both_standalones(self):
        legs = [dict(label=k, family=k, kind="daily", rule=dict(exit="signal")) for k in ("A","B")]
        pair = dict(label="P", kind="pair", family="pair", legs=legs)
        base = dict(net_pct=.2, closes=12, orders=24, sr=1, sr_p10=.5, ex_best_pct=.1, points=[55]*3)
        rows = {"A": [base]*2, "B": [base]*2, "P": [dict(base, sr=3, points=[65]*3)]*2}
        p = marks(fixture(20).days)
        run = fills.fixed(p, {2: 1, 210: 0}, 1)
        # A planted high signal path, with nonzero variance within each week.
        def path(level):
            r = replace(run, returns=tuple(.00001*(level + (-1)**i) for i in range(239)))
            return [[r], [r]]
        traces = {"A": path(.02), "B": path(.01), "P": path(.05)}
        discovery = dict(rows={k: dict(supported=True) for k in rows})
        d = selection.select(discovery, dict(rows=rows), traces, legs+[pair], "B", 5)
        self.assertTrue(d["pair"]["accepted"])
        self.assertEqual(d["lead"], "P")
        self.assertEqual({s["label"] for s in d["shortlist"]}, {"A", "B", "P"})
        rows["P"] = [base, rows["P"][0]]
        d = selection.select(discovery, dict(rows=rows), traces, legs+[pair], "B", 5)
        self.assertFalse(d["pair"]["accepted"])

    def test_silent_rules_never_qualify(self):
        p = marks(fixture(5).days)
        blank = fills.fixed(p, {}, 0)
        self.assertFalse(selection.discovery_row([blank]*4)["supported"])
        rule = next(selection.prior_specs([Rule("streak3")], None))
        d = selection.select({}, {"rows": {rule["label"]: [dict(closes=0)]}}, {},
                             [rule], rule["label"], 1)
        self.assertIsNone(d["lead"])

    def test_sign_flip_max_corrects_for_search_and_preserves_duplicate_exposures(self):
        p = marks(fixture(20).days)
        run = fills.fixed(p, {3: 1, 210: 0}, 1)
        blank = fills.fixed(p, {}, 1)
        same = [[run] * 2]
        inverse = [[replace(run, returns=tuple(-x for x in run.returns))]*2]
        single = selection.search_stress({"a": same, "alias": same, "flat": [[blank]]}, 4)
        self.assertEqual(single["active"], 2)
        self.assertEqual(single["rows"]["a"]["alone"], single["rows"]["alias"]["any_rule"])
        multiple = selection.search_stress({"a": same, "b": inverse}, 4)
        self.assertEqual(single["rows"]["a"]["alone"], multiple["rows"]["a"]["alone"])
        self.assertGreater(multiple["rows"]["a"]["any_rule"], multiple["rows"]["a"]["alone"])
        self.assertEqual(selection.search_stress({"a": [[blank]]}, 4)["rows"], {})

    def test_matched_daily_control_frozen_with_lead(self):
        specs = list(selection.prior_specs([Rule("streak3", exit="morning"), Rule("streak3")], None))[:2]
        a,b = (s["label"] for s in specs)
        good = dict(net_pct=.5, sr=2, sr_p10=1, ex_best_pct=.3, closes=20, orders=40, points=[60]*3)
        rows = {a:[good]*2, b:[dict(good, sr_p10=-1)]*2}
        info = dict(rows={k: dict(supported=True) for k in rows})
        d = selection.select(info, dict(rows=rows), {}, specs, a, 5)
        self.assertEqual([s["label"] for s in d["shortlist"]], [a, b])

    def test_timing_repeat_has_same_prices_and_does_not_rerank(self):
        ds = fixture(30).days
        f = {"streak3": [0, 1, 0] * 10}
        specs = list(selection.prior_specs([Rule("streak3"), Rule("streak3", -1)], None))[:2]
        a,b = (s["label"] for s in specs)
        before, _ = selection.assess(ds, f, [0], 30, specs, WARM, 3, 3)
        rec = dict(decision=dict(lead=a), seed=9, profile=vars(WARM), horizon=30)
        out = selection.timing_check(ds, f, [0], specs, rec, before)
        self.assertEqual(out["rows"][a], [before["rows"][a][0]["sr"]])
        self.assertFalse(out["gaps"][b][0]["reversed"])
        self.assertEqual(rec["decision"]["lead"], a)

    def test_recover_planted_event_without_future_information(self):
        original = fixture(140)
        days = []
        last = 2000.
        for i,d in enumerate(original.days):
            path = [last]
            for j in range(12):
                last += (d.prices[j+1]-d.prices[j])*.02 + (4 if 4 <= j < 7 else 0)
                path.append(last)
            e = (Event(3, "PLANTED", .3, "intraday"),)
            days.append(replace(d, events=e, prices=tuple(path)))
        info, specs = selection.discover(days[:100], {}, 20, [])
        self.assertEqual(info["new_trials"], 32)
        self.assertEqual(len(specs), 2)
        self.assertTrue(all(s["side"] == 1 and s["sign"] == 1 for s in specs))
        self.assertEqual({s["hold"] for s in specs}, {2, 3})
        res, _ = selection.assess(days, {}, [100,120], 20, specs, WARM, 3, 23)
        for rows in res["rows"].values():
            self.assertTrue(all(r["sr"] > 0 and r["closes"] == 18 for r in rows))

    def test_reveal_cannot_change_shortlist_and_integrity_covers_profile(self):
        t = Timing((2,), (0, 1))
        data = fixture(140)
        rec = research.screen(data, t, 20, 3, fresh=WARM)
        other = replace(data, days=data.days[:-20]+fixture(20, seed=3).days, digest="modified")
        revised = research.screen(other, t, 20, 3, fresh=WARM)
        self.assertEqual(revised["fresh"], rec["fresh"])
        self.assertNotIn(data.days[-1].date.isoformat(), research.report(rec))
        frozen = [s["label"] for s in rec["fresh"]["decision"]["shortlist"]]
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "original"
            research.record_screen(folder, rec)
            stored, result = research.record_final(folder, data)
            self.assertEqual(set(frozen), result["fresh"]["rows"].keys() | result["fresh"]["rejected"].keys())
            self.assertEqual(research.report(stored, result), (folder/"final.md").read_text())
            with self.assertRaises(FileExistsError):
                research.record_final(folder, data)
            tampered = Path(d) / "changed"
            research.record_screen(tampered, rec)
            f = tampered/"screen.json"
            changed = json.loads(f.read_text())
            changed["fresh"]["profile"]["long_idle"][0][0] = 1
            f.chmod(0o600)
            f.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                research.record_final(tampered, data)
