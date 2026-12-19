import tempfile
import unittest
from pathlib import Path

from mq.journal import AFTER, BEFORE, journal


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.draft = journal("new", "practice", self.root)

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
