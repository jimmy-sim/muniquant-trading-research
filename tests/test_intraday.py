"""Fictitious clock, batch and fee examples. The generator is entirely local."""
import unittest
from dataclasses import replace
from datetime import date

from mq.backtest import book_orders, marks
from mq.history import Day, Event, next_day
from mq.intraday import compare, evaluate, exit_comparison, schedule, table, targets


def sample(events=(), step=1, n=7):
    days = []
    day = date(2021, 1, 4)
    for i in range(n):
        items = tuple(Event(k % 12, "ENERGY_COSTS", sign, "intraday")
                      for k, sign in events if k // 12 == i)
        days.append(Day(day, tuple(2000 + step*(12*i+j) for j in range(13)), items))
        day = next_day(day)
    return days


class TestIntraday(unittest.TestCase):
    def test_hold_winner_changes_at_one_bar(self):
        prices = [2000.] * 37
        prices[15:19] = [2001., 2010., 1990., 1991.]
        out = exit_comparison(prices, iter([13, 13]), 1)
        self.assertEqual(out["preferred_hold"][:2], [3, 2])
        self.assertTrue(out["timing_flip"])
        self.assertEqual(out["shorter"]["triggers"], 1)
        self.assertIn("3 / 2", "\n".join(table({"positive": [out]})))
        for hold, r in [(3, out), (2, out["shorter"])]:
            for k, score in enumerate([r["sr"], *r["lag_sr"]]):
                expected = book_orders(prices, {13+k: 1, 13+hold+k: 0})
                self.assertEqual(score, expected.sr)

    def test_shorter_exit_can_split_renewals(self):
        events = [16, 13, 13]
        self.assertEqual(schedule(events, -1, 3), {13:-1, 19:0})
        self.assertEqual(schedule(events, -1, 2), {13:-1, 15:0, 16:-1, 18:0})
        out = exit_comparison(marks(sample()), events, -1)
        self.assertEqual((out["closes"], out["shorter"]["closes"]), (1, 2))
        self.assertEqual(out["triggers"], out["shorter"]["triggers"])
        self.assertGreater(out["shorter"]["costs"], out["costs"])

    def test_identical_closing_boundary(self):
        out = evaluate(sample([(69, -1), (70, -1)]), 0, 7, -1, 0)
        self.assertEqual((out["triggers"], out["shorter"]["triggers"]), (1, 1))
        for r in (out, out["shorter"]):
            self.assertEqual(r["orders"], 2)

    def test_no_activity_does_not_select_length(self):
        out = exit_comparison(marks(sample()), [], 1)
        self.assertEqual(out["preferred_hold"], [None]*4)
        self.assertFalse(out["timing_flip"])
        self.assertEqual(out["shorter"]["points"], [0., 0., 0.])

    def test_invalid_clock_or_insufficient_history(self):
        for events, side, hold in [([0], 1, 3), ([2], 0, 2), ([2.5], -1, 2), ([3], 1, 1)]:
            with self.assertRaises(ValueError):
                schedule(events, side, hold)
        with self.assertRaises(ValueError):
            exit_comparison(marks(sample()), [79], 1)

    def test_first_eligible_bar_and_fee_by_hand(self):
        # A sale at the open of slot 13 gets 2013 and pays the short spread.
        # The position loses three dollars per tonne and pays again at 2016.
        days = sample([(13, -1)])
        orders, _ = targets(days, 0, 7, -1, 0)
        self.assertEqual(orders, {13: -1, 16: 0})
        r = book_orders(marks(days), orders)
        spread = 25 * .00025 * (2013 + 2016)
        self.assertAlmostEqual(r.costs, spread)
        self.assertAlmostEqual(r.net_pct, (-75-spread)/10000)
        self.assertEqual(r.active_bars, 3)
        self.assertEqual(r.returns[:12], (0.,)*12)
        self.assertAlmostEqual(r.returns[12], -25*2013*.00025/1e6)
        self.assertEqual((r.closes, r.orders, r.wins), (1, 2, 0))

    def test_late_reaction_cannot_earn_earlier_move(self):
        days = sample([(13, -1)], 0)
        # The only move is after the event and after the first legal entry.
        days[1] = replace(days[1], prices=(2000,2000)+(1990,)*11)
        for j in range(2,7):
            days[j] = replace(days[j], prices=(1990,)*13)
        out = evaluate(days,0,7,-1,0)
        self.assertGreater(out["sr"], 0)
        self.assertLess(out["lag_sr"][0], 0)

    def test_grouping_expiry_renewal_and_reserve(self):
        days = sample([(j, -1) for j in (2,12,13,13,14,17,23,69,70,71,73)])
        orders, hits = targets(days,0,7,-1,0)
        self.assertEqual(hits,5)
        self.assertEqual(orders,{13:-1,20:0,23:-1,26:0,69:-1,72:0})
        self.assertEqual(evaluate(days,0,7,-1,0)["dates"],2)

    def test_history_warms_the_first_possible_entry(self):
        days = sample([(61,-1)],1,10)
        self.assertEqual(targets(days,4,6,-1,48),({13:-1,16:0},1))
        self.assertEqual(targets(sample([(13,-1)]),0,7,-1,48),({},0))
        self.assertEqual(targets(sample([(61,-1)],0,10),4,6,-1,48),({},0))

    def test_only_closed_prices_in_filter(self):
        days = sample([(61,-1)],1,10)
        v = list(days[5].prices)
        v[2] = 1500
        days[5] = replace(days[5], prices=tuple(v))
        self.assertEqual(targets(days,4,6,-1,48)[0],{13:-1,16:0})
        # An equal mark exactly 48 bars earlier disallows the trade.
        old = list(days[1].prices)
        old[1] = v[1]
        days[1] = replace(days[1], prices=tuple(old))
        self.assertEqual(targets(days,4,6,-1,48)[0],{})
        self.assertEqual(targets(days,4,6,-1,36)[0],{13:-1,16:0})

    def test_direction_and_missing_events(self):
        days = sample([(61,1)],-1,10)
        group = compare(days,[4],6)
        self.assertEqual(len(group),6)
        self.assertEqual(group["positive/fall48"][0]["closes"],1)
        self.assertIsNone(group["negative/rise48"][0]["sr"])
        days[5] = replace(days[5],events=(Event(1,"UNKNOWN",-1,"intraday"),
                                         Event(2,"ENERGY_COSTS",-1,"pre_open")))
        self.assertEqual(targets(days,4,6,-1,0),({},0))

    def test_invalid_book(self):
        for o in ({0:1,5:0}, {5:1}, {5:1,4:0}, {1:1,10:1,25:0}, {3:1,85:0}):
            with self.assertRaises(ValueError):
                book_orders(marks(sample()), o)
