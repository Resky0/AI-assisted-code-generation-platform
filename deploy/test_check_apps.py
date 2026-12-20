import shutil
import tempfile
import unittest
from pathlib import Path

from check_apps import audit


class MigrationAuditTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.public = self.root / "public"
        self.source.mkdir()
        self.public.mkdir()

    def test_mount_building_and_missing_are_distinct(self):
        rows = ["1\tvue_project\t\tBUILDING", "2\thtml\tmissing\tREADY"]
        with self.assertRaisesRegex(ValueError, "MOUNT_ERROR"):
            list(audit(rows, self.source, self.public))
        pending, lost = audit(rows, self.source, self.public, offline=True)
        self.assertEqual(pending["state"], "BUILDING")
        self.assertEqual(lost["state"], "CHECK_FILES")
        self.assertEqual(lost["published"], "MISSING")
        self.assertFalse(lost["source"])

    def test_before_restore_and_tampered_copy(self):
        rows = ["3\thtml\tkey\tREADY"]
        for folder in (self.source / "html_3", self.public / "key"):
            folder.mkdir()
            (folder / "index.html").write_text("<html><body>fixture</body></html>")
        before = list(audit(rows, self.source, self.public, offline=True))
        copy = self.root / "restored"
        shutil.copytree(self.public, copy)
        self.assertEqual(before, list(audit(rows, self.source, copy, offline=True)))
        (copy / "key" / "index.html").write_text("404 Not Found")
        after = list(audit(rows, self.source, copy, offline=True))
        self.assertNotEqual(before, after)
        self.assertEqual(after[0]["published"], "INVALID_HTML")

    def test_reject_untrusted_path(self):
        with self.assertRaises(ValueError):
            list(audit(["3\thtml\t../other\tREADY"], self.source, self.public, offline=True))


if __name__ == "__main__":
    unittest.main()
