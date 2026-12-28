import random
import unittest
from dataclasses import replace
from statistics import median

from mq import concentration as stress, fills, incremental, shortlist
from mq.backtest import hourly_sharpe

FAST = fills.Fresh(((0, 300),), ((0, 300),))


class RollingWindows(unittest.TestCase):
    def test_crossing_two_groups_and_a_loss_every_day(self):
        self.assertEqual(stress.outside_best([-1]*4 + [8, 9] + [-1]*4), -5)
        self.assertEqual(stress.outside_best([-1]*10), -10)
        self.assertIsNone(stress.outside_best([1]*5))
        self.assertEqual(stress.outside_best([10]+[1]*6), 2)
        self.assertEqual(stress.outside_best([1]*6+[10]), 2)

    def test_count_reversals_but_ignore_resizing(self):
        # The close at tick 60 is day 5, the next is day 6, the last is day 11.
        orders = {1: 1, 3: 2, 4: 1, 60: -1, 61: 0, 120: 1, 121: 0}
        run = fills.observed([1000.]*133, orders)
        self.assertEqual(run.closes, 3)
        self.assertEqual(stress.closes_left(run, orders), 1)
        with self.assertRaises(ValueError):
            stress.closes_left(run, orders | {121: 2})
        with self.assertRaises(ValueError):
            stress.closes_left(replace(run, closes=4), orders)

    def test_busiest_window_does_not_change_score(self):
        p = [1000.] * 241
        plan = {}
        for t in range(1, 97, 12):
            plan[t], plan[t+1], p[t+1] = 1, 0, 1004.
        row = shortlist.replay(p, {"a": plan}, {"pool": FAST}, "a", draws=3, seed=7)
        case = row["a"]["cases"]["pool"]
        self.assertEqual((case["closes"], case["outside_busiest"]), (8, 3))
        self.assertGreater(case["rolling_p10"], 0)
        self.assertNotIn("under 8", case["flags"])
        self.assertIn("under eight outside busiest five days", case["watch"])
        self.assertEqual(case["gains"][0][0], case["points"][0])

    def test_subtract_before_choosing_a_window(self):
        prices = [1000.] * 241
        prices[3], prices[51], prices[63] = 1080., 1007., 1006.
        base = {1: 1, 3: 0}
        more = {**base, 49: 1, 51: 0, 61: 1, 63: 0}
        out = incremental.compare(prices, {"a": more, "b": base}, FAST,
                                  lead="a", draws=3)["b"]
        self.assertGreater(out["ex_week_p10"], 0)
        self.assertAlmostEqual(out["ex_rolling_p10"], 0)
        self.assertIn("extra profit depends on five days spanning two groups", out["flags"])


def direct(run, start):
    kept = [r for t, r in enumerate(run.returns, 2) if not start <= (t-1)//12 < start+5]
    return hourly_sharpe(kept)


class MatchedSharpe(unittest.TestCase):
    def test_positive_gap_that_reverses_is_flagged(self):
        prices = [1000.] * 241
        prices[3], prices[111], prices[207] = 997., 1015., 996.
        lead = {1: 1, 3: 0, 109: 1, 111: 0, 205: 1, 207: 0}
        alt = {t: -q for t, q in lead.items()}
        out = incremental.compare(prices, {"a": lead, "b": alt}, FAST,
                                  lead="a", draws=3)["b"]
        self.assertGreater(out["delta_sr"], 0)
        self.assertLess(out["rolling_sr"]["low"], 0)
        self.assertIn("five days can erase the Sharpe lead", out["flags"])

    def test_every_window_matches_direct_deletion(self):
        rng = random.Random(342)
        run = fills.observed([1000.]*2041, {})
        r = replace(run, returns=tuple(rng.uniform(-.004, .004) for _ in run.returns))
        scores = list(stress._omissions(r))
        self.assertEqual(len(scores), 166)
        for i, sr in enumerate(scores):
            self.assertAlmostEqual(sr, direct(r, i), places=11)

    def test_pair_gaps_before_median_and_range(self):
        rng = random.Random(718)
        empty = fills.observed([1000.]*241, {})
        def sample():
            return replace(empty, returns=tuple(rng.uniform(-.01, .01) for _ in empty.returns))
        a, b = [sample() for _ in range(5)], [sample() for _ in range(5)]
        expected = [median(direct(x, i) - direct(y, i) for x, y in zip(a, b))
                    for i in range(16)]
        row = stress.paired_sharpe(a, b)
        self.assertEqual(row["valid"], 16)
        self.assertAlmostEqual(row["low"], min(expected))
        self.assertAlmostEqual(row["high"], max(expected))
        self.assertAlmostEqual(stress.paired_sharpe(b, a)["low"], -row["high"])

    def test_one_undefined_window_invalidates_range(self):
        p = [1000.] * 121
        p[2], p[100] = 1003., 997.
        one = fills.observed(p, {1: 1, 2: 0})
        two = fills.observed(p, {1: 1, 2: 0, 99: 1, 100: 0})
        row = stress.paired_sharpe([two, one], [two, two])
        self.assertEqual(row, dict(valid=5, windows=6, low=None, high=None))
        with self.assertRaises(ValueError):
            stress.paired_sharpe([one], [two, two])
        with self.assertRaises(ValueError):
            stress.paired_sharpe([one], [replace(two, returns=two.returns[1:])])

    def test_constant_returns_and_sharpe_cap(self):
        empty = fills.observed([1000.] * 121, {})
        constant = replace(empty, returns=(.0001,)*119)
        self.assertEqual(list(stress._omissions(constant)), [None]*6)
        positive = replace(empty, returns=(.001, .002)*59+(.002,))
        self.assertEqual(list(stress._omissions(positive)), [10]*6)
