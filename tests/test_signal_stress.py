import unittest

from mq.backtest import Infeasible
from mq.signal_stress import single_change


class SingleChangeTests(unittest.TestCase):
    def setUp(self):
        self.prices = [100.] * 49
        self.schedule = [(12, 1), (24, 1), (36, 0)]

    def test_missed_entry_uses_next_repeated_target(self):
        self.prices[12], self.prices[24], self.prices[36] = 101., 105., 103.
        base, (late,) = single_change(self.prices, iter(self.schedule), {12: 0}, lag=0)
        self.assertEqual((base.step, late.step, late.closes, late.orders), (None, 12, 1, 2))
        self.assertAlmostEqual(base.net_pct * 10000, 25 * (2 - .00025 * 204))
        self.assertAlmostEqual(late.net_pct * 10000, 25 * (-2 - .00025 * 208))

    def test_one_replacement_at_a_time(self):
        p = [(12, 2), (24, -1), (36, 0)]
        base, (skip, resize) = single_change(self.prices, p, {12: 0, 24: 1})
        self.assertEqual((base.closes, skip.closes, resize.closes), (2, 1, 1))
        self.assertEqual((base.orders, skip.orders, resize.orders), (3, 2, 3))
        self.assertEqual((base.costs, skip.costs, resize.costs), (3.75, 1.25, 2.5))
        self.assertEqual(p, [(12, 2), (24, -1), (36, 0)])

    def test_unexpected_entry_exits_on_time(self):
        base, (trade,) = single_change(self.prices, [(12, 0), (24, 0), (36, 0)],
                                       {12: 0, 24: -1})
        self.assertIsNone(base.sr)
        self.assertEqual((trade.step, trade.closes, trade.orders), (24, 1, 2))
        self.assertAlmostEqual(trade.net_pct * 10000, -1.25)

    def test_shift_both_entry_and_exit(self):
        self.prices[13], self.prices[25], self.prices[37] = 105., 104., 106.
        base, (case,) = single_change(self.prices, self.schedule, {24: 0})
        self.assertAlmostEqual(base.net_pct * 10000, 25 * (1 - .00025 * 211))
        self.assertAlmostEqual(case.net_pct * 10000, 25 * (-1 - .00025 * 209))

    def test_activity_can_fall_under_eight(self):
        dates = [(i * 12, i % 2) for i in range(1, 17)]
        base, (case,) = single_change([100.] * (17 * 12 + 1), dates, {36: 0})
        self.assertEqual((base.closes, case.closes), (8, 7))

    def test_rejects_bad_schedules_and_limits(self):
        for bad in ([], [(12, 0), (12, 0)], [(24, 0), (12, 0)], [(12, 1)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                single_change(self.prices, bad, {})
        for bad in ({11: 1}, {36: 1}, {12: True}, {12.: 0}, {12: 1.25}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                single_change(self.prices, self.schedule, bad)
        with self.assertRaises(Infeasible):
            single_change(self.prices, self.schedule, {12: -5})
        for lag in (True, 1.5, -1, 4):
            with self.assertRaises(ValueError):
                single_change(self.prices, self.schedule, {}, lag=lag)
        with self.assertRaises(ValueError):
            single_change(self.prices[:-1], self.schedule, {})
