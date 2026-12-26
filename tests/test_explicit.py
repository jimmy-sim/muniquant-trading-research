import unittest
from dataclasses import replace
from datetime import date

from mq import explicit
from mq.history import Day, Event, next_day

PRE = Event(0, "A", .1, "pre_open")
POST = Event(0, "B", -.3, "after_close")
ITEM = Event(0, "C", .6, "pre_open")
RULE = dict(category="C", sign=1, window="pre_open", cut=.60, direction=-1)


def market(n=300, *, reversal=False, weekday=False, costly=False):
    d, price = date(2024, 1, 1), 2000.
    days = []
    for i in range(n):
        hit = d.weekday() == 2 if weekday else i % 2 == 0
        change = (-.1 if costly else -4.) if hit else 4.
        if reversal and i >= n // 2:
            change = -change
        events = (PRE, POST, ITEM) if hit else (PRE, POST)
        days.append(Day(d, (price,) * 4 + (price + change,) * 9, events))
        price += change
        d = next_day(d)
    return days


class OpeningNews(unittest.TestCase):
    def test_signed_contrast_reproducible(self):
        study = explicit.discover(market())
        self.assertEqual(study["tested"], 24)
        self.assertEqual(study["eligible"], 2)
        self.assertEqual(study["selected"], dict(RULE, cut=0.))
        self.assertGreater(min(study["best"]["net_bp"]), 0)
        self.assertEqual(study, explicit.discover(market()))

    def test_no_reward_for_weekday_or_unstable_or_untradeable_relationship(self):
        for series in (market(18), market(reversal=True), market(weekday=True), market(costly=True)):
            self.assertIsNone(explicit.discover(series)["selected"])

    def test_deduplication_cut_and_missing_windows(self):
        days = market(3)
        for extra, want in [
                ((PRE, POST, ITEM, ITEM), {12: -1, 24: 0}),
                ((PRE, ITEM), {}), ((PRE, POST), {}),
                ((PRE, POST, replace(ITEM, strength=.599)), {}),
                ((PRE, POST, replace(ITEM, strength=-.8)), {}),
                ((PRE, POST, replace(ITEM, strength=float("nan"))), {})]:
            days[1] = replace(days[1], events=extra)
            self.assertEqual(explicit.plan(days, **RULE), want)

    def test_zero_strength_explicit_direction_and_consecutive_hold(self):
        days = market(4)
        for i in (1, 2):
            days[i] = replace(days[i], events=(PRE, POST, replace(ITEM, strength=0., zero_sentiment=1)))
        self.assertEqual(explicit.plan(days, **dict(RULE, cut=0.)), {12: -1, 36: 0})

    def test_decision_uses_only_eligible_news(self):
        days = market(10)
        original = explicit.plan(days, **RULE)
        self.assertEqual(list(original)[:2], [24, 36])
        for i, d in enumerate(days):
            future = (replace(ITEM, window="intraday", slot=4),)
            days[i] = replace(d, prices=(1.,) * 13, events=d.events + future)
        self.assertEqual(explicit.plan(days, **RULE), original)
        days[5:] = [replace(d, events=()) for d in days[5:]]
        known = lambda plan: {k: v for k, v in plan.items() if k < 60}
        self.assertEqual(known(explicit.plan(days, **RULE)), known(original))

    def test_outside_declared_search(self):
        for upgrade in (dict(cut=.55), dict(direction=2), dict(sign=0), dict(window="intraday")):
            with self.assertRaises(ValueError):
                explicit.plan(market(5), **dict(RULE, **upgrade))
