import json
import tempfile
import unittest
from pathlib import Path

from cd_drill import execute
from cd_lab.fixtures import Lab
from cd.records import record, validate, KINDS
from cd.redaction import summary


class FoundationTest(unittest.TestCase):
    def test_records(self):
        for kind in KINDS:
            row = record(kind, "test", {"state": "UNKNOWN"})
            validate(row, kind)
            for key in row:
                with self.assertRaises(ValueError):
                    validate({k: v for k, v in row.items() if k != key}, kind)
            for changes in [dict(schemaVersion=2), dict(schemaVersion=True), dict(createdAt="now"),
                            dict(source=""), dict(extra=1), dict(data={"state": "UNKNOWN", "success": True})]:
                with self.assertRaises(ValueError):
                    validate(row | changes, kind)

    def test_output(self):
        with self.assertRaises(ValueError):
            summary("a" * 32, "P0_SYNTHETIC_PRIVATE", "OK")
        with self.assertRaises(ValueError):
            summary("a" * 32, "T01", "PASS", {"error": "secret"})
        self.assertNotIn("secret", json.dumps(summary("a" * 32, "T01", "PASS", {"count": 3})))

    def test_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bad in [dict(host="example.org"), dict(profile="production"), dict(envFile=".env")]:
                with self.assertRaises(ValueError):
                    Lab(root, **bad)
            lab = Lab(root)
            self.assertEqual(len(lab.volumes), 4)
            foreign = root / "other"
            foreign.mkdir()
            (foreign / "sample").write_text("saved")
            with self.assertRaises(ValueError):
                lab.clean([foreign])
            lab.clean(lab.volumes)
            self.assertEqual((foreign / "sample").read_text(), "saved")

    def test_missing_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(execute(root, "prepare", "all"), 0)
            self.assertEqual(execute(root, "report", "all"), 2)
            self.assertEqual(execute(root, "run", "T08"), 2)
            self.assertEqual(execute(root, "run", "T08"), 2)
            self.assertEqual(execute(root, "report", "all"), 2)


if __name__ == "__main__":
    unittest.main()
