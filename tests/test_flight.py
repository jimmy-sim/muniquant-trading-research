import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from mq.flight import Event, events, freeze, main, prepare, review, simulate


class FlightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "flight"

    def test_published_exercise_means(self):
        sample = events()
        self.assertEqual(len(sample), 120)
        totals = [sum(row.moves[j] for row in sample) for j in range(4)]
        self.assertEqual(totals, [120 * x for x in (120, 35, 10, -8)])
        self.assertEqual(events(77), events(77))
        self.assertNotEqual(events(77), events(78))

    def test_entry_compounding_exit_and_quiet_hours(self):
        row = Event(True, (950, 100, -100, 500, 0))
        result = simulate([row], "B")
        self.assertEqual(result.trade_bp, [-21])
        self.assertEqual(result.marks[:3], [1, 1, Decimal("1.01")])
        self.assertEqual(result.marks[3:], [Decimal("0.9979")] * 10)
        self.assertEqual(simulate([row], "A", delay=1).trade_bp, [-120])
        self.assertEqual(simulate([row], "A", cost_bp=30).trade_bp, [70])

    def test_count_and_skip(self):
        data = events(12345)
        for pick, count in zip("ABCDF", [10, 10, 10, 5, 0]):
            run = simulate(data, pick)
            self.assertEqual(len(run.marks), 121)
            self.assertEqual(len(run.trade_bp), count)
        self.assertIsNone(simulate(data, "F").sr)
        self.assertEqual(simulate(data, "F").net, 0)

    def test_exercise_is_preserved_and_no_early_reveal(self):
        prepare(self.folder)
        path = self.folder / "my_trade.py"
        path.write_text("# student's code")
        prepare(self.folder)
        self.assertEqual(path.read_text(), "# student's code")
        self.assertIn("No decision", review(self.folder))
        self.assertFalse((self.folder / "ten_days.csv").exists())
        self.assertFalse((self.folder / "decision.json").exists())

    def test_freeze_then_reveal_and_resume(self):
        inputs = ["1", "2", "3", "D", "hypothesis", "positive, 5 trades", "B because...",
                  "fails if...", "FREEZE", "4", "5", "size", "fee", "small sample", "q"]
        with patch("builtins.input", side_effect=inputs), redirect_stdout(io.StringIO()):
            main(self.folder)
        record = json.loads((self.folder / "decision.json").read_text())
        self.assertEqual(record["pick"], "D")
        self.assertEqual(record["exit"], 3)
        self.assertEqual(review(self.folder), (self.folder / "review.txt").read_text().strip())
        with self.assertRaises(FileExistsError):
            freeze(self.folder, {"pick": "B"}, 123)
        with (self.folder / "ten_days.csv").open() as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 10)
        self.assertIn("small sample", (self.folder / "lesson.txt").read_text())
        self.assertEqual(list(self.folder.parent.iterdir()), [self.folder])

    def test_flat_review_and_cancellation(self):
        with patch("builtins.input", side_effect=["3", "b", "/back", "q"]), \
                redirect_stdout(io.StringIO()):
            main(self.folder)
        self.assertFalse((self.folder / "decision.json").exists())
        freeze(self.folder, {"pick": "F", "forecast": "flat", "hypothesis": "H",
                             "rejected": "B", "falsifier": "X"}, 42)
        self.assertIn("*F", review(self.folder))
        self.assertIn("n/a", review(self.folder))
