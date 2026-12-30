import unittest

from mq.results import read_log, report


def entry(n, ret="+0.01", sr="0.60", trades=8):
    return f"\n## Challenge {n} · Trial\n\n**Return {ret}% · Sharpe {sr} · {trades} trades**\n"


class ResultsTests(unittest.TestCase):
    def test_full_record_keeps_losses_and_excludes_practice(self):
        text = "# My trials\n## Practice\n**Return +1.00% · Sharpe 2.00 · 31 trades**\n"
        rows = read_log(text + entry(1) + entry(2, "-0.10", "-1.20", 7))
        self.assertEqual(len(rows), 2)
        summary = report(rows)
        self.assertIn("display precision 1/2", summary)
        self.assertIn("Completed trades 15", summary)
        self.assertIn("eight trades 1/2", summary)
        self.assertIn("Median round Sharpe -0.300", summary)

    def test_rounded_zero_is_not_a_win(self):
        self.assertIn("precision 0/1", report(read_log(entry(1, "-0.00", "0.00"))))

    def test_reject_duplicate_missing_unreported_and_invalid(self):
        for text in ("", entry(2), entry(1)*2, entry(1)+entry(3), entry(1, sr="11.00"),
                     "\n## Challenge 1 · Pending\n", entry(1)+entry(1).split("\n\n")[1],
                     "".join(entry(i) for i in range(1,16))):
            with self.subTest(text=text[:40]), self.assertRaises(ValueError):
                read_log(text)
