import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mq import boundaries, cutoff, fills, history, research, shortlist
from mq.backtest import Infeasible, marks


H = 12
WARMUP = 4
PROFILE = fills.Fresh(((0, 250), (1, 400)), ((2, 900),))


def fixture():
    days = []
    d = date(2020, 1, 6)
    for i in range(WARMUP + 3 * H):
        prices = tuple(1000 + (12 * i + j) * .5 for j in range(13))
        days.append(history.Day(d, prices))
        d = history.next_day(d)
    data = history.History(tuple(days), "fixture")
    screen = dict(history=data.digest, code=research.code_id(), horizon=H,
                  days=len(days), fresh=dict(horizon=H, profile=asdict(PROFILE)))
    return data, screen


def pulses(indices):
    return {12 * j + t: target for j in indices for t, target in [(0, 1), (4, 0)]}


def clustered(days, start):
    return pulses(j for j in range(1, H - 1)
                  if 1 <= start - WARMUP + j <= 8 or 15 <= start - WARMUP + j <= 22)


def steady(days, start):
    return pulses(range(1, 7))


PLANS = dict(a=clustered, b=steady)


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.data, self.screen = fixture()

    def run_plans(self, plans=PLANS, **kwargs):
        return boundaries.sweep(self.data, self.screen, plans, "a", draws=3, **kwargs)

    def test_activity_reverses_preference_between_two_good_blocks(self):
        result = self.run_plans(profile=fills.Fresh(((0, 300),), ((0, 300),)))
        a, b = result["activity"].values()
        self.assertEqual((a["first"], a["low"], a["last"]), (8, 4, 8))
        self.assertTrue(a["missed_shortfall"])
        self.assertEqual(b["under_eight"], H + 1)
        self.assertFalse(b["missed_shortfall"])
        # All Sharpes hit the upper bound. With a cutoff of 60, eight
        # closes add 40, six add 15 and four add zero.
        row = result["versus"]["b"][2]
        self.assertEqual((row["field"], row["cutoff"]), ((-2, 3), 60))
        self.assertEqual((row["first"], row["low"], row["last"]), (25, -15, 25))
        self.assertTrue(row["flip"])
        self.assertEqual(row["ahead"] + row["tied"] + row["behind"], H + 1)
        self.assertFalse(result["versus"]["b"][3]["flip"])  # Tied at zero.

    def test_rebuilds_on_prefixes_with_warmup_and_no_reserve(self):
        seen = []

        def check(days, start):
            self.assertEqual(days, self.data.days[:start + H])
            seen.append(start)
            return {}

        r = self.run_plans(dict(a=check, b=steady))
        self.assertEqual(seen, list(range(WARMUP, WARMUP + H + 1)))
        self.assertEqual(seen[-1] + H, len(self.data.days) - H)
        self.assertEqual(r["activity"]["a"]["nonpositive"], H + 1)
        self.assertEqual(r["windows"]["a"][0]["gains"][0], [0] * 4)

    def test_delay_draws_match_by_calendar_tick_and_candidate(self):
        with patch.object(fills, "schedule", wraps=fills.schedule) as schedule:
            result = self.run_plans(seed=41)
        calendar = fills.draws(2 * H, 3, 41)
        self.assertEqual(schedule.call_count, (H + 1) * 2 * 3)
        for index, call in enumerate(schedule.call_args_list):
            start = index // 6 * 12
            self.assertEqual(call.args[2], calendar[index % 3][start:start + 12 * H + 1])
        block = self.data.days[WARMUP:WARMUP + H]
        runs = [fills.observed(marks(block), fills.schedule(steady(block, 0), PROFILE,
                               u[:12 * H + 1])[0]) for u in calendar]
        self.assertEqual(result["windows"]["b"][0]["gains"], cutoff.gains(runs))
        self.assertEqual(result, self.run_plans(seed=41, profile=PROFILE))

    def test_ties_and_symmetry(self):
        result = self.run_plans(dict(a=steady, b=steady))
        for row in result["versus"]["b"]:
            self.assertEqual((row["tied"], row["flip"]), (H + 1, False))
        a = self.run_plans()["versus"]["b"]
        b = self.run_plans(dict(a=steady, b=clustered))["versus"]["b"]
        for x, y in zip(a, b, strict=True):
            self.assertEqual((x["low"], x["ahead"], x["flip"]),
                             (-y["high"], y["behind"], y["flip"]))

    def test_rejects_wrong_history_and_bad_inputs(self):
        with self.assertRaises(ValueError):
            boundaries.sweep(replace(self.data, digest="other"), self.screen, PLANS, "a")
        with self.assertRaises(ValueError):
            self.run_plans(dict(a=steady))
        with self.assertRaises(ValueError):
            self.run_plans(dict(a=steady, b=lambda d, s: {1: 1, 3: 1, 4: 0}))
        with self.assertRaises(ValueError):
            self.run_plans(dict(a=steady, b=lambda d, s: {1: 1}))
        self.screen["horizon"] += 1
        with self.assertRaises(ValueError):
            self.run_plans()

    def test_infeasible_window_cannot_be_silently_omitted(self):
        def oversized(days, start):
            return {12: 6, 24: 0} if start == WARMUP + 2 else {}

        with self.assertRaisesRegex(Infeasible, "b at offset 2"):
            self.run_plans(dict(a=steady, b=oversized))

    def test_record_preserves_source_and_protects_the_reserve(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "screen.json"
            source.write_text(research.encode(self.screen))
            digest = shortlist._hash(source)
            (folder / "screen.sha256").write_text(digest)
            with tempfile.TemporaryDirectory() as opened:
                late = Path(opened)
                (late / "final.json").touch()
                with self.assertRaisesRegex(FileExistsError, "before the final"):
                    boundaries.record(late, self.data, PLANS, "a")
            message = boundaries.record(folder, self.data, PLANS, "a")
            self.assertIn("endpoints missed a shortfall", message)
            self.assertIn("at offset", message)
            saved, _ = shortlist._read(folder, "boundaries")
            self.assertEqual((saved["source"], saved["lead"]), (digest, "a"))
            self.assertEqual(boundaries.report(saved), message)
            with self.assertRaises(FileExistsError):
                boundaries.record(folder, self.data, PLANS, "b")
