import unittest
from dataclasses import replace

from mq import cutoff, fills, scoring
from mq.backtest import FIELDS

FLAT = fills.observed([1000.]*121, {})


def result(sr, closes=8):
    return replace(FLAT, sr=sr, closes=closes)


def block(*runs):
    return {"a": {"cases": {"pool": {"gains": cutoff.gains(runs)}}}}


class CutoffSensitivity(unittest.TestCase):
    def test_score_before_subtracting_cutoff(self):
        self.assertEqual(cutoff.gains([result(1.5, 12)])[0], [70.3, 30.3, 10.3, 0])
        self.assertEqual(cutoff.gains([result(2.5, 4)])[0], [45.05, 5.05, 0, 0])
        self.assertEqual(cutoff.gains([result(10, 8)])[0], [100, 60, 40, 20])
        self.assertEqual(cutoff.gains([FLAT]), [[0]*4 for _ in FIELDS])
        with self.assertRaises(ValueError):
            cutoff.gains([])

    def test_matches_settled_best_eleven(self):
        for run in (FLAT, result(1.55, 5), result(-.45), result(3.17, 19)):
            for scores, pts in zip(cutoff.gains([run]), run.scenarios(), strict=True):
                for gain, floor in zip(scores, cutoff.CUTOFFS, strict=True):
                    known = [scoring.Result(85, 0)]*10 + [scoring.Result(floor, 0), None, None]
                    pre = scoring.best_eleven([*known, None])
                    post = scoring.best_eleven([*known, scoring.Result(pts, 0)])
                    self.assertAlmostEqual(gain, float(post.points - pre.points))

    def test_better_mean_can_add_less_above_the_cutoff(self):
        steady = cutoff.gains([result(1), result(1)])[0]
        mixed = cutoff.gains([result(-2), result(3)])[0]
        self.assertGreater(steady[0], mixed[0])
        self.assertEqual(mixed[2], 20.)
        self.assertEqual(steady[2], .40)  # 60.40 points displace a score of 60
        self.assertEqual(mixed, cutoff.comparison([block(result(-2)), block(result(3))])["a"][0])

    def test_missing_case_invalidates_comparison(self):
        a, b = block(result(3)), block(FLAT)
        self.assertEqual(cutoff.comparison([a, b])["a"][0][0], 50.)
        del b["a"]["cases"]["pool"]["gains"]
        self.assertIsNone(cutoff.comparison([a, b])["a"])
        self.assertIn("unavailable", cutoff.table([a, b])[-1])
        for invalid in ([a], [a, {}], [a, b, a]):
            with self.assertRaises(ValueError):
                cutoff.comparison(invalid)
        self.assertEqual(cutoff.table([{}, {}]), [])

    def test_keep_timing_profiles_separate(self):
        a = block(result(3))
        a["a"]["cases"]["slow"] = {"gains": cutoff.gains([result(-2)])}
        self.assertEqual(cutoff.comparison([a, a], "slow")["a"][0], [1, 0, 0, 0])
        self.assertIn("100.00 / 60.00 / 40.00 / 20.00", cutoff.table([a, a])[-1])
