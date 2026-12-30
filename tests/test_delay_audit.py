import unittest

from mq import fills
from mq.backtest import Infeasible
from mq.delay_audit import Observations, compare

PRICE = [100 + (i % 7) for i in range(49)]
HOT = ((0, 260),)
SLOW = ((4, 2100),)


class DelayAuditTests(unittest.TestCase):
    def test_cap_preserves_order_confirmation_and_exclusions(self):
        sample = Observations(HOT + SLOW, ((11, 6020), (1, 945)), 2)
        self.assertEqual(sample.capped(), fills.Fresh(
            ((0, 260), (3, 2100)), ((3, 6020), (1, 945)), 2))
        self.assertEqual(sample.reusable[-1], (4, 2100))
        with self.assertRaises(ValueError):
            fills.Fresh(HOT, SLOW)

    def test_unaffected_draws_count(self):
        sample = Observations(HOT, HOT + SLOW)
        first = [0.0] * 49
        second = first.copy()
        second[1] = .75
        result = compare(PRICE, {1: 1, 12: 0}, sample, [first, second, first])
        self.assertEqual((result["draws"], result["changed"]), (3, 1))
        self.assertEqual(result["median_change"], 0)
        self.assertLess(result["min_change"], 0)
        self.assertEqual(result["max_change"], 0)

    def test_no_tail_matches_original_profile(self):
        result = compare(PRICE, {1: 1, 12: 0}, Observations(HOT, HOT), fills.draws(4, 3, 1))
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["observed_sr"], result["capped_sr"])

    def test_invalid_pairs_and_empty_samples(self):
        for x in ((), ((12, 500),), ((True, 100),), ((1, 0),), ((1, .1),), ((-1, 1),)):
            with self.assertRaises(ValueError):
                Observations(HOT, x)
        with self.assertRaises(ValueError):
            Observations(HOT, HOT, -1)
        with self.assertRaises(ValueError):
            compare(PRICE, {1: 1, 12: 0}, Observations(HOT, HOT), [])

    def test_no_silent_drop_of_infeasible_replay(self):
        with self.assertRaises(Infeasible):
            compare(PRICE, {1: 1, 2: 0}, Observations(HOT, SLOW), [[0] * 5])
