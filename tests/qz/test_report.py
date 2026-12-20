"""Check selection and incomplete evidence handling independently of a game installation."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qz_report", ROOT / "scenarios/qz/report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


class ReportTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.temp = Path(work.name)
        self.roots = [self.temp / "first", self.temp / "second"]
        for root in self.roots:
            (root / "runs").mkdir(parents=True)
        (self.temp / "index.json").write_text('[{"id":"demo"}]', encoding="utf-8")
        mocked = patch.object(report, "fixture", return_value={})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_incomplete(self):
        data = report.matrix(self.roots[0], self.temp, ["attempt"])
        self.assertEqual(data["cards"][0]["verdict"], "NOT_RUN")
        (self.roots[1] / "runs/attempt.demo-build").mkdir()
        data = report.matrix(self.roots[0], self.temp, ["attempt"], additional_roots=self.roots[1:])
        self.assertEqual(data["cards"][0]["verdict"], "BLOCKED")
        self.assertEqual(data["passed"], 0)

    def test_uncorroborated_pass(self):
        folder = self.roots[0] / "runs/attempt.demo-build"
        folder.mkdir()
        (folder / "summary.json").write_text(json.dumps({"verdict": "PASS"}), encoding="utf-8")
        data = report.matrix(self.roots[0], self.temp, ["attempt"])
        self.assertEqual(data["cards"][0]["reason"], "AUDIT_FAILED")
        self.assertEqual(data["totalsFromVerifiedRuns"]["matched"], 0)

    def test_duplicate_trials(self):
        for root in self.roots:
            (root / "runs/attempt.demo-build").mkdir()
        with self.assertRaisesRegex(ValueError, "multiple builds"):
            report.matrix(self.roots[0], self.temp, ["attempt"], additional_roots=self.roots[1:])


if __name__ == "__main__":
    unittest.main()
