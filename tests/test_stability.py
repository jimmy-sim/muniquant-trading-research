"""All series are artificial. Reversals and delayed cash have independent checks."""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from mq import fills, research, selection, signals, stability
from mq.backtest import Timing, Market
from mq.history import HOURS, fixture


def sample(values, start, *, size=1, delayed=None, simulated_pct=None):
    # 10,000 opening price. A dollar per tonne is one bp. Reset while flat.
    h = len(values)
    prices = [10000.] * (h*HOURS+1)
    plan = {}
    for d, gain in enumerate(values):
        if gain is None:
            continue
        k = d*HOURS+1
        plan[k], plan[k+1] = size, 0
        prices[k+1] += gain
        prices[k+2] += gain + (gain if delayed is None else delayed)
    return stability.window(prices, plan, start, simulated_pct=simulated_pct)


class DirectionalWindows(unittest.TestCase):
    def test_overnight_reversal_charges_both_exposed_dates(self):
        # Two lots to one to short two. No additional fee for the resize in the unit ledger.
        p = [10000.] * 37
        p[12], p[24] = 10100., 9999.
        w = stability.window(p, {1: 2, 4: 1, 12: -2, 24: 0}, 0)
        self.assertEqual(w["active"], 2)
        self.assertAlmostEqual(w["gross_bp"], 100.)
        self.assertAlmostEqual(w["cost_bp"], 5.)
        self.assertAlmostEqual(w["net_bp"], 95.)
        self.assertAlmostEqual(w["first"]["cost_bp"], 2.5*(1+1.01))
        self.assertAlmostEqual(w["last"]["cost_bp"], 2.5*(1+.99))

    def test_two_hits_same_date_one_observation(self):
        p = [2000.] * 37
        p[3], p[5] = 2010., 1980.
        w = stability.window(p, {1: 1, 3: 0, 4: -1, 5: 0}, 0)
        self.assertEqual(w["active"], 1)
        self.assertAlmostEqual(w["gross_bp"], 150.)
        self.assertAlmostEqual(w["cost_bp"], 2.5*(2000+2010+2000+1980)/2000)

    def test_shift_both_sides_and_include_delayed_exit_across_midnight(self):
        p = [10000.] * 37
        p[12], p[13] = 10040., 10030.
        r = stability.window(p, {11: 1, 12: 0}, 0)
        self.assertEqual(r["active"], 1)
        self.assertAlmostEqual(r["gross_bp"], 40.)
        self.assertAlmostEqual(r["lag_net_bp"], -10-2.5*(10040+10030)/10000)
        self.assertEqual(r["last"]["active"], 0)

    def test_constant_direction_never_charges_flat_dates(self):
        p = [10000.] * 61
        w = stability.window(p, {12: -1, 48: 0}, 0)
        self.assertEqual(w["active"], 3)
        self.assertAlmostEqual(w["net_bp"], -5/3)
        self.assertAlmostEqual(w["lag_net_bp"], -5/3)

    def test_exposure_scaling_does_not_hide_weak_direction(self):
        v = [52.]*29+[None]
        small = sample(v, 0)
        large = sample(v, 0, size=2)
        for k in ("gross_bp", "cost_bp", "net_bp", "lag_net_bp"):
            self.assertEqual(small[k], large[k])
        self.assertAlmostEqual(large["immediate_pct"], small["immediate_pct"]*2)

    def test_eligibility_and_malformed_paths(self):
        p = [2000.] * 37
        for plan in ({0: 1, 1: 0}, {1: 1}, {12: 1, 25: 0}, {8: 1, 6: 0}):
            with self.assertRaises(ValueError):
                stability.window(p, plan, 0)
        for bad in (p[:-1], p[:12], p[:-1]+[0], [float('nan')]+p[1:]):
            with self.assertRaises(ValueError):
                stability.window(bad, {}, 0)
        with self.assertRaises(ValueError):
            stability.window(p, {}, -1)
        with self.assertRaises(ValueError):
            stability.window(p, {}, 0, simulated_pct=float("nan"))
        w = stability.window(p, {1: 1, 12: 0}, 0, market=Market(cost_bp=4))
        self.assertEqual(w["net_bp"], -8)


class EarlierVersusRecent(unittest.TestCase):
    def setUp(self):
        self.first = sample([40.]*59+[None], 0)

    def test_sharp_decline_and_sign_loss(self):
        half = sample([20.]*59+[None], 60)
        r = stability.review([self.first, half])
        self.assertEqual(r["flags"], ["gross edge halved"])
        self.assertAlmostEqual(r["comparison"]["change_bp"], -20.)
        self.assertEqual(r["comparison"]["range_bp"], [-20., -20.])
        loss = sample([-5.]*59+[None], 120)
        report = stability.review([self.first, half, loss])
        self.assertEqual(report["comparison"]["reference"]["gross_bp"], 30)
        self.assertIn("direction lost", report["flags"])
        self.assertIn("net edge lost", report["flags"])
        self.assertNotIn("gross edge halved", report["flags"])

    def test_pool_active_dates_instead_of_best_prior_block(self):
        early = sample([120., None, None]*20, 0)
        next_block = sample([20.]*59+[None], 60)
        newest = sample([32.]*59+[None], 120)
        result = stability.review([early, next_block, newest])
        self.assertAlmostEqual(result["comparison"]["reference"]["gross_bp"], (120*20+20*59)/79)
        self.assertEqual(result["flags"], [])
        self.assertEqual(result, stability.review(json.loads(json.dumps([early, next_block, newest]))))

    def test_loss_of_net_or_delayed_edge_despite_positive_prices(self):
        older = sample([7.]*59+[None], 0)
        later = sample([4.]*59+[None], 60)
        self.assertEqual(stability.review([older, later])["flags"], ["net edge lost", "one-bar edge lost"])
        later = sample([7.]*59+[None], 60, delayed=-20)
        self.assertEqual(stability.review([older, later])["flags"], ["one-bar edge lost"])

    def test_last_half_and_favorable_timing_are_separate(self):
        w = sample([90.]*30+[-10.]*29+[None], 60, simulated_pct=20)
        r = stability.review([self.first, w])
        self.assertIn("weak second half", r["flags"])
        self.assertIn("timing dependent", r["flags"])
        self.assertNotIn("gross edge halved", r["flags"])
        w["simulated_pct"] = w["immediate_pct"] * 2
        self.assertNotIn("timing dependent", stability.review([self.first,w])["flags"])

    def test_no_history_no_false_certainty(self):
        # Many observations in only two groups, or few dates in many groups.
        for values in ([1.]*10+[None]*50, ([1.]+[None]*9)*6):
            r = stability.review([self.first, sample(values,60)])
            self.assertIn("thin sample", r["flags"])
            self.assertIn("activity halved",r["flags"])
            self.assertNotIn("gross edge halved",r["flags"])
            self.assertIsNone(r["comparison"]["range_bp"])
        blank = sample([None]*60,60)
        self.assertEqual(stability.review([self.first,blank])["flags"], ["no activity"])
        self.assertIsNone(blank["net_bp"])
        self.assertIn("thin sample",stability.review([dict(blank,start=0),dict(self.first,start=60)])["flags"])

    def test_overlap_gaps_and_future_references_rejected(self):
        for j in (0, 1, 59, 61, 120):
            with self.assertRaises(ValueError):
                stability.review([self.first, dict(self.first,start=j)])
        with self.assertRaises(ValueError):
            stability.review([self.first])
        with self.assertRaises(ValueError):
            stability.review([self.first, sample([None]*31,60)])

    def test_five_date_stress_is_deterministic_and_can_cross_zero(self):
        # Cluster signs in full five-day groups, so resamples vary in the
        # number of profitable weeks instead of canceling within each one.
        recent = sample(([200.]*5+[-170.]*5)*5+[None]*10,60)
        review = stability.review([self.first,recent])
        self.assertEqual(review,stability.review([self.first,recent]))
        low,high = review["comparison"]["range_bp"]
        self.assertLess(low,0)
        self.assertGreater(high,0)


class ReportTests(unittest.TestCase):
    def test_combination_keeps_weak_component_visible_in_summary(self):
        # A and B alternate trading dates. B improves enough to hide A's decline.
        days, price = [], 2000.
        for i, day in enumerate(fixture(120).days):
            move = 8. if i < 60 else (-4. if i % 2 == 0 else 24.)
            path = (price,) * 6 + (price + move,) * 7
            days.append(replace(day, prices=path))
            price += move
        features = {name: [int(i % 2 == j) for i in range(120)]
                    for j, name in enumerate(("A", "B"))}
        legs = [next(selection.prior_specs([signals.Rule(k)], None)) for k in features]
        pair = dict(kind="pair", label="pair", legs=legs)
        out = selection.signal_checks(days, features, [0, 60], 60, [pair],
                                      {"pair": [dict(net_pct=.1)] * 2})
        self.assertFalse(out["pair"]["review"]["flags"])
        self.assertGreater(out["pair"]["windows"][-1]["net_bp"], 0.)
        self.assertIn("+A (direction lost", stability.warnings(out, "pair"))
        self.assertNotIn("+B", stability.warnings(out, "pair"))
        self.assertEqual(out["pair"]["components"], ["+A", "+B"])

    def test_infeasible_leg_cannot_claim_executable_return(self):
        # A standalone position exceeds equity even if a net strategy can trade.
        too_big = sample([10.] * 59 + [None], 60, size=5, simulated_pct=.5)
        self.assertIsNone(too_big["immediate_pct"])
        self.assertIn("equity", too_big["infeasible"])
        self.assertGreater(too_big["gross_bp"], 0.)
        earlier = sample([10.] * 59 + [None], 0)
        flags = stability.review([earlier, too_big])["flags"]
        self.assertEqual(flags, ["infeasible at decision quotes"])

    def test_review_is_independent_of_reserved_observations(self):
        data = fixture(240)
        newer = replace(data, days=data.days[:-40]+fixture(40,seed=311).days, digest='newer')
        t = Timing((2,), (0, 1))
        pr = fills.Fresh(((0,700), (1,810)), ((2,1400),))
        record = research.screen(data, t, 40, 3, fresh=pr)
        other = research.screen(newer,t,40,3,fresh=pr)
        self.assertEqual(record["validation"]["stability"], other["validation"]["stability"])
        self.assertEqual(record["fresh"], other["fresh"])
        before = research.encode(record)
        final = research.reveal(data,record)
        self.assertEqual(research.encode(record),before)
        frozen = record["fresh"]["validation"]["stability"]
        self.assertTrue(frozen)
        for name, r in final["fresh"]["stability"].items():
            self.assertEqual(frozen[name]["windows"],r["windows"][:-1])
            self.assertEqual([w["start"] for w in r["windows"]],[120,160,200])
        text = research.report(record,final)
        self.assertIn("Signal deterioration",text)
        self.assertIn("Daily baseline signal deterioration",text)
        self.assertEqual(text,research.report(json.loads(before),json.loads(research.encode(final))))
        with patch.object(stability, "__file__", research.__file__), self.assertRaisesRegex(ValueError,"code changed"):
            research.reveal(data,record)

    def test_component_checks_never_enter_the_ranking(self):
        days=fixture(120).days
        features=signals.build(days,[])
        r=signals.Rule("streak3",other="sma20",weight=2)
        spec=next(selection.prior_specs([r],None))
        candidates=[spec]
        out=selection.signal_checks(days,features,[0,60],60,candidates,
                                    {r.label:[dict(net_pct=.3),dict(net_pct=.2)]})
        self.assertEqual(set(out), {r.label,"+streak3","+sma20"})
        self.assertIsNone(out["+sma20"]["windows"][0]["simulated_pct"])
        self.assertEqual(candidates,[spec])
        self.assertTrue(stability.evidence_table(out,[r.label]))
