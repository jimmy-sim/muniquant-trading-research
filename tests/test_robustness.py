"""Synthetic examples for the validation audit. No external data or live code."""
import json
import unittest

from mq import fills, research, robustness, selection
from mq.backtest import Timing, Infeasible
from mq.history import fixture

FAST = fills.Fresh(((0, 400),), ((0, 400),))


def one_trade_per_week(moves):
    prices = [1000.] * (60 * len(moves) + 1)
    orders = {}
    for i, move in enumerate(moves):
        step = 60*i + 1
        orders[step] = 1
        orders[step+1] = 0
        prices[step+1] += move
    return fills.fixed(prices, orders, 0, cost=0)


def review(traces, names, pair=None, supported=None, stress=None):
    return robustness.audit(traces, names, stress, pair=pair, supported=supported,
                            seed=32, compare=selection.paired_review)


class WeeklyChecks(unittest.TestCase):
    def test_concentrated_and_balanced_have_same_net(self):
        a = one_trade_per_week([16, -1, -1, -2])
        b = one_trade_per_week([3, 3, 3, 3])
        result = review({"a": [[a]], "b": [[b]]}, ["b", "a"])
        x, y = (result["rows"][k] for k in ("a", "b"))
        self.assertEqual(x["flags"], ["best week essential"])
        self.assertEqual(y["flags"], [])
        self.assertAlmostEqual(x["blocks"][0]["net"], 300.)
        self.assertAlmostEqual(x["blocks"][0]["ex_week_p10"], -100.)
        self.assertAlmostEqual(y["blocks"][0]["ex_week_p10"], 225.)
        self.assertEqual(result["order"], ["b", "a"])

    def test_remove_best_week_separately_for_each_draw(self):
        a = one_trade_per_week([12, -1, -1])
        b = one_trade_per_week([-1, 12, -1])
        r = review({"plan": [[a, b]]}, ["plan"])["rows"]["plan"]
        self.assertAlmostEqual(r["blocks"][0]["ex_week_p10"], -50)
        self.assertEqual(r["flags"], ["best week essential"])

    def test_loss_flat_and_insufficient_history(self):
        loss = one_trade_per_week([-2, -1])
        flat = fills.fixed([1000.] * 121, {}, 0)
        short = one_trade_per_week([3])
        result = review({"a":[[loss]],"b":[[flat]],"c":[[short]]}, list("abcd"))["rows"]
        self.assertEqual(result["a"]["flags"], ["timing loss"])
        self.assertEqual(result["b"]["flags"], ["no trades"])
        self.assertEqual(result["c"]["flags"], ["incomplete five-day groups"])
        self.assertEqual(result["d"]["flags"], ["unavailable"])

    def test_joint_search_includes_unsurfaced_alternatives(self):
        a = one_trade_per_week([8, 1, 1, 2])
        b = one_trade_per_week([-8, -1, -1, -2])
        traces = {"a":[[a]], "copy":[[a]], "b":[[b]]}
        first = selection.search_stress({"a":traces["a"]}, 5)
        stress = selection.search_stress(traces, 5)
        self.assertEqual((stress["active"],stress["distinct"]), (3,2))
        self.assertGreater(stress["rows"]["a"]["any_rule"], first["rows"]["a"]["any_rule"])
        self.assertEqual(stress["rows"]["a"], stress["rows"]["copy"])
        result = review(traces, ["a"], stress=stress)
        self.assertEqual(result["order"], ["a"])
        self.assertEqual(result["active"], 3)
        self.assertEqual(robustness.table(result), robustness.table(json.loads(json.dumps(result))))
        self.assertIn("common across search", review(traces,["b"],stress=stress)["rows"]["b"]["flags"])

    def test_reject_misaligned_or_missing_draws(self):
        a, b = (one_trade_per_week(weeks) for weeks in ([1,2], [3,2,1]))
        for t in ({"a":[[a,b]]}, {"a":[[a]], "b":[[b]]}, {"a":[[]]}, {"a":[]}):
            with self.assertRaises(ValueError):
                selection.search_stress(t, 5)
        with self.assertRaises(ValueError):
            selection.search_stress({"a":[[a]]}, 1, 0)


class Diversification(unittest.TestCase):
    def setUp(self):
        self.a = dict(kind="custom", label="A", plan=lambda d,i: {1:1,5:0,7:-1,10:0})
        self.b = dict(kind="custom", label="B", plan=lambda d,i: {2:1,4:0,6:1,9:0})
        self.portfolio = selection.capped(self.a, self.b)

    def test_agreement_does_not_increase_risk_opposition_goes_flat(self):
        days = fixture(20).days
        orders = selection.decisions(self.portfolio, days, {}, 0, 20)
        self.assertEqual(orders, {1:1,5:0,6:1,7:0,9:-1,10:0})
        p = (2000.,) * 241
        r = fills.fixed(p,orders,0)
        self.assertEqual((r.closes,r.orders,r.peak_lots,r.costs),(3,6,1,75))

    def test_no_pair_on_unknown_or_oversize_legs(self):
        with self.assertRaises(ValueError):
            selection.capped(self.a, self.a)
        leg = dict(self.a, plan=lambda d,i:{1:-2, 3:0})
        with self.assertRaises(Infeasible):
            selection.decisions(selection.capped(leg,self.b), fixture(20).days,{},0,20)
        result = review({}, ["a"], ("P","a","b"), supported=[])
        self.assertFalse(result["pair"]["blocks"])
        self.assertIn("review b", result["pair"]["flags"])

    def test_standalone_gap_and_support_matter(self):
        a = one_trade_per_week([1,4,2,3]*3)
        b = one_trade_per_week([4,1,3,2]*3)
        traces = {"a":[[a]], "b":[[b]], "mix":[[a]]}
        result = review(traces, ["a"], ("mix","a","b"), supported=["a"])
        p = result["pair"]
        self.assertAlmostEqual(p["blocks"][0]["rho"],-1.,places=6)
        self.assertIn("one or both legs lack prior support",p["flags"])
        self.assertIn("no clear gain over a",p["flags"])
        self.assertEqual(p["blocks"][0]["comparisons"]["a"]["points"],[0.,0.,0.])

    def test_complementary_weeks_can_clear_both_comparisons(self):
        prices = [1000.] * (60 * 20 + 1)
        a, b = {}, {}
        for week in range(20):
            step = week * 60 + 1
            prices[step + 1] += 10
            leg = a if week % 2 else b
            leg.update({step: 1, step + 1: 0})
        paths = {name: [[fills.fixed(prices, plan, 0)]]
                 for name, plan in {"a": a, "b": b, "mix": fills.combine(a, b)}.items()}
        pair = review(paths, ["mix"], ("mix", "a", "b"), supported=["a", "b"])["pair"]
        self.assertEqual(pair["flags"], [])
        for gap in pair["blocks"][0]["comparisons"].values():
            self.assertGreater(gap["path"]["p10"], 0.)

    def test_pair_is_never_promoted_by_the_diagnostic(self):
        a, b = [dict(x, family=x["label"]) for x in (self.a, self.b)]
        cap = selection.capped(a,b)
        row = dict(net_pct=.2, sr=1., closes=10, sr_p10=.8, ex_best_pct=.1,
                   points=[61]*3, orders=20)
        data = dict(rows={"A":[row]*2,"B":[dict(row,points=[59]*3)]*2,
                          cap["label"]:[dict(row,sr=5.,points=[99]*3)]*2})
        discovery = dict(rows={k:dict(supported=True) for k in data["rows"]})
        decision = selection.select(discovery,data,{},[a,b,cap],"A",1)
        self.assertEqual(decision["lead"],"A")
        self.assertNotIn(cap["label"],decision["order"])
        self.assertIn(cap["label"],[s["label"] for s in decision["shortlist"]])


class CustomValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fixture(140)
        cls.frozen = research.screen(cls.data, Timing((1,), (1,)),20,3,fresh=FAST)

    def test_callbacks_only_see_history_through_each_validation_window(self):
        seen = []
        def trade(days, start):
            seen.append((len(days),start))
            return {2:1, 12:0}
        orig = research.encode(self.frozen)
        extra = research.review_custom(self.data, self.frozen, {"outside":trade})
        self.assertEqual(seen,[(40,20),(60,40),(80,60),(100,80),(120,100)])
        self.assertEqual(extra["discovery"]["outside"]["blocks"],3)
        self.assertEqual(len(extra["stability"]["outside"]["windows"]),2)
        self.assertEqual(len(extra["tested"]),len(self.frozen["fresh"]["specs"])+1)
        self.assertEqual(extra["review"]["order"], ["outside"])
        self.assertEqual(research.encode(self.frozen),orig)
        self.assertNotIn("outside",orig)
        self.assertEqual(len(extra["rows"]["outside"]),2)

    def test_pair_and_rejection_do_not_hide_infeasible_variants(self):
        rules = {"left":lambda days,i:{3:1,12:0}, "right":lambda days,i:{4:-1,8:0},
                 "too big":lambda days,i:{1:8,6:0}}
        d = research.review_custom(self.data,self.frozen,rules,pair=("left","right"))
        self.assertIn("too big",d["rejected"])
        self.assertEqual(d["review"]["pair"]["names"],["cap(left, right)","left","right"])
        self.assertEqual(d["rows"]["cap(left, right)"][0]["peak_lots"],1)
        self.assertIn("unavailable",d["review"]["rows"]["too big"]["flags"])

    def test_refuse_bad_plans_code_or_history(self):
        name = self.frozen["fresh"]["specs"][0]["label"]
        for plans in ({}, {name:lambda d,i:{}}, {"x":None}, {"x":lambda d,i:{2:1}},
                      {"x":lambda d,i:{1:1,229:0}}):
            with self.assertRaises(ValueError):
                research.review_custom(self.data, self.frozen, plans)
        for key in ("code","history"):
            with self.assertRaises(ValueError):
                research.review_custom(self.data, dict(self.frozen,**{key:"wrong"}), {"x":lambda d,i:{}})
