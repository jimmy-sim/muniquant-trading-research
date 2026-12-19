import unittest
from decimal import Decimal as D

from mq.replay import Bar, Config, fixture, replay


class ReplayTests(unittest.TestCase):
    def test_decision_then_fill_then_profit(self):
        rows = replay(fixture())
        self.assertEqual([r.target for r in rows], [1, 0, 0, 0, 0])
        self.assertEqual([r.source for r in rows], [None, 0, 1, 2, 3])
        self.assertEqual([r.fill_lots for r in rows], [0, 1, -1, 0, 0])
        self.assertEqual([r.pnl for r in rows], [0, 0, 2, 0, 0])  # never earn +10
        self.assertEqual([r.cost for r in rows], [0, D("1.10"), D("1.12"), 0, 0])
        self.assertEqual([r.equity for r in rows],
                         [1000, D("998.90"), D("999.78"), D("999.78"), D("999.78")])
        self.assertEqual([r.completed for r in rows], [0, 0, 1, 1, 1])

    def test_future_observations_do_not_change_prefix(self):
        tape = fixture()
        prefix = replay(tape[:2])
        self.assertEqual(prefix, replay(tape[:2] + [Bar(2, 150, -1)])[:2])
        self.assertEqual(prefix[-1].completed, 0)
        self.assertEqual(prefix[-1].lots, 1)  # no forced liquidation

    def test_gross_and_delayed_net(self):
        self.assertEqual(replay(fixture(), Config(cost_bps=0))[-1].equity, 1002)
        rows = replay(fixture(), Config(delay=2))
        self.assertEqual([r.fill_lots for r in rows], [0, 0, 1, -1, 0])
        self.assertEqual(rows[-1].equity, D("994.79"))

    def test_signal_now_cannot_fill_now(self):
        bars = [Bar(0, 100, 0), Bar(1, 100, 1), Bar(2, 125, 0)]
        rows = replay(bars, Config(cost_bps=0))
        self.assertEqual([r.lots for r in rows], [0, 0, 1])
        self.assertEqual(rows[-1].equity, 1000)

    def test_lot_rounding_and_cap(self):
        self.assertEqual(replay(fixture(), Config(lot_size=2))[-1].completed, 0)
        rows = replay(fixture(), Config(exposure=1, lot_size=2, max_lots=3))
        self.assertEqual(rows[1].lots, 3)
        self.assertEqual(rows[2].pnl, 12)
        self.assertEqual(rows[2].cost, D("6.72"))
        self.assertEqual(rows[2].completed, 1)

    def test_hold_short_until_flat(self):
        bars = [Bar(0, 100, -1), Bar(1, 100, -1), Bar(2, 90, 0), Bar(3, 95, 0)]
        rows = replay(bars, Config(cost_bps=0))
        self.assertEqual([r.lots for r in rows], [0, -2, -2, 0])
        self.assertEqual(rows[-1].equity, 1010)
        self.assertEqual(rows[-1].completed, 1)

    def test_two_round_trips_require_four_fills(self):
        bars = [Bar(h, 100, news) for h, news in enumerate([1, 0, -1, 0, 0])]
        rows = replay(bars)
        self.assertEqual(sum(r.fill_lots != 0 for r in rows), 4)
        self.assertEqual(rows[-1].completed, 2)

    def test_reject_unsupported_tapes_and_assumptions(self):
        for bars in [[Bar(1, 100, 0)], [Bar(0, 0, 1)], [Bar(0, 100, 4)],
                     [Bar(0, 100, 1), Bar(1, 100, -1), Bar(2, 100, 0)]]:
            with self.assertRaises(ValueError):
                replay(bars)
        for c in [Config(delay=0), Config(cost_bps=-1), Config(exposure=2)]:
            with self.assertRaises(ValueError):
                replay(fixture(), c)
