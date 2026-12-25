import tempfile
import unittest
from pathlib import Path

from mq.journal import AFTER, BEFORE, IMPROVEMENTS, REVIEW, journal, review_queue


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.draft = journal("new", "practice", self.root)

    def test_review_preserves_a_separate_record_and_leaves_trading_draft_alone(self):
        draft = self.draft.parent / "review.md"
        self.assertEqual(draft.read_text(), REVIEW)
        with self.assertRaises(ValueError):
            journal("review", "practice", self.root)
        draft.write_text(REVIEW.replace("___", "checked offline"))
        review = journal("review", "practice", self.root)
        self.assertEqual(review.name, "reviewed.md")
        self.assertIn("+00:00", review.read_text())
        self.assertFalse(review.stat().st_mode & 0o222)
        self.assertEqual(self.draft.read_text(), BEFORE)
        self.assertFalse((self.draft.parent / "frozen.md").exists())
        with self.assertRaises(FileExistsError):
            journal("review", "practice", self.root)

    def test_separate_timestamped_snapshots_and_no_overwrite(self):
        self.draft.write_text(BEFORE.replace("___", "example value"))
        frozen = journal("freeze", "practice", self.root)
        original = frozen.read_text()
        self.assertIn("+00:00", original)
        self.assertFalse(frozen.stat().st_mode & 0o222)
        self.draft.write_text(BEFORE.replace("___", "later opinion"))
        with self.assertRaises(FileExistsError):
            journal("freeze", "practice", self.root)
        self.assertEqual(frozen.read_text(), original)
        (self.draft.parent / "after.md").write_text(AFTER.replace("___", "example result"))
        result = journal("finish", "practice", self.root)
        self.assertIn("example result", result.read_text())
        self.assertNotIn("example result", frozen.read_text())
        with self.assertRaises(FileExistsError):
            journal("finish", "practice", self.root)

    def test_missing_fields_or_links_and_out_of_order(self):
        for content in [BEFORE, "", BEFORE.replace("___", "https://invalid.example")]:
            self.draft.write_text(content)
            with self.assertRaises(ValueError):
                journal("freeze", "practice", self.root)
        with self.assertRaises(ValueError):
            journal("finish", "practice", self.root)

    def test_no_accidental_reuse_or_other_paths(self):
        with self.assertRaises(FileExistsError):
            journal("new", "practice", self.root)
        for attempt in ("../outside", "c00", "c15"):
            with self.assertRaises(ValueError):
                journal("new", attempt, self.root)
        self.assertTrue(journal("new", "c14", self.root).exists())

    def test_existing_and_next_slot_reviews_are_distinct(self):
        previous = journal("new", "c08", self.root).parent
        (previous / "result.md").write_text("old round")
        current = journal("new", "c09", self.root).parent
        (current / "reviewed.md").write_text("review of c08")
        self.assertEqual(review_queue(self.root), ("IDLE", []))
        self.assertEqual((current / "improvements.md").read_text(), IMPROVEMENTS)
        with self.assertRaises(ValueError):
            journal("improve", "c09", self.root)
        (current / "muniquant_qualifier_history").mkdir()
        self.assertEqual(review_queue(self.root), ("DEFER", []))
        log = current / "live-001.jsonl"
        log.write_text('{"kind":"tick"}\n' * 300 + '{"kind":"finished","last_verified_lots":1}\n')
        self.assertEqual(review_queue(self.root), ("PENDING", ["c09"]))
        self.assertFalse((current / "result.md").exists())
        with self.assertRaises(ValueError):
            journal("improve", "c09", self.root)
        (current / "improvements.md").write_text(IMPROVEMENTS.replace("___", "measured"))
        saved = journal("improve", "c09", self.root)
        self.assertFalse(saved.stat().st_mode & 0o222)
        self.assertEqual(review_queue(self.root), ("SYNC", ["c09"]))
        (current / "pushed.sha").write_text("a" * 40 + "\n")
        self.assertEqual(review_queue(self.root), ("IDLE", []))
        with self.assertRaises(FileExistsError):
            journal("improve", "c09", self.root)
        self.assertEqual((current / "reviewed.md").read_text(), "review of c08")

    def test_active_partial_or_newer_log_defers_the_queue(self):
        one = journal("new", "c10", self.root).parent
        (one / "result.md").write_text("earlier completion")
        two = journal("new", "c09", self.root).parent
        (two / "frozen.md").write_text("frozen")
        self.assertEqual(review_queue(self.root), ("DEFER", []))
        (two / "live-001.jsonl").write_text('{"kind":"finished"}\n')
        self.assertEqual(review_queue(self.root), ("PENDING", ["c09", "c10"]))
        for row in ("", "partial\n", "[]\n", '{"kind":"finished"}', '{"kind":"tick"}\n'):
            with self.subTest(row=row):
                (two / "live-002.jsonl").write_text(row)
                self.assertEqual(review_queue(self.root), ("DEFER", []))
                with self.assertRaises(ValueError):
                    journal("improve", "c10", self.root)

    def test_out_of_order_and_last_round_need_no_successor(self):
        for i in (14, 11, 9, 10, 12, 13):
            slot = f"c{i:02}"
            path = journal("new", slot, self.root).parent
            (path / "result.md").write_text("recorded debrief")
            self.assertEqual(review_queue(self.root), ("PENDING", [slot]))
            (path / "improvements.md").write_text(IMPROVEMENTS.replace("___", "tested"))
            journal("improve", slot, self.root)
            self.assertEqual(review_queue(self.root), ("SYNC", [slot]))
            (path / "pushed.sha").write_text("b" * 40)
        self.assertEqual(review_queue(self.root), ("DONE", []))
        self.assertFalse((self.root / "c15").exists())

    def test_unverified_push_remains_due_without_repeating_the_review(self):
        slot = journal("new", "c12", self.root).parent
        (slot / "improved.md").write_text("review completed")
        for invalid in (b"", b"not pushed", b"ab12345", b"z" * 40, b"\xff"):
            (slot / "pushed.sha").write_bytes(invalid)
            self.assertEqual(review_queue(self.root), ("SYNC", ["c12"]))
        other = journal("new", "c11", self.root).parent
        (other / "live-001.jsonl").write_text('{"kind":"tick"}\n')
        self.assertEqual(review_queue(self.root), ("DEFER", []))
        (other / "result.md").write_text("round ended")
        self.assertEqual(review_queue(self.root), ("PENDING", ["c11"]))
        (other / "improved.md").write_text("review completed")
        self.assertEqual(review_queue(self.root), ("SYNC", ["c11", "c12"]))

    def test_missing_assessment_stays_on_the_review_queue(self):
        slot = journal("new", "c10", self.root).parent
        (slot / "result.md").write_text("complete")
        for prefix in ("- Search risk", "- Other findings"):
            lines = [line for line in IMPROVEMENTS.splitlines() if not line.startswith(prefix)]
            (slot / "improvements.md").write_text("\n".join(lines).replace("___", "checked"))
            with self.assertRaises(ValueError):
                journal("improve", "c10", self.root)
            self.assertEqual(review_queue(self.root), ("PENDING", ["c10"]))
