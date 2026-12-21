"""Read-only timing views. Fixtures do not claim a game or client was launched."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import lab
import timings
from mtb import canonical
from mtb.protocol import digest


class TimingTests(unittest.TestCase):
    def test_accumulated_phase_boundaries(self):
        record = {}
        marks = [10, 3_900_010, 10_400_010, 10_900_010, 18_000_010, 21_900_010]
        with patch.object(lab.time, "monotonic_ns", side_effect=marks):
            clock = lab.PhaseClock(record)
            for phase in ("startup", "cases", "cases", "cleanup", None):
                clock.switch(phase)
        self.assertEqual(record["phaseMs"], {"preflight": 3, "startup": 7, "cases": 8, "cleanup": 3})
        row, = timings.durations([dict(record, runId="sample")])
        self.assertEqual(row["trackedMs"], 21)
        with self.assertRaises(ValueError):
            timings.durations([dict(record, runId="sample", phaseMs={"preflight": 1, "cleanup": False})])

    def test_two_attempts_same_id_and_redaction(self):
        row = dict(taskId="trial.negative", state="FINISHED", verdict="FAIL", elapsedMs=50)
        rows = [dict(row, archive=instance + "/mtb/runs/trial.negative", extra="do not include")
                for instance in ("personal-path", "other")]
        report = timings.index_report({"tasks": rows, "counts": {"FAIL": 2}})
        self.assertEqual((report["attempts"], report["distinctTaskIds"], report["sumTaskMs"]), (2, 1, 100))
        self.assertEqual(report["byRequestMs"], {"negative": 100})
        self.assertEqual([r["occurrence"] for r in report["tasks"]], [1, 2])
        for private in ("personal-path", "do not include"):
            self.assertNotIn(private, timings.markdown(report) + str(report))
        for bad in ({"tasks": [rows[0], rows[0]]}, {"tasks": rows, "counts": {"FAIL": 1}},
                    {"tasks": [dict(row, elapsedMs=-1)]}, {"tasks": [dict(row, elapsedMs=True)]}):
            with self.assertRaises(ValueError):
                timings.index_report(bad)

    def test_nested_and_missing_durations_are_not_counted_as_success(self):
        labrow = {"runId": "trial", "tasks": [
            {"taskId": "trial.a", "state": "INDETERMINATE", "verdict": "BLOCKED", "elapsedMs": 37},
            {"taskId": "trial.b", "state": "UNVERIFIED", "verdict": None}]}
        report = timings.index_report({"labs": [labrow, {"runId": "later", "state": "NOT_RUN"}]})
        self.assertEqual(report["withoutElapsed"], 1)
        self.assertEqual(report["counts"], {"BLOCKED": 1, "UNVERIFIED": 1})
        self.assertEqual(report["sumTaskMs"], 37)
        self.assertNotIn("wallMs", report["labs"][0])

    def test_legacy_batch_intervals_and_cli_exclusive_output(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve() / "gt/supervisor/lab-example"
            folder.mkdir(parents=True)
            data = dict(runId="example", startedMs=500, endedMs=1100, serverReadyMs=700, loginMs=900, clean=True)
            (folder / "lab.json").write_bytes(canonical(data))
            out = Path(work) / "new"
            cmd = [sys.executable, "-B", timings.__file__, "--work", work, "--out", str(out)]
            subprocess.run(cmd, check=True, capture_output=True)
            row, = json.loads((out / "timings.json").read_bytes())["labs"]
            self.assertEqual((row["wallMs"], row["startToReadyMs"], row["startToLoginMs"]), (600, 200, 400))
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            for k, v in (("loginMs", 200), ("endedMs", 499), ("serverReadyMs", True)):
                with self.assertRaises(ValueError):
                    timings.durations([{**data, k: v}])

    def setUp(self):
        self.scene = {"steps": [{"id": "p", "op": "qz.prepare"}, {"id": "job", "op": "qz.construct"}]}
        self.task = "grid.build"
        self.summary = {"state": "INDETERMINATE", "verdict": "BLOCKED", "startedMs": 1, "elapsedMs": 200,
                        "sha256": digest(canonical(self.scene)), "results": {"p": {"amount": 5}}}
        self.events = []
        for kind, ms, data, step in (("RECEIVED", 2, {"sha256": self.summary["sha256"]}, None),
                                     ("INTENT", 5, {}, 0), ("CONFIRMED", 105, {"amount": 5}, 0),
                                     ("INTENT", 125, {}, 1), ("PROGRESS", 150, {}, 1),
                                     ("INDETERMINATE", 200, {"verdict": "BLOCKED"}, None)):
            row = dict(seq=len(self.events) + 1, type=kind, timeMs=ms, data=data, runId="grid", requestId="build")
            if step is not None:
                row.update(step=self.scene["steps"][step]["id"], op=self.scene["steps"][step]["op"])
            self.events.append(row)

    def test_incomplete_operation_separate(self):
        report = timings.event_spans(self.task, self.summary, self.scene, self.events)
        self.assertEqual(report["byOp"], [{"op": "qz.prepare", "calls": 1, "elapsedMs": 100}])
        self.assertEqual(report["pending"], {"step": "job", "op": "qz.construct", "observedMs": 75})
        self.assertIn("INDETERMINATE", timings.markdown(report))
        # A recovered manifest need not have an intact final event.
        report = timings.event_spans(self.task, self.summary, self.scene, self.events[:-1])
        self.assertEqual(report["pending"]["observedMs"], 25)

    def test_order_and_success_require_complete_receipts(self):
        summary = dict(self.summary, state="FINISHED", verdict="OBSERVED", completed=1)
        end = dict(self.events[-1], data={"verdict": "OBSERVED"}, type="FINISHED", seq=4)
        with self.assertRaisesRegex(ValueError, "Missing confirmations"):
            timings.event_spans(self.task, summary, self.scene, self.events[:3] + [end])
        receipt = dict(self.events[4], type="CONFIRMED", data={"placed": 2})
        summary = dict(summary, results={**summary["results"], "job": receipt["data"]}, completed=2)
        full = self.events[:4] + [receipt, dict(end, seq=6)]
        report = timings.event_spans(self.task, summary, self.scene, full)
        self.assertEqual(report["settledMs"], 125)
        self.assertIsNone(report["pending"])
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            timings.event_spans(self.task, summary, {"steps": self.scene["steps"][::-1]}, full)
        with self.assertRaisesRegex(ValueError, "action set"):
            timings.event_spans(self.task, dict(summary, completed=1), self.scene, full)
        with self.assertRaisesRegex(ValueError, "Invalid counter"):
            timings.event_spans(self.task, dict(summary, completed=True), self.scene, full)

    def test_error_closes_only_the_confirmed_prefix(self):
        error = {"step": "p", "code": "QZ_HOST_REJECTED"}
        summary = dict(self.summary, state="FINISHED", verdict="BLOCKED", firstDifference=error, results={})
        prefix = self.events[:2] + [dict(self.events[2], type="ERROR", data=error)]
        end = dict(self.events[-1], seq=4, type="FINISHED", data={"firstDifference": error, "verdict": "BLOCKED"})
        report = timings.event_spans(self.task, summary, self.scene, prefix + [end])
        self.assertEqual([r["outcome"] for r in report["steps"]], ["ERROR"])
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            timings.event_spans(self.task, summary, self.scene, prefix + [self.events[3]])
        with self.assertRaisesRegex(ValueError, "Terminal receipt"):
            timings.event_spans(self.task, dict(summary, firstDifference={}), self.scene, prefix + [end])

    def test_bad_journal_is_not_measured(self):
        for i, key, wrong in ((0, "data", {}), (1, "seq", True), (2, "data", {}), (3, "timeMs", 5),
                              (3, "runId", "unrelated"), (4, "op", "world.load"), (5, "timeMs", 999)):
            events = copy.deepcopy(self.events)
            events[i][key] = wrong
            with self.assertRaises((ValueError, KeyError)):
                timings.event_spans(self.task, self.summary, self.scene, events)


if __name__ == "__main__":
    unittest.main()
