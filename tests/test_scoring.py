import io
import math
import unittest
from contextlib import redirect_stdout
from decimal import Decimal as D
from fractions import Fraction
from unittest.mock import patch

from mq.scoring import (
    Result, Team, Unspecified, benchmarks, best_eleven, full_path_sharpe,
    hourly_returns, main, points, raw_points,
)


class ScoringTests(unittest.TestCase):
    def test_scenario_command_labels_and_reversal(self):
        out = io.StringIO()
        with patch("sys.argv", ["scoring", "2.5", "5", "--compare", "1", "8"]), redirect_stdout(out):
            main()
        self.assertIn("Illustrations only", out.getvalue())
        self.assertIn("A 56.31   B 60.40   higher B", out.getvalue())
        self.assertIn("A 54.77   B 50.50   higher A", out.getvalue())

    def test_page_3_team_a(self):
        self.assertEqual(raw_points(1.5, -2, 3), Fraction("70.30"))
        self.assertEqual(str(points(1.5, 12, -2, 3)), "70.30")

    def test_page_3_team_b(self):
        self.assertEqual(raw_points(2.5, -2, 3), Fraction("90.10"))
        self.assertEqual(str(points(2.5, 4, -2, 3)), "45.05")

    def test_all_hours_sample_sd_and_annualization(self):
        path = [100, 101, 99.99, 100.08999, 100.08999]
        self.assertEqual(hourly_returns(path), [D(".01"), D("-.01"), D(".001"), 0])
        average = .001 / 4
        sample_sd = math.sqrt((.01**2 + .01**2 + .001**2 - 4 * average**2) / 3)
        expected = average / sample_sd * math.sqrt(252 * 12)
        self.assertAlmostEqual(float(full_path_sharpe(path)), expected, places=12)

    def test_both_sharpe_caps(self):
        self.assertEqual(full_path_sharpe([100, 101, 101]), 10)
        self.assertEqual(full_path_sharpe([100, 99, 99]), -10)
        self.assertEqual(benchmarks([Team(-11, 8), Team(14, 9)]), (-10, 10))
        self.assertEqual(points(20, 8, 12, 13), 50)  # both capped to 10

    def test_undefined_sharpe_is_not_invented(self):
        for path in ([], [100], [100, 101], [1, 1, 1], [100, 110, 121], [1, 0, 2]):
            with self.subTest(path=path), self.assertRaises(Unspecified):
                full_path_sharpe(path)
        with self.assertRaises(Unspecified):
            points(None, 1, -2, 3)
        self.assertEqual(points(None, 0, -2, 3), 0)

    def test_raw_clipped_before_multiplier(self):
        self.assertEqual(points(-8, 4, -2, 3), D("0.50"))
        self.assertEqual(points(8, 4, -2, 3), 50)

    def test_equal_benchmarks(self):
        self.assertEqual(points(-1, 8, 3, 3), 50)
        self.assertEqual(points(4, 2, 3, 3), D("12.50"))

    def test_trade_factor_saturates(self):
        for trades, score in [(0, 0), (5, 62.5), (7, 87.5), (8, 100), (15, 100)]:
            self.assertEqual(points(3, trades, -2, 3), score)

    def test_round_once_and_local_half_up(self):
        self.assertEqual(points(1, 7, 0, 8), D("11.70"))  # 13.375 * 7/8
        self.assertEqual(points(0, 1, 0, 8), D("0.13"))  # midpoint assumption

    def test_benchmark_eligibility(self):
        excluded = [Team(9, 10, member=True), Team(-8, 9, insider=True),
                    Team(10, 8, ranked=False), Team(-9, 8, active=False)]
        field = excluded + [Team(-2, 8), Team(3, 10), Team(9, 7)]
        self.assertEqual(benchmarks(field), (-2, 3))
        self.assertEqual(benchmarks(excluded + [Team(4, 7), Team(-1, 2)]), (-1, 4))
        self.assertEqual(benchmarks([Team(3, 8), Team(-9, 7)]), (3, 3))

    def test_missing_field(self):
        for field in ([], [Team(1, 10, insider=True)], [Team(None, 0)]):
            with self.assertRaises(Unspecified):
                benchmarks(field)

    def test_invalid_inputs(self):
        for args in [(1, -1, 0, 1), (1, 1.5, 0, 1), (1, 3, 2, 1), (math.nan, 8, 0, 1)]:
            with self.assertRaises(ValueError):
                points(*args)

    def test_sensitivity_reverses(self):
        self.assertLess(points(2.5, 5, -2, 3), points(1, 8, -2, 3))
        self.assertGreater(points(2.5, 5, 0, 3), points(1, 8, 0, 3))

    def test_counted_returns_only_and_misses(self):
        played = [Result(i, i / 100) for i in range(1, 14)]
        result = best_eleven([None, *played])
        self.assertEqual(result.points, sum(range(3, 14)))
        self.assertEqual(result.summed_return, D(".88"))
        self.assertEqual(best_eleven([Result(100, 0)] * 14).points, 1100)
        self.assertEqual(best_eleven([None] * 3 + [Result(97.13, .01)] * 11).points,
                         D("1068.43"))

    def test_cutoff_tie_and_unknown_returns(self):
        rows = [Result(100, 0)] * 10 + [Result(80, .1), Result(80, .2), None, None]
        self.assertEqual(best_eleven(rows).points, 1080)
        self.assertIsNone(best_eleven(rows).summed_return)
        self.assertIsNone(best_eleven([None] * 4 + rows[:10]).summed_return)
        with self.assertRaises(ValueError):
            best_eleven(rows[:13])
        with self.assertRaises(ValueError):
            best_eleven([Result(10.123, 0)] * 14)
