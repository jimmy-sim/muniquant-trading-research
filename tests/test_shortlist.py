import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from mq import explicit, fills, history, research, shortlist
from mq.backtest import Timing

FAST = fills.Fresh(((0, 300),), ((0, 300),))
SLOW = fills.Fresh(((1, 810),), ((1, 810),))
FIRST = dict(weekday=0, window="pre_open", category="A", sign=1, direction=-1)
SECOND = dict(FIRST, weekday=2, category="B", sign=-1, direction=1)


def contrast():
    return dict(selected=FIRST, eligible=100, rows=[
        dict(FIRST, score=7., stable=True),
        dict(FIRST, weekday=3, score=6., stable=True),
        dict(SECOND, category="C", score=5., stable=False),
        dict(SECOND, score=4.5, stable=True),
        dict(SECOND, category="D", score=4.4, stable=True)])


class OtherCategory(unittest.TestCase):
    def test_one_other_stable_category_with_full_search_penalty(self):
        info = contrast()
        choice = shortlist._alternate(info)
        self.assertEqual(choice["selected"], SECOND)
        self.assertAlmostEqual(choice["bound"], .00801306, places=7)
        for change in (dict(selected=None), dict(rows=info["rows"][:3]),
                       dict(eligible=1000), dict(rows=[dict(SECOND, stable=True, score=3.)])):
            with self.subTest(change=change):
                self.assertIsNone(shortlist._alternate(dict(info, **change)))

    def test_requires_both_legs_and_weekday_advantage_in_every_sample(self):
        rows = {"weekday/" + mode: dict(clear=True, cases={
            label: dict(sr=2. if mode == "both" else 1., net_pct=.2)
            for label in ("pool", "slow")}) for mode in ("both", "hit", "absent", "long", "short")}
        self.assertTrue(shortlist._weekday_checks(rows))
        for mode, field, bad in (("long", "sr", 2.), ("short", "sr", None),
                                 ("hit", "net_pct", 0.), ("absent", "net_pct", -.1)):
            with self.subTest(mode=mode):
                case = rows["weekday/" + mode]["cases"]["slow"]
                with patch.dict(case, {field: bad}):
                    self.assertFalse(shortlist._weekday_checks(rows))
        rows["weekday/both"]["clear"] = False
        self.assertFalse(shortlist._weekday_checks(rows))


class TimingSamples(unittest.TestCase):
    def test_opposite_trades_reverse_order_one_bar_late(self):
        prices = [1000.] * 121
        prices[2], prices[3] = 1010., 990.
        choices = {"lead": {1: 1, 2: 0}, "rival": {1: -1, 2: 0}, "flat": {}}
        result = shortlist.replay(prices, choices, {"pool": FAST, "late": SLOW},
                                  "lead", draws=3, seed=8)
        alt = result["rival"]
        self.assertTrue(alt["flip"])
        self.assertGreater(alt["cases"]["late"]["gap_low"], 0)
        self.assertLess(alt["cases"]["pool"]["gap_high"], 0)
        self.assertIn("under 8", alt["cases"]["late"]["flags"])
        self.assertFalse(alt["clear"])
        self.assertIsNone(result["flat"]["worst"])
        self.assertFalse(result["flat"]["flip"])

    def test_warm_and_idle_costs_are_separate_and_exits_required(self):
        prices = [1000.] * 121
        prices[2] = 1020.
        mixed = fills.Fresh(FAST.reusable, SLOW.long_idle)
        plans = {"a": {1: 1, 5: 0}, "b": {1: 1, 5: 0, 78: -1, 82: 0}}
        cases = shortlist.replay(prices, plans, {"pool": mixed}, "a", draws=3, seed=7)
        ref = fills.observed(prices, {2: 1, 5: 0, 79: -1, 82: 0})
        self.assertEqual(cases["b"]["cases"]["pool"]["costs"], ref.costs)
        self.assertEqual(cases["b"]["cases"]["pool"]["net_pct"], ref.net_pct)
        for q in [{1: 1}, {0: 1, 2: 0}, {1: 1, 110: 0}]:
            with self.assertRaises(ValueError):
                shortlist.replay(prices, {"a": q}, {"pool": FAST}, "a", draws=3, seed=7)

    def test_infeasible_session_is_reported(self):
        stalled = fills.Fresh(((0, 5000),), ((0, 5000),))
        choices = {"a": {1: 1, 2: -1, 7: 0}}
        result = shortlist.replay([1000.] * 121, choices, {"pool": FAST, "slow": stalled},
                                  "a", draws=3, seed=8)["a"]
        self.assertIsNone(result["worst"])
        self.assertIn("backlog", result["cases"]["slow"]["flags"][0])


class FrozenReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = history.response_fixture(350)
        cls.frozen = research.screen(cls.data, Timing((0,), (0,)), 50, 3, fresh=FAST)

    def test_cut_before_validation_and_unchanged_by_reserve(self):
        with patch.object(explicit, "discover", wraps=explicit.discover) as inspect:
            r = shortlist.screen(self.data, self.frozen, {"later": SLOW})
            inspect.assert_called_once_with(self.data.days[:-150])
        days = self.data.days[:-50] + tuple(replace(x, events=(), prices=(10.,) * 13)
                                             for x in self.data.days[-50:])
        changed = replace(self.data, days=days, digest="changed")
        second = shortlist.screen(changed, dict(self.frozen, history="changed"), {"later": SLOW})
        self.assertEqual(r, second)
        with self.assertRaises(ValueError):
            shortlist.screen(changed, self.frozen, {"later": SLOW})

    def test_alternate_keeps_original_candidates_and_uses_only_valid_batches(self):
        fresh = self.frozen["fresh"]
        discovery = dict(fresh["discovery"], opening=contrast())
        frozen = dict(self.frozen, fresh=dict(fresh, discovery=discovery))
        prior = shortlist.screen(self.data, self.frozen, {"later": SLOW})
        review = shortlist.screen(self.data, frozen, {"later": SLOW})
        self.assertEqual(prior["lead"], review["lead"])
        for old, new in zip(prior["validation"], review["validation"], strict=True):
            self.assertEqual(old, {k: v for k, v in new.items() if not k.startswith("weekday/")})
        # In the reserve, only two valid dates. A partial batch or duplicate hit must
        # leave every control flat, even the unconditional weekday positions.
        pre = history.Event(0, "B", -.5, "pre_open")
        post = history.Event(0, "C", .3, "after_close")
        batches = iter([(pre, post), (replace(pre, category="C"), post), (pre, pre, post)])
        days = tuple(replace(day, events=next(batches, (post,)) if day.date.weekday() == 2
                             and 0 < i < 49 else ()) for i, day in enumerate(self.data.days[-50:]))
        changed = replace(self.data, days=self.data.days[:-50] + days, digest="other")
        other = dict(frozen, history="other")
        self.assertEqual(shortlist.screen(changed, other, {"later": SLOW}), review)
        with patch.object(shortlist, "_alternate", side_effect=AssertionError):
            final = shortlist.reveal(changed, other, review)
        for mode, count in (("both", 2), ("hit", 1), ("absent", 1), ("long", 2), ("short", 2)):
            self.assertEqual(final["weekday/" + mode]["cases"]["pool"]["closes"], count)
        self.assertIn("Wed · long on negative pre_open B", shortlist.report(review, final))

    def test_comparison_keeps_both_frozen_event_exits(self):
        specs = [dict(label=f"event/OTHER/1/{h}h", kind="event", category="OTHER",
                      lo=11, hi=14, sign=1, side=1, hold=h) for h in (3, 2)]
        decision = dict(lead=specs[0]["label"], fallback=None, challenger=None, shortlist=specs)
        frozen = dict(self.frozen, fresh=dict(self.frozen["fresh"], decision=decision))
        out = shortlist.screen(self.data, frozen, {"later": SLOW})
        self.assertEqual(set(out["validation"][0]), {v["label"] for v in specs})
        self.assertIn("3h", shortlist.report(out))
        self.assertIn("2h", shortlist.report(out))

    def test_record_once_and_no_rediscovery_on_reserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/"study"
            research.record_screen(root, self.frozen)
            shortlist.record(root, self.data, {"later": SLOW})
            with self.assertRaises(FileExistsError):
                shortlist.record(root, self.data, {"later": FAST})
            with self.assertRaises(FileNotFoundError):
                shortlist.record(root, self.data)
            research.record_final(root, self.data)
            with patch.object(explicit, "discover", side_effect=AssertionError):
                self.assertIn("Reserve", shortlist.record(root, self.data))
            with self.assertRaises(FileExistsError):
                shortlist.record(root, self.data)
            locked = json.loads((root / "shortlist.json").read_text())
            self.assertEqual(locked["profiles"]["later"], json.loads(json.dumps(asdict(SLOW))))

    def test_changed_sources_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/"study"
            research.record_screen(root, self.frozen)
            with self.assertRaises(ValueError):
                shortlist.screen(self.data, self.frozen, {"pool": SLOW})
            shortlist.record(root, self.data, {"later": SLOW})
            path = root / "shortlist.sha256"
            path.chmod(0o600)
            path.write_text("changed")
            with self.assertRaises(ValueError):
                shortlist.record(root, self.data)
