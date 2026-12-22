"""A fabricated calendar and synthetic returns for the after-close timing check."""
import random
import unittest
from dataclasses import replace
from datetime import date

from mq.backtest import Market, marks, run
from mq.history import Day, Event, next_day
from mq.news_timing import DelayedRule, classify, discover


def opening(value):
    return (Event(0, "A", value, "after_close"),
            Event(0, "A", -.9, "pre_open"),
            Event(0, "B", -.2, "after_close"),
            Event(0, "B", .1, "pre_open"),
            Event(0, "B", .2, "pre_open"))


def market(count=220):
    rng = random.Random(715)
    today = date(2025, 1, 6)
    price = 2000.
    days = []
    move = 0
    for i in range(count):
        hit = rng.random() < .4
        days.append(Day(today, (price,)*12 + (price+move,), opening(-.6 if hit else -.4)))
        price += move
        move = (-4 if hit else 2) if today.weekday() in (1, 2, 3) else 0
        today = next_day(today)
    return days


class NewsTiming(unittest.TestCase):
    def setUp(self):
        self.rule = DelayedRule("A", -1, -1, "delayed")
        self.days = market(10)

    def test_usable_batches_and_threshold(self):
        day = self.days[1]
        for value, expected in [(-.6, True), (-.59999, False), (.9, False)]:
            d = replace(day, events=opening(value))
            self.assertIs(classify(d, "A", -1), expected)
        for events in ((), opening(-.8)[:4], (opening(-.8)[1],)*5,
                       opening(-.8)+(opening(-.7)[0],),
                       opening(-.8)+(Event(0,"B",.8,"intraday"),)):
            self.assertIsNone(classify(replace(day, events=events), "A", -1))

    def test_delay_and_same_information_control(self):
        self.days[1] = replace(self.days[1], events=opening(-.6))
        self.days[2] = replace(self.days[2], events=opening(-.5))
        delayed = dict(self.rule.plan(self.days, 0, 10))
        control = dict(replace(self.rule, mode="eligible").plan(self.days, 0, 10))
        self.assertEqual([delayed[i*12] for i in (1,2,3,5,6,9)], [0,-2,1,0,0,0])
        self.assertEqual([control[i*12] for i in (1,2,4,5,8,9)], [-2,1,0,0,0,0])
        self.days[2] = replace(self.days[2], events=())
        again = dict(self.rule.plan(self.days, 0, 10))
        self.assertEqual(again[24], delayed[24])
        self.assertEqual(again[36], 0)

    def test_single_move_reversal_cash(self):
        # A $10 rise on Tuesday is unavailable. A $2 fall Wednesday earns
        # two short lots x 25 x $2, followed by one long x 25 x $1 Thursday.
        values = [100,100,110,108,109,109]
        events = [(), opening(-.7), opening(-.1), (), ()]
        ds = [replace(self.days[i], events=events[i], prices=(p,)*12+(v,))
              for i,(p,v) in enumerate(zip(values,values[1:]))]
        path = run(marks(ds), self.rule.plan(ds,0,5), market=Market(cost_bp=0))
        self.assertAlmostEqual(path.net_pct, 125/10000)
        self.assertEqual((path.closes,path.orders,path.active_bars), (2,3,24))

    def test_no_warmup_batch_outside_block(self):
        self.days[1] = replace(self.days[1], events=opening(-1.))
        self.assertEqual(dict(self.rule.plan(self.days,1,10))[12],0)
        for rule in (replace(self.rule,direction=0),replace(self.rule,mode="other")):
            with self.assertRaises(ValueError):
                rule.plan(self.days,0,10)

    def test_side_controls(self):
        self.days[1] = replace(self.days[1], events=opening(-.7))
        self.days[2] = replace(self.days[2], events=opening(-.1))
        for mode, expected in [("equal",(-1,1)), ("hit_only",(-1,0)), ("absence_only",(0,1))]:
            plan = dict(replace(self.rule,mode=mode).plan(self.days,0,10))
            self.assertEqual((plan[24],plan[36]),expected)

    def test_discovery_recovers_one_lag_and_can_abstain(self):
        ds = market()
        result = discover(ds)
        self.assertEqual(len(result["candidates"]),4)
        self.assertEqual(result["selected"],dict(category="A",sentiment=-1,direction=-1))
        for dated in (ds[:8],[replace(d, events=()) for d in ds],
                      [replace(d, prices=(100.,)*13)for d in ds]):
            self.assertIsNone(discover(dated)["selected"])

    def test_opposite_direction_second_half_blocks_recommendation(self):
        ds = market()
        for i in range(len(ds)//2,len(ds)):
            p = ds[i].prices
            ds[i] = replace(ds[i],prices=(p[0],)*12+(2*p[0]-p[-1],))
        self.assertIsNone(discover(ds)["selected"])

    def test_selection_precedes_validation_and_reveal(self):
        from mq.history import History
        from mq.backtest import Timing
        from mq.research import screen, reveal, report
        from unittest.mock import patch
        import json
        ds = market(310)
        def study(days):
            return screen(History(tuple(days),"same"), Timing([1],[0]), horizon=30, draws=3)
        first = study(ds)
        later = [replace(day,events=()) for day in ds]
        a = study(ds[:-90]+later[-90:])
        b = study(ds[:-30]+later[-30:])
        self.assertEqual(a["discovery"]["timing_check"],first["discovery"]["timing_check"])
        self.assertEqual(first,b)
        self.assertTrue(all(len(blocks)==2 for blocks in first["delayed"].values()))
        self.assertIn("one-day wait",report(first))
        self.assertEqual(report(first),report(json.loads(json.dumps(first,sort_keys=True))))
        with patch("mq.news_timing.discover",side_effect=AssertionError("reselected")):
            final = reveal(History(tuple(ds),"same"),first)
        self.assertEqual(len(final["delayed"]),5)
        self.assertEqual(len(final["delayed"]["delayed"]),1)
        n = final["delayed"]["delayed"][0]
        control = final["delayed"]["eligible"][0]
        self.assertEqual((control["orders"],control["closes"]),(n["orders"],n["closes"]))
        self.assertGreater(n["net_pct"],0.)
        self.assertIn("hit_only",report(first,final))
