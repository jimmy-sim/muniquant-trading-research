import unittest

from mq import fills, incremental


FAST = fills.Fresh(((0, 300),), ((0, 300),))
SLOW_START = fills.Fresh(((0, 300),), ((2, 1400),))
MIXED = fills.Fresh(((1, 820), (0, 440)), ((2, 1300), (1, 780)))


class ExtraSignal(unittest.TestCase):
    def setUp(self):
        self.p = [1000.] * 121
        self.p[6:10] = [1003.] * 4
        self.p[16:20] = [998.] * 4
        self.core = {1: 1, 6: 0}
        self.full = {**self.core, 11: 1, 16: 0}

    def compare(self, full, core, profile=FAST):
        plans = {"full": full, "core": core}
        return incremental.compare(self.p, plans, profile, lead="full", draws=5)["core"]

    def test_extra_trade_loses_after_costs(self):
        result = self.compare(self.full, self.core)
        self.assertEqual(result["closes"], (2, 1))
        self.assertFalse(result["review_simpler"])
        self.assertEqual(result["wins"], 0)
        self.assertIn("under 8", result["flags"])
        self.assertIn("simpler rule leads on every sampled delay", result["flags"])
        self.assertIn("simpler rule leads at all four fixed delays", result["flags"])
        self.assertAlmostEqual(result["delta_cash"], -50 - 25 * (1000 + 998) * .00025)

    def test_review_a_simpler_strategy_that_clears_the_activity_threshold(self):
        self.p = [1000.] * 481
        core = {}
        for t in range(1, 97, 12):
            self.p[t+4:t+8] = [1002.] * 4
            core[t], core[t+4] = 1, 0
        self.p[101:105] = [990.] * 4
        full = {**core, 97: 1, 101: 0}
        r = self.compare(full, core, MIXED)
        self.assertEqual(r["closes"], (9, 8))
        self.assertLess(max(r["delta_points"]), 0)
        self.assertTrue(r["review_simpler"])
        self.assertFalse(self.compare(core, full, MIXED)["review_simpler"])

    def test_identical_trades_have_identical_delays_and_no_false_warning(self):
        r = self.compare(self.full, self.full.copy(), MIXED)
        self.assertEqual(r["ties"], 5)
        self.assertEqual(r["delta_points"], [0., 0., 0.])
        self.assertEqual(r["delta_cash"], 0.)
        self.assertFalse(any("leads" in s for s in r["flags"]))

    def test_simpler_version_can_be_idle(self):
        r = self.compare(self.full, {})
        self.assertEqual(r["defined"], 0)
        self.assertIsNone(r["delta_sr"])
        self.assertEqual(r["fixed_delta_sr"], [None] * 4)
        self.assertIn("undefined Sharpe", r["flags"])
        self.assertIn("under 8", r["flags"])
        self.assertGreater(min(r["delta_points"]), 0)

    def test_week_of_largest_difference_can_differ_from_best_total_week(self):
        self.p[6] = 1040.
        self.p[66] = 1003.
        full = {**self.core, 61: 1, 66: 0}
        r = self.compare(full, self.core)
        self.assertAlmostEqual(r["delta_cash"], 75 - 25 * (1000 + 1003) * .00025)
        self.assertAlmostEqual(r["ex_week_p10"], 0.)
        self.assertIn("extra profit vulnerable to one week or timing", r["flags"])

    def test_removing_an_order_changes_the_next_fill(self):
        self.p[63] = 1010.
        core = {61: 1, 66: 0}
        full = {50: 1, 55: 0, **core}
        r = self.compare(full, core, SLOW_START)
        # Only the simpler rule waits two bars for its first entry at index 61.
        a = fills.observed(self.p, {52: 1, 55: 0, 61: 1, 66: 0})
        b = fills.observed(self.p, {63: 1, 66: 0})
        self.assertAlmostEqual(r["delta_cash"], (a.net_pct - b.net_pct) * 1e4)
        self.assertGreater(r["delta_cash"], 200.)

    def test_reversal_pays_both_sides_and_counts_two_trades(self):
        r = self.compare({1: 1, 6: -1, 11: 0}, self.core)
        self.assertEqual(r["closes"], (2, 1))
        self.assertAlmostEqual(r["delta_cash"], 75 - 25 * (1003 + 1000) * .00025)

    def test_invalid_or_open_plans_and_partial_dates_fail(self):
        for plan in [{1: 1}, {0: 1, 6: 0}, {1: 1, 2: 1, 6: 0}, {110: 1, 111: 0}]:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.compare(plan, self.core)
        with self.assertRaises(ValueError):
            incremental.compare(self.p, {"core": self.core}, FAST, lead="core")
        self.p.pop()
        with self.assertRaises(ValueError):
            self.compare(self.full, self.core)
