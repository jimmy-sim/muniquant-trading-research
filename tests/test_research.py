import csv
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

from mq.backtest import Infeasible, Market, Timing, marks, run, timing_summary
from mq.history import Day, Event, fixture, read_history
from mq.research import (evaluate, finalists, record_final, record_screen, report, screen,
                         summary_key, target_days, timing_draws)
from mq.scoring import full_path_sharpe, points
from mq.signals import (Rule, boundary_support, boundary_votes, build, categories,
                        correlation, exits, frequent_agreement)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.daily = [("2026-01-02", "Fri", 100, 101, 99, 100, 12)]
        self.hourly = [(f"2026-01-02 {i:02}:00", f"2026-01-02 {i+1:02}:00",
                        "Fri", 100, 101, 99, 100, 1, 0.1) for i in range(8, 20)]
        self.news = [(1, "2026-01-02 09:43", "Fri", "intraday", "TEST", "negative",
                      0.8, "Fixture", "2026-01-02 10:00"),
                     (2, "2026-01-02 21:00", "Fri", "after_close", "TEST", "positive",
                      0.6, "Outside", "2026-01-05 08:00")]

    def load(self):
        fields = "weekday open high low close volume_lots"
        for name, cols, rows in [
            ("prices_daily", "date " + fields, self.daily),
            ("prices_hourly", "timestamp bar_end " + fields + " avg_spread_usd", self.hourly),
            ("news", "news_id timestamp weekday window category sentiment strength headline "
                     "tradable_from_bar", self.news),
        ]:
            with (self.path / (name + ".csv")).open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(cols.split())
                w.writerows(rows)
        return read_history(self.path)

    def test_destination_and_weekend_cutoff(self):
        data = self.load()
        self.assertEqual(data.pending, 1)
        self.assertEqual(data.days[0].events, (Event(2, "TEST", -0.8, "intraday"),))
        self.assertEqual(data.digest, self.load().digest)
        self.assertNotIn("Fixture", repr(data))

    def test_zero_strength_still_has_a_news_sign(self):
        self.news[0] = (*self.news[0][:6], 0, *self.news[0][7:])
        event = self.load().days[0].events[0]
        self.assertEqual((event.strength, event.sentiment), (0, -1))

    def test_missing_duplicate_or_discontinuous_hours(self):
        self.hourly[1] = self.hourly[0]
        with self.assertRaisesRegex(ValueError, "clock"):
            self.load()
        self.hourly.pop()
        with self.assertRaisesRegex(ValueError, "12 bars"):
            self.load()

    def test_discontinuity_and_bad_volume(self):
        self.hourly[1] = (*self.hourly[1][:3], 101, *self.hourly[1][4:])
        with self.assertRaisesRegex(ValueError, "Discontinuous"):
            self.load()
        self.hourly[1] = (*self.hourly[1][:3], 100, *self.hourly[1][4:])
        self.daily[0] = (*self.daily[0][:-1], 13)
        with self.assertRaisesRegex(ValueError, "rollup"):
            self.load()

    def test_duplicate_and_early_news(self):
        self.news.append(self.news[0])
        with self.assertRaisesRegex(ValueError, "Repeated"):
            self.load()
        self.news.pop()
        self.news[0] = (*self.news[0][:-1], "2026-01-02 09:00")
        with self.assertRaisesRegex(ValueError, "timing"):
            self.load()

    def test_missing_category(self):
        self.news[0] = (*self.news[0][:4], "", *self.news[0][5:])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.load()


class ReplayTests(unittest.TestCase):
    def test_observation_clock_never_changes_account_or_fill(self):
        prices = (100, 110, 112, *((112,) * 22))
        plan = [(0, 1), (12, 0)]
        post = run(prices, plan)
        pre = run(prices, plan, before_fill=True)
        # Enter at 110. The first sampled balance precedes the fee.
        # Close at 112. The next hour shows that exit fee even while flat.
        path = [1_000_000, 1_000_000] + [1000049.3125] * 11 + [1000048.6125] * 12
        self.assertEqual((post.net_pct, post.costs, post.closes), (pre.net_pct, pre.costs, pre.closes))
        self.assertEqual(pre.returns[0], 0)
        self.assertAlmostEqual(pre.returns[1], 49.3125/1_000_000)
        self.assertAlmostEqual(pre.returns[12], -.7/1000049.3125)
        self.assertAlmostEqual(pre.sr, float(full_path_sharpe(path)))

    def test_same_median_draw_for_sampling_diagnostics(self):
        prices = marks(fixture(12).days)
        samples = [(d,) * 24 for d in (0, 2, 1)]
        features = {"x": [1, 1, 0, -1] * 3}
        rule = Rule("x")
        result = evaluate(rule, features, 0, prices, samples)
        chosen = samples[result["sample_index"]]
        plan = rule.plan(features, 0, 12)
        self.assertEqual(result["sr"], sorted(run(prices, plan, d).sr for d in samples)[1])
        self.assertEqual(result["sr"], run(prices, plan, chosen).sr)
        self.assertEqual(result["before_sr"], run(prices, plan, chosen, before_fill=True).sr)

    def test_two_pm_changes_only_subsequent_returns(self):
        prices = tuple(range(100, 125))
        f = {"x": [1, 1]}
        # First live hour unavailable. Five morning moves, then six after 14.
        for style, gross, count in (("signal", 275, 2), ("morning", 125, 2),
                                    ("afternoon", 150, 2), ("staged", 425, 3)):
            plan = Rule("x", exit=style).plan(f, 0, 2)
            trade = run(prices, plan, market=Market(cost_bp=0))
            self.assertEqual(target_days(plan), 1)
            self.assertEqual((trade.long_net, trade.orders, trade.closes), (gross, count, 1))
        with self.assertRaisesRegex(ValueError, "intraday"):
            run(prices, [(4, 1), (6, 2), (12, 0)])
        with self.assertRaisesRegex(Infeasible, "coincide"):
            run(prices, [(0, 1), (4, 0)], (3, 0, 0, 0))

    def test_first_tick_cost_held_hours_and_decimal_reference(self):
        # The first 100 -> 110 is untradable. Enter at 110 and exit at 112.
        # 25 * 2 gross, both sides pay 2.5 bp. Flat hours still count.
        prices = (100, 110, 112, *((112,) * 22))
        r = run(prices, [(0, 1), (12, 0)])
        self.assertEqual((r.active_bars, r.orders, r.closes), (11, 2, 1))
        self.assertAlmostEqual(r.costs, 1.3875)
        self.assertAlmostEqual(r.long_net, 48.6125)
        self.assertEqual(len(r.returns), 24)
        self.assertAlmostEqual(r.returns[0], -0.6875 / 1_000_000)
        self.assertAlmostEqual(r.returns[1], 50 / (1_000_000 - 0.6875))
        self.assertAlmostEqual(r.returns[11], -0.7 / (1_000_000 + 50 - 0.6875))
        self.assertTrue(all(x == 0 for x in r.returns[12:]))
        equity = [1_000_000, 999999.3125] + [1000049.3125] * 10 + [1000048.6125] * 13
        self.assertAlmostEqual(r.sr, float(full_path_sharpe(equity)))

    def test_uncapped_float_parity(self):
        p = marks(fixture(35).days)
        r = run(p, [(0, 1), (48, 0), (168, -1), (264, 0)])
        equity = [1_000_000]
        for x in r.returns:
            equity.append(equity[-1] * (1 + x))
        self.assertLess(abs(r.sr), 10)
        self.assertAlmostEqual(float(full_path_sharpe(equity)), r.sr, places=8)

    def test_resize_reversal_and_split_cost(self):
        r = run((100,) * 49, [(0, 1), (12, 2), (24, -1), (36, 0)])
        self.assertEqual((r.orders, r.closes, r.long_count, r.peak_lots), (4, 2, 1, 2))
        self.assertAlmostEqual(r.long_net, -2.50)
        self.assertAlmostEqual(r.short_net, -1.25)
        self.assertEqual(r.scenarios(), [0.25] * 3)

    def test_unheld_hours_and_zero_variance(self):
        r = run((100,) * 25, [(0, 0), (12, 0)])
        self.assertIsNone(r.sr)
        self.assertEqual(r.scenarios(), [0] * 3)
        self.assertIsNone(timing_summary([r])["sr_p10"])
        with self.assertRaises(Infeasible):
            run((100,) * 25, [(0, 1), (12, 0)], market=Market(cost_bp=0)).scenarios()

    def test_one_clip_equity_and_flat_reserve(self):
        p = (100,) * 37
        with self.assertRaisesRegex(Infeasible, "cap"):
            run(p, [(0, 3), (12, -3), (24, 0)])
        with self.assertRaisesRegex(Infeasible, "exposure"):
            run(p, [(0, 1), (12, 0)], market=Market(initial=2400))
        for plan in ([(0, 1)], [(24, 1)], [(0, 1.5)], [(1, 1)], [(12, 0), (0, 1)]):
            with self.assertRaises(ValueError):
                run(p, plan)

    def test_delay_sources_and_delayed_flatten(self):
        p = (100, 110, 120, 130, *((140,) * 9), 150, *((160,) * 11))
        sample = Timing((2,), (0,)).draw(2, 17)
        r = run(p, [(0, 1), (12, 0)], sample, Market(cost_bp=0))
        self.assertEqual((r.long_net, r.active_bars), (250, 9))
        r = run(p, [(0, 1), (12, 0)], 1, Market(cost_bp=0))
        self.assertEqual((r.long_net, r.active_bars), (750, 11))
        self.assertEqual(timing_draws(Timing((2,), (0, 1)), 4, 3, 71),
                         timing_draws(Timing((2,), (0, 1)), 4, 3, 71))
        with self.assertRaises(ValueError):
            Timing((), (0,))
        with self.assertRaises(ValueError):
            Timing((1,), (4,))
        with self.assertRaises(ValueError):
            timing_draws(Timing((1,), (0,)), 4, 2, 71)

    def test_noon_news_waits_for_eligible_bar(self):
        p = tuple(range(100, 125))
        plan = Rule("noon.all").plan({"noon.all": [1, 1]}, 0, 2)
        r = run(p, plan, Timing((2,), (0,)).draw(2, 5), Market(cost_bp=0))
        self.assertEqual((r.active_bars, r.long_net), (8, 200))


class BoundaryTests(unittest.TestCase):
    def day(self, signs=(), count=4, number=5):
        events = [Event(0, "A", x, "pre_open") for x in signs]
        events.extend(Event(0,"OTHER",1,"pre_open") for _ in range(count-len(events)))
        return Day(date(2026,1,number), (100,)*13, tuple(events))

    def test_absence_requires_valid_opening(self):
        for day in (self.day(count=0),self.day(count=3),self.day([-1,-1]),self.day([0]),
                    self.day(number=6),self.day(number=25)):
            self.assertIsNone(boundary_votes(day,"A"))
        d=self.day()
        after=tuple(replace(e,window="after_close") for e in d.events)
        self.assertIsNone(boundary_votes(replace(d,events=after),"A"))
        self.assertEqual(boundary_votes(d,"A"),(-1,0))
        self.assertEqual(boundary_votes(self.day(number=26),"A"),(-1,0))

    def test_sign_and_window(self):
        self.assertEqual(boundary_votes(self.day([-1,1]),"A"),(1,1))
        self.assertEqual(boundary_votes(self.day([1]),"A"),(-1,-1))
        d=self.day()
        for e in (Event(0,"A",-1,"after_close"),Event(0,"A",-1,"intraday"),Event(1,"A",-1,"intraday")):
            self.assertEqual(boundary_votes(replace(d,events=(e,)+d.events),"A"),(-1,0))
        d=replace(d,events=d.events+(Event(0,"A",0,"pre_open",-1),))
        self.assertEqual(boundary_votes(d,"A"),(1,1))

    def test_counts_independent_of_prices_and_capped_at_three(self):
        days=[self.day([-1]),self.day([1]),self.day(),self.day(count=2)]
        self.assertEqual(boundary_support(days,["B","C","D","A"]),{})
        stats=boundary_support(days,["A","B"])
        self.assertEqual(stats,{"A":{"negative":1,"other":2,"explicit":1}})
        self.assertEqual(stats,boundary_support([replace(d,prices=(5,)*13) for d in days],["A","B"]))

    def test_matched_comparison_same_clock(self):
        days=[self.day([-1]),self.day([-1]),self.day(),self.day([1]),self.day([-1])]
        f=build(days,["A"],batch_category="A")
        r=Rule("batch.A")
        self.assertEqual(r.plan(f,0,5),[(0,0),(12,1),(24,-1),(36,-1),(48,0)])
        self.assertEqual(r.counterpart().plan(f,0,5),[(0,0),(12,1),(24,0),(36,-1),(48,0)])
        self.assertEqual(replace(r,side=-1).counterpart(),Rule("explicit.A",-1))
        self.assertEqual(finalists([r], [r,r.counterpart()]),[r,r.counterpart()])
        with self.assertRaises(ValueError):
            replace(r,exit="staged").plan(f,0,5)
        with self.assertRaises(ValueError):
            Rule("sma20",other="explicit.A").plan(f,0,5)


class SignalsTests(unittest.TestCase):
    def test_agreement_requires_two_unique_eligible_votes(self):
        a = Event(0, "A", .1, "after_close")
        b = Event(0, "B", .9, "pre_open")
        batches = [(a,b), (a,), (a,a,b), (a,replace(b,slot=1)), (a,replace(b,strength=-.9)),
                   (a,replace(b,window="intraday")), (replace(a,strength=-.1),replace(b,strength=-.9))]
        ds = [Day(date(2026, 1, 5), (100,) * 13, events) for events in batches]
        self.assertEqual(frequent_agreement(ds, ["B","A"]), {"agree.A.B":2})
        f = build(ds, ["A","B"], "agree.A.B")
        self.assertEqual(f["agree.A.B"], [1,0,0,0,0,0,-1])
        self.assertEqual(frequent_agreement(ds, ["A"]), {})

    def test_agreement_tie_break_and_held_signal(self):
        events = tuple(Event(0, x, .5, "pre_open") for x in "CBA")
        ds = [Day(date(2026,1,5), (100,) * 13, events)]
        self.assertEqual(next(iter(frequent_agreement(ds, ["C","B","A"]))), "agree.A.B")
        f = {"agree.A.B":[1,1,1,-1,1]}
        base = Rule("agree.A.B")
        self.assertEqual(base.plan(f,0,5), [(0,0),(12,1),(24,1),(36,-1),(48,0)])
        plan = replace(base, exit="staged").plan(f,0,5)
        self.assertEqual(plan, [(0,0),(6,0),(12,1),(18,2),(24,1),(30,2),(36,-1),(42,-2),(48,0)])
        r = run((100,)*61, plan)
        self.assertEqual((r.closes, r.peak_lots, r.active_bars, target_days(plan)), (2,2,36,3))
        self.assertEqual(r.costs, 10 * .625)
        with self.assertRaises(ValueError):
            replace(base,other="y").plan(f,0,5)
    def test_causal_closes_and_executable_news(self):
        ds = [Day(date(2026, 1, i), (100, *((101,) * 12))) for i in range(5, 10)]
        ds[3] = replace(ds[3], prices=(100,) * 13, events=(
            Event(0, "A", -0.6, "after_close"), Event(4, "A", 0.2, "intraday"),
            Event(5, "A", -1, "intraday")))
        f = build(ds, categories(ds))
        self.assertEqual(f["streak3"], [0, 0, 0, -1, 0])
        self.assertEqual(f["open.all"][3], -1)
        self.assertEqual(f["noon.all"][3], 1)
        self.assertEqual(f["pre.A.Thu"][3], 0)
        self.assertEqual(f["open.present.A"][0], 0)

    def test_holds_do_not_rearm_on_same_episode(self):
        raw = [1, 1, 1, 1, 0, -1, 0, 1]
        self.assertEqual(exits(raw, "hold1"), [1, 0, 0, 0, 0, -1, 0, 1])
        self.assertEqual(exits(raw, "hold2"), [1, 1, 0, 0, 0, -1, -1, 1])
        self.assertEqual(exits(raw, "max2"), [1, 1, 0, 0, 0, -1, 0, 1])
        self.assertEqual(exits(raw, "short"), [0, 0, 0, 0, 0, -1, 0, 0])
        q = Rule("x", other="y", weight=2).plan({"x": [1, -1, 1], "y": [1, 1, 1]}, 0, 3)
        self.assertEqual(q, [(0, 3), (12, -1), (24, 0)])

    def test_boundary_requires_observed_pre_open_item(self):
        news = Event(0, "A", -0.3, "pre_open")
        ds = [Day(date(2026, 1, i), (100,) * 13, events)
              for i, events in [(1, ()), (2, (replace(news, window="after_close"),)),
                                (5, (news,)), (6, (news,)), (26, (news,))]]
        f = build(ds, ["A"])
        self.assertEqual(f["boundary.neg.A"], [0, 0, 1, 0, 1])
        self.assertEqual(f["boundary.pos.A"], [0] * 5)

    def test_corr_flat_and_inverted(self):
        self.assertAlmostEqual(correlation([1, 0, -2], [-1, 0, 2]), -1)
        self.assertIsNone(correlation([0, 0], [0, 1]))
        with self.assertRaises(ValueError):
            correlation([0, 1], [0])

    def test_factor_can_override_higher_sharpe(self):
        def row(sr, n):
            return dict(sr=sr, orders=n * 2, points=[float(points(sr, n, -2, 3))])
        self.assertLess(summary_key([row(2.5, 5)]), summary_key([row(1, 8)]))
        self.assertEqual(str(points(1.35, 24, -2, 3)), "67.33")


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.data = fixture(size=140)
        self.timing = Timing((2,), (0, 0, 1))
        self.record = screen(self.data, self.timing, horizon=20, draws=3)

    def test_unseen_changes_cannot_change_selection(self):
        ds = self.data.days
        altered = replace(self.data, days=ds[:-20] + fixture(20, seed=1).days, digest="different")
        other = screen(altered, self.timing, horizon=20, draws=3)
        self.assertEqual({**other, "history": self.record["history"]}, self.record)
        self.assertNotIn(ds[-1].date.isoformat(), report(self.record))
        self.assertGreater(self.record["tested"], len(self.record["order"]))
        for item in self.record["shortlist"]:
            self.assertNotIn(Rule(**item).label, self.record["validation"]["same_plan"])

    def test_sizing_comparator_survives_weak_rank_or_equivalent_validation(self):
        single = Rule("agree.A.B")
        pm = replace(single, exit="afternoon")
        staged = replace(single, exit="staged")
        distinct = [pm, staged, Rule("sma20"), Rule("streak3")]
        self.assertEqual(finalists(distinct, distinct + [single]),
                         [pm, staged, single, Rule("streak3")])
        self.assertEqual(finalists([staged, single], [staged, single]), [staged, single])

    def test_pair_selected_by_discovery_alone(self):
        def with_pair(day, names):
            events = tuple(Event(0, x, .7, "pre_open") for x in names)
            return replace(day, events=events)
        # Only 3 training dates with A+B, versus 40 C+D in validation.
        days = tuple(with_pair(d, "AB" if i in (23,42,63) else "CD" if i>=80 else "")
                     for i,d in enumerate(self.data.days))
        x = screen(replace(self.data, days=days), self.timing, 20, 3)
        self.assertEqual(x["discovery"]["agreement_dates"], {"agree.A.B":3})
        self.assertEqual(x["discovery"]["agreement"], "agree.A.B")
        altered = days[:-20] + tuple(with_pair(d,"AB") for d in days[-20:])
        y = screen(replace(self.data,days=altered), self.timing, 20, 3)
        self.assertEqual(x,y)
        self.assertIn("Sharpe sensitivity", report(x))
        self.assertIn("Same signal, different hours and size", report(x))

    def test_boundary_category_and_orientation_use_discovery_alone(self):
        def events(i, cat):
            return (Event(0, cat, (-1)**i, "pre_open"),) + (
                Event(0, "B", .3, "pre_open"), Event(0, "C", .2, "after_close"),
                Event(0, "B", .1, "intraday"))
        def screen_with(later):
            ds = tuple(replace(d, events=events(i, "A" if i < 80 else later))
                       for i, d in enumerate(self.data.days))
            return screen(replace(self.data, days=ds), self.timing, 20, 3)
        record = screen_with("A")
        changed = screen_with("B")
        self.assertEqual(record["discovery"]["batch_category"], "A")
        self.assertEqual(record["discovery"], changed["discovery"])
        names = [k for k in record["validation"]["results"] if k[1:].startswith(("batch.", "explicit."))]
        self.assertEqual({k[1:] for k in names}, {"batch.A", "explicit.A"})
        self.assertEqual(len({k[0] for k in names}), 1)
        self.assertTrue(all(k in changed["validation"]["results"] for k in names))
        self.assertIn("Boundary comparison", report(record))

    def test_exclusive_reveal_validation_and_hashes(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "run"
            record_screen(folder, self.record)
            with self.assertRaises(FileExistsError):
                record_screen(folder, self.record)
            with self.assertRaisesRegex(ValueError, "changed"):
                record_final(folder, replace(self.data, digest="different"))
            _, result = record_final(folder, self.data)
            self.assertEqual(result["order"], [Rule(**r).label for r in self.record["shortlist"]])
            self.assertEqual(result, json.loads((folder / "final.json").read_text()))
            with self.assertRaises(FileExistsError):
                record_final(folder, self.data)

    def test_modified_shortlist_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "run"
            record_screen(folder, self.record)
            path = folder / "screen.json"
            path.chmod(0o600)
            path.write_text("{}")
            with self.assertRaisesRegex(ValueError, "changed"):
                record_final(folder, self.data)
            self.assertFalse((folder / "final.json").exists())

    def test_report_identical_after_sorted_json_round_trip(self):
        self.record["validation"]["same_plan"] = {"z": "alpha", "a": "beta"}
        self.record["validation"]["rejected"] = {"d": "limit", "c": "size"}
        stored = json.loads(json.dumps(self.record, sort_keys=True))
        self.assertEqual(report(self.record), report(stored))
