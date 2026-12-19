import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import report_paths


class ReportPathTests(unittest.TestCase):
    def test_default_unique_path(self):
        path = report_paths.new_report_path("audit", ".json")
        self.assertEqual(path.parent, report_paths.REPORTS)
        self.assertTrue(path.name.startswith("audit-"))
        self.assertEqual(path.suffix, ".json")
        self.assertEqual(report_paths.resolve_report_path(path), path)

    def test_source_path_rejected_and_external_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            with patch.object(report_paths, "ROOT", root), patch.object(report_paths, "REPORTS", root / "reports"):
                report = root / "reports" / "result.json"
                self.assertEqual(report_paths.resolve_report_path(report), report)
                external = Path(tmp).resolve() / "external.json"
                self.assertEqual(report_paths.resolve_report_path(external), external)
                for bad in (root, root / "course" / "audit.json", root / "reports" / ".." / "README.md"):
                    with self.assertRaises(ValueError):
                        report_paths.resolve_report_path(bad)
                (root / "reports").mkdir(parents=True)
                (root / "reports" / "redirect").symlink_to(root)
                with self.assertRaises(ValueError):
                    report_paths.resolve_report_path(root / "reports" / "redirect" / "README.md")


if __name__ == "__main__":
    unittest.main()
