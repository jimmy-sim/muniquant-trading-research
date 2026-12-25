"""Artificial marks, decision quotes and fills."""
import unittest
from dataclasses import replace
from math import inf, nan

from mq import attribution as a, fills, stability
from mq.attribution import Order
from mq.backtest import Market


class AttributionTests(unittest.TestCase):
    def test_short_with_slippage_and_price_improvement(self):
        # Sell one below the bid, cover two below the ask.
        r = a.summarize([Order(0, -1, 1000, 999, 998), Order(3, 0, 990, 991, 989)])
        self.assertEqual((r.closes, r.turnover), (1, 24875))
        self.assertEqual((r.gross, r.spread, r.execution, r.net), (250, 50, 25, 225))
        test = a.spread_test(r.gross, r.spread)
        self.assertEqual(test["erosion_pct"], 80)
        self.assertEqual(test["half_net"], 75)

    def test_reversal_and_resize(self):
        r = a.summarize([Order(1, 2, 100, 101, 101), Order(2, 1, 108, 107, 107),
                         Order(3, -1, 105, 104, 104), Order(5, 0, 100, 101, 103)], tonnes=1)
        self.assertEqual((r.closes, r.turnover), (2, 309))
        self.assertEqual((r.gross, r.spread, r.execution, r.net), (18, 6, -2, 10))

    def test_break_even_and_unprofitable(self):
        self.assertEqual(a.spread_test(8, 8)["erosion_pct"], 0)
        self.assertEqual(a.spread_test(4, 0)["erosion_pct"], 100)
        for x in (0, -2, 7):
            self.assertIsNone(a.spread_test(x, 8)["erosion_pct"])
        self.assertIsNone(a.spread_test(-8, 8)["half_net"])
        self.assertEqual(a.spread_test(7, 8)["half_net"], -4.5)
        for x, y in [(nan, 2), (1, inf), (2, -1)]:
            with self.assertRaises(ValueError):
                a.spread_test(x, y)

    def test_gap_is_additive_with_different_trade_counts_and_sizes(self):
        old = [a.Ledger(2, 200, 20, 6, 2), a.Ledger(4, 400, 40, 12, 4)]
        now = a.Ledger(2, 300, 8, 10, 1)
        diff = a.compare(old, now)
        self.assertEqual(diff, dict(baseline=24, count=-8, size_and_price=8,
                                    gross_move=-22, spread=-1, execution=-2))
        self.assertEqual(sum(diff.values()), now.net)
        flat = a.summarize([])
        self.assertEqual(sum(a.compare(old, flat).values()), 0)
        with self.assertRaises(ValueError):
            a.compare([flat], now)

    def test_reject_bad_order_or_incomplete_path(self):
        buy, sell = Order(1, 1, 100, 101, 101), Order(2, 0, 105, 104, 104)
        for changes in (dict(mid=0), dict(quote=inf), dict(fill=nan), dict(step=2),
                        dict(step=-1), dict(quote=99), dict(target=True), dict(target=1.2)):
            with self.assertRaises(ValueError):
                a.summarize([replace(buy, **changes), sell])
        for orders in ([buy], [buy, replace(buy, step=2), sell], [sell]):
            with self.assertRaises(ValueError):
                a.summarize(orders)
        with self.assertRaises(ValueError):
            a.summarize([], tonnes=0)

    def test_screen_uses_full_size_and_excludes_simulated_price_improvement(self):
        p = [100.] * 37
        p[2], p[3] = 102., 103.
        w = stability.window(p, {1: 2, 2: 1, 3: 0}, 0, market=Market(cost_bp=100),
                             simulated_pct=99.)
        test = w["spread_test"]
        self.assertAlmostEqual(test["gross"], 25 * 5)
        self.assertAlmostEqual(test["spread"], 25 * 4.05)
        self.assertAlmostEqual(test["erosion_pct"], 19)
        self.assertAlmostEqual(test["half_net"], -38.75)
        empty = stability.window(p, {}, 3)
        self.assertIsNone(empty["spread_test"])
        lost = stability.window(p, {1: -1, 3: 0}, 6)
        blocks = [w, empty, lost]
        table = stability.report([("sample", blocks, stability.review(blocks))])
        self.assertIn("19.0% / — / loss", "\n".join(table))

    def test_unaffordable_plan_has_no_margin(self):
        w = stability.window([10000.] * 37, {1: 5, 2: 0}, 0)
        self.assertIsNone(w["spread_test"])
        self.assertTrue(w["infeasible"])

    def test_week_boundaries_and_reconciliation(self):
        # The last hour of week one makes $250. Week two loses $300.
        prices = [100.] * 121
        prices[60], prices[62] = 110., 88.
        run = fills.fixed(prices, {59: 1, 60: 0, 61: 1, 62: 0}, 0, cost=0)
        result = a.loss_stress(run, 1e6, seed=10)
        self.assertAlmostEqual(result["p10"], -600.)
        self.assertAlmostEqual(result["p90"], 500.)
        self.assertEqual(result["groups"], 2)
        self.assertTrue(700 < result["losses"] < 800)
        self.assertEqual(result, a.loss_stress(run, 1e6, seed=10))
        with self.assertRaises(ArithmeticError):
            a.loss_stress(replace(run, net_pct=3), 1e6, seed=10)
        with self.assertRaises(ValueError):
            a.loss_stress(run, 1e6, seed=10, draws=0)
        self.assertIsNone(a.loss_stress(run, 1e6, seed=10, group_days=3))

    def test_idle_weeks_and_sparse_trades(self):
        p = [100.] * 121
        run = fills.fixed(p, {1: 1, 2: 0}, 0)
        risk = a.loss_stress(run, 1e6, seed=10)
        self.assertAlmostEqual(risk["p10"], -2.5)
        self.assertAlmostEqual(risk["p90"], 0.)
        self.assertIsNone(stability.window(p, {1: 1, 2: 0}, 0)["loss_stress"])

    def test_screen_shows_full_window_losses_only_with_enough_observations(self):
        p = [100.] * 361
        plan = {12*d + k: lots for d in range(29) for k, lots in ((1, 1), (2, 0))}
        w = stability.window(p, plan, 0)
        self.assertEqual(w["loss_stress"]["losses"], 1001)
        blocks = [w, stability.window(p, plan, 30)]
        lines = stability.report([("flat marks", blocks, stability.review(blocks))])
        self.assertIn("100.0% / 100.0%", "\n".join(lines))
