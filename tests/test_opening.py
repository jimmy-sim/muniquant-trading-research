"""Artificial day, clock, news and timing fixtures. No external inputs."""
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mq import fills, opening, research, selection, stability
from mq.history import Day, Event, History, next_day, fixture
from mq.backtest import Timing
from mq.signals import Rule

HOT = fills.Fresh(((0, 205),), ((0, 205),))
DELAY = fills.Fresh(((1, 725),), ((1, 725),))
RULE = dict(window="after_close", category="SYNTH", sign=-1, weekday=1, direction=-1)
PRE = Event(0, "A", .3, "pre_open")
POST = Event(0, "B", -.4, "after_close")
HIT = Event(0, "SYNTH", -.5, "after_close")


def planted(n=650, *, flip_after=None, weekday_only=False):
    d = date(2020, 1, 6)
    value = 2000.
    days = []
    for i in range(n):
        flag = (i//5) % 2 == 0
        events = [PRE, POST]
        if flag:
            events.append(HIT)
        move = 0.
        if d.weekday() == 1:
            move = 12. if weekday_only or not flag else -12.
            if flip_after is not None and i >= flip_after:
                move = -move
        p = [value]
        for j in range(12):
            value += (move if j == 3 else 0.) + (.1 if (j+i)%2 == 0 else -.1)
            p.append(value)
        days.append(Day(d,tuple(p),tuple(events)))
        d = next_day(d)
    return History(tuple(days),"planted-test")


class WeekdayTests(unittest.TestCase):
    def test_eligibility_timing_and_controls(self):
        days = planted(17).days
        def positions(mode):
            return opening.plan(days, 0, 17, mode=mode, **RULE)
        self.assertEqual(positions("both"), [(12,-1),(24,0),(72,1),(84,0),(132,-1),(144,0)])
        self.assertEqual(positions("hit"),[(12,-1),(24,0),(132,-1),(144,0)])
        self.assertEqual(positions("absent"),[(72,1),(84,0)])
        self.assertEqual(positions("long"),[(12,1),(24,0),(72,1),(84,0),(132,1),(144,0)])
        self.assertEqual(positions("short"),[(12,-1),(24,0),(72,-1),(84,0),(132,-1),(144,0)])
        # First date and reserve are excluded even when Tuesday.
        self.assertEqual(opening.plan(days,1,7,mode="both",**RULE),[])
        self.assertEqual(opening.plan(days,1,8,mode="both",**RULE),[(60,1),(72,0)])

    def test_invalid_absence_and_duplicates(self):
        days = list(planted(3).days)
        def decide(*events):
            days[1] = replace(days[1],events=events)
            return opening.plan(days,0,3,mode="both",**RULE)
        for events in [(), (PRE,), (POST,), (PRE,HIT,HIT), (PRE,POST,replace(HIT,strength=float("nan"))),
                       (PRE,POST,replace(HIT,window="intraday")), (PRE,POST,replace(HIT,strength=1.2))]:
            with self.subTest(events=events):
                self.assertEqual(decide(*events),[])
        self.assertEqual(decide(PRE,POST), [(12,1),(24,0)])
        self.assertEqual(decide(PRE,POST,Event(0,"SYNTH",0.,"after_close",-1)),[(12,-1),(24,0)])
        self.assertEqual(decide(PRE,POST,replace(HIT,window="pre_open")), [(12,1),(24,0)])

    def test_future_news_and_prices_never_change_targets(self):
        days = list(planted(19).days)
        expected = opening.plan(days,0,19,mode="both",**RULE)
        for i, day in enumerate(days):
            days[i]=replace(day,prices=tuple(5000.-v for v in day.prices),
                            events=day.events+(replace(HIT,slot=8,window="intraday"),))
        self.assertEqual(opening.plan(days,0,19,mode="both",**RULE),expected)

    def test_no_fallback_on_bad_parameters(self):
        days=planted(10).days
        for bad in [dict(weekday=5),dict(sign=0),dict(window="intraday"),dict(direction=0),dict(mode="maybe")]:
            with self.subTest(case=bad),self.assertRaises(ValueError):
                opening.plan(days,0,9,**{**RULE,"mode":"both",**bad})

    def test_finds_planted_contrast_and_is_reproducible(self):
        ds=planted(500).days
        info=opening.discover(ds)
        self.assertEqual(info["selected"],RULE)
        self.assertEqual(info["tested"],60)
        self.assertGreater(info["eligible"],0)
        self.assertEqual(info,opening.discover(ds))
        self.assertLessEqual(info["stress"],.05)
        specs=opening.controls(info)
        self.assertEqual([s["rule"]["mode"] for s in specs],list(opening.MODES))
        self.assertEqual(selection.decisions(specs[0],ds,{},0,17),
                         {12:-1,24:0,72:1,84:0,132:-1,144:0})

    def test_reject_one_leg_drift_reversals_and_thin_samples(self):
        for data in [planted(500,flip_after=250),planted(500,weekday_only=True),
                     planted(45),fixture(200)]:
            info=opening.discover(data.days)
            self.assertIsNone(info["selected"])
            self.assertFalse(opening.controls(info))

    def test_multiple_search_penalty_can_block_stable_candidate(self):
        with patch.object(opening.Random,"choice",return_value=1.):
            info=opening.discover(planted(350).days)
        self.assertTrue(any(r["stable"] for r in info["rows"]))
        self.assertEqual(info["stress"],1)
        self.assertIsNone(info["selected"])

    def test_news_controls_and_missing_leg_warnings(self):
        info = dict(selected=RULE)
        both, hit, absent, long, short = [s["label"] for s in opening.controls(info)]
        rows = {name: [dict(sr=1., net_pct=.1, ex_best_pct=.05) for _ in range(2)]
                for name in (both, hit, absent, long, short)}
        rows[both][0].update(sr=2.)
        rows[both][1].update(ex_best_pct=-.01)
        rows[hit][1].update(net_pct=-.01)
        table = opening.comparison(info, dict(rows=rows))
        self.assertNotIn("weekday alone", table[-2])
        for issue in ("weekday alone", "best trade essential", "no net gain on hit dates"):
            self.assertIn(issue, table[-1])
        rows[short][1].update(sr=None)
        self.assertIn("undefined Sharpe", opening.comparison(info, dict(rows=rows))[-1])
        del rows[hit]
        self.assertIn("Incomplete comparison", opening.comparison(info, dict(rows=rows))[-1])
        self.assertIn("unavailable", stability.warnings(
            {both: dict(components=[hit], review=dict(flags=[]))}, both))

    def test_end_to_end_freeze_and_reserve(self):
        data=planted()
        r=research.screen(data,Timing((0,),(0,)),50,3,fresh=HOT,personal=DELAY)
        fresh=r["fresh"]
        self.assertEqual(fresh["discovery"]["opening"]["selected"],RULE)
        decision=fresh["decision"]
        side=[x for x in decision["shortlist"] if x["kind"]=="opening"]
        self.assertEqual(len(side),5)
        self.assertTrue(set(decision["order"]).isdisjoint(s["label"]for s in side))
        self.assertIn("sensitive",research.report(r))
        original=research.encode(r)
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/"run"
            research.record_screen(directory,r)
            frozen,out=research.record_final(directory,data)
            self.assertEqual(research.encode(r), original)
            self.assertEqual(research.encode(frozen), original)
            self.assertEqual((directory/"final.md").read_text(),research.report(r,out))
            self.assertEqual(set(out["fresh"]["personal_check"]["rows"]),
                             set(v["label"]for v in decision["shortlist"]))
            main=side[0]["label"]
            self.assertEqual(out["fresh"]["stability"][main]["components"],[x["label"] for x in side[1:3]])
            self.assertGreater(out["fresh"]["rows"][main][0]["sr"],0)
            with self.assertRaises(FileExistsError):research.record_final(directory,data)
        changed=planted(flip_after=600)
        # Compare each evaluation using its own data and digest.
        changed=replace(changed,digest="changed")
        s=research.screen(changed,Timing((0,),(0,)),50,3,fresh=HOT,personal=DELAY)
        self.assertEqual(s["fresh"],fresh)
        self.assertLess(research.reveal(changed,s)["fresh"]["rows"][main][0]["sr"],0)
        with self.assertRaises(ValueError):research.reveal(changed,r)

    def test_candidate_frozen_before_validation(self):
        original=planted()
        changed=planted(flip_after=500)
        args=Timing((0,),(0,)),50,3
        a=research.screen(original,*args,fresh=HOT)["fresh"]
        b=research.screen(changed,*args,fresh=HOT)["fresh"]
        self.assertEqual(a["discovery"]["opening"],b["discovery"]["opening"])
        self.assertEqual(opening.controls(a["discovery"]["opening"]),opening.controls(b["discovery"]["opening"]))
        self.assertNotEqual(a["validation"]["rows"],b["validation"]["rows"])


class PersonalTimingTests(unittest.TestCase):
    def test_profit_and_winner_can_change(self):
        ds=list(fixture(4).days)
        for i in range(4):
            ds[i]=replace(ds[i], prices=(2000.,)*13 if i==0 else (2010.,)*13)
        ds[1]=replace(ds[1],prices=(2000.,2020.)+(2010.,)*11)
        feats={"x":[0,1,0,0]}
        specs=list(selection.prior_specs([Rule("x"),Rule("x",-1)],None))[:2]
        base,_=selection.assess(ds,feats,[0],4,specs,HOT,3,77)
        rec=dict(decision=dict(lead="+x",shortlist=specs),personal_profile=vars(DELAY),
                 n=3,horizon=4,seed=77)
        alt=selection.personal_check(ds,feats,[0],rec,base)
        self.assertEqual(alt["rows"]["+x"][0]["flags"],["profit sign changed"])
        self.assertIn("order vs lead reversed",alt["rows"]["-x"][0]["flags"])
        self.assertEqual(rec["decision"]["lead"],"+x")
        rec["personal_profile"]=vars(HOT)
        for cases in selection.personal_check(ds,feats,[0],rec,base)["rows"].values():
            self.assertFalse(cases[0]["flags"])
            self.assertEqual(cases[0]["pooled"],cases[0]["personal"])

    def test_no_personal_only_without_main_profile(self):
        with self.assertRaisesRegex(ValueError,"fresh-pairs"):
            research.screen(fixture(140), Timing((1,),(1,)),20,3,personal=HOT)

    def test_personal_unavailable_with_no_trades(self):
        data=fixture(20)
        specs=list(selection.prior_specs([Rule("x")],None))[:1]
        rec=dict(decision=dict(lead=None,shortlist=specs),personal_profile=vars(DELAY),
                 n=3,horizon=20,seed=77)
        features={"x":[0]*20}
        base,_=selection.assess(data.days,features,[0],20,specs,HOT,3,77)
        review=selection.personal_check(data.days,features,[0],rec,base)
        self.assertEqual(review["rows"]["+x"][0]["flags"],["undefined Sharpe"])


if __name__=="__main__":
    unittest.main()
