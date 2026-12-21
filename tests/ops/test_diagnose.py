"""Synthetic archive checks only. No game or transport actions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import diagnose
import test_frame_sync as frames
import test_timeline as chest
from mtb import canonical
from mtb.protocol import digest


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.folder = self.base / "exchange/runs/world.timeout"
        self.folder.mkdir(parents=True)
        self.scene = json.loads((ROOT / "scenarios/world/timeout.json").read_bytes())
        raw = canonical(self.scene)
        (self.folder / "scenario.json").write_bytes(raw)
        self.summary = dict(protocol="1.0", worldSession=self.scene["worldSession"], runId="world",
                            requestId="timeout", taskId=self.folder.name, sha256=digest(raw),
                            startedMs=1, elapsedMs=50, state="FINISHED", verdict="FAIL",
                            completed=1, results={"reload": {"private": "never-copy"}})
        self.events = []
        self.add("RECEIVED", {"sha256": digest(raw)})
        self.add("INTENT", {}, 0)
        self.add("CONFIRMED", self.summary["results"]["reload"], 0)
        self.add("INTENT", {}, 1)

    def add(self, kind, data, step=None):
        i = len(self.events) + 1
        row = dict(seq=i, tick=i, timeMs=i, type=kind, runId="world", requestId="timeout", data=data)
        if step is not None:
            s = self.scene["steps"][step]
            row.update(step=s["id"], op=s["op"])
        self.events.append(row)

    def save(self, stop=False):
        if stop:
            self.summary.update(state="INDETERMINATE", verdict="BLOCKED")
            error = dict(code="SERVER_STOP")
        else:
            error = dict(code="CONDITION_TIMEOUT", xyz=[872, 80, 872], step="expecting", message="never-copy",
                         window=dict(firstTick=1, lastTick=4, elapsed=3, samples=3, missedTicks=1,
                                     stable=0, required=1, longest=0, observed="never-copy"))
            self.add("ERROR", error, 1)
            raw = canonical(dict(self.scene, steps=self.scene["steps"][:2]))
            (self.folder / "repro.json").write_bytes(raw)
            self.summary.update(reproSha256=digest(raw), evidence=["repro.json"])
        self.summary.update(firstDifference=error)
        self.add(self.summary["state"], dict(verdict=self.summary["verdict"], firstDifference=error))
        (self.folder / "summary.json").write_bytes(canonical(self.summary))
        self.write_events()

    def write_events(self):
        (self.folder / "events.jsonl").write_bytes(b"".join(canonical(e) + b"\n" for e in self.events))

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", diagnose.__file__, self.folder, *args], capture_output=True)

    def test_timeout_and_reproduction(self):
        self.save()
        report = diagnose.diagnose(self.folder)
        self.assertEqual(report["diagnostic"], "CONSISTENT")
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual(report["firstDifference"]["window"]["missedTicks"], 1)
        self.assertEqual(report["firstDifference"]["xyz"], [872, 80, 872])
        self.assertEqual(report["lastConfirmed"]["step"], "reload")
        self.assertIsNone(report["pending"])
        self.assertEqual(report["reproduction"]["includedSteps"], 2)
        self.assertFalse(report["reproduction"]["automaticReplay"])
        self.assertNotIn("never-copy", str(report) + diagnose.markdown(report))

    def test_stop_and_incomplete_journal(self):
        for _ in range(20):
            self.add("PROGRESS", {}, 1)
        self.save(stop=True)
        report = diagnose.diagnose(self.folder)
        self.assertEqual(report["pending"]["step"], "expecting")
        self.assertEqual(report["firstDifference"], {"code": "SERVER_STOP"})
        self.assertEqual(report["lastConfirmed"]["step"], "reload")
        self.assertEqual(len(report["timeline"]), 12)
        self.assertIsNone(report["reproduction"]["includedSteps"])
        self.events.pop()
        self.write_events()
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["diagnostic"], "UNVERIFIED")

    def test_invalid_archive_rejected(self):
        self.save()
        self.events[2]["data"] = {"private": "different"}
        self.write_events()
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"never-copy", result.stdout + result.stderr)
        self.events[2]["data"] = self.summary["results"]["reload"]
        self.write_events()
        (self.folder / "repro.json").write_bytes(canonical(self.scene))
        self.assertEqual(self.cli().returncode, 2)

    def test_cli_writes_new_external_directory_only(self):
        self.save()
        out = self.base / "new"
        result = self.cli("--out", out)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), json.loads((out / "diagnosis.json").read_bytes()))
        self.assertIn(b"CONDITION_TIMEOUT", (out / "diagnosis.md").read_bytes())
        for invalid in (out, self.folder / "new", self.base / "exchange/new"):
            self.assertEqual(self.cli("--out", invalid).returncode, 2)

    def test_client_evidence_is_selective(self):
        raw = dict(code="CLIENT_DESYNC", expected=[1, 0], actual=[0, 1], participant="viewer2",
                   sync={"viewer2": {"client": {"elapsedClientTicks": 200, "chat": "never-copy"}}})
        facts = diagnose.difference(raw, self.scene)
        self.assertEqual(facts["elapsedClientTicks"], 200)
        self.assertNotIn("never-copy", str(facts))
        with self.assertRaises(ValueError):
            diagnose.difference(dict(raw, actual=[True, 1]), self.scene)
        for overlap in (-5, 0, 1):
            frame = dict(code="NO_FRAME_OVERLAP", frameSync={"frames": {"signedOverlapMs": overlap}})
            if overlap <= 0:
                self.assertEqual(diagnose.difference(frame, self.scene)["signedOverlapMs"], overlap)
            else:
                with self.assertRaises(ValueError):
                    diagnose.difference(frame, self.scene)


class PairedTests(unittest.TestCase):
    def test_client_click_does_not_override_server(self):
        step, data = chest.synthetic("desync")
        data["click"]["viewer"]["client"]["chat"] = "never-copy"
        report, = diagnose.paired_reports({"steps": [step]}, {"results": {}, "firstDifference": data})
        self.assertFalse(report["confirmed"])
        self.assertEqual(report["coverage"], "TICK_TRACE")
        self.assertEqual(report["delta"], [1, 0, -1])
        self.assertEqual(report["recipient"], "viewer")
        self.assertEqual(report["lastAgreement"]["phase"], "inspect")
        self.assertEqual(report["mismatches"], ["viewer2"])
        _, click, sync = report["phases"]
        row = click["actors"]["viewer"]
        self.assertIs(row["slotCanTake"], False)
        self.assertIs(row["clickReturnedStack"], False)
        self.assertEqual(row["immediateCounts"], [0, 1])
        self.assertLess(row["clickTick"], row["clientTick"])
        self.assertEqual(sync["actors"]["viewer2"]["elapsedClientTicks"], 200)
        self.assertNotIn("never-copy", str(report))
        self.assertNotIn("uuid", str(report))

    def test_prior_receipts_and_unavailable_diagnostics(self):
        step, data = chest.synthetic("race")
        del data["timeline"]
        for u in diagnose.USERS:
            for k in ("slotCanTake", "clickReturnedStack", "immediateCounts", "elapsedClientTicks"):
                del data["stages"]["click"][u]["client"][k]
        pair, = diagnose.paired_reports({"steps": [step]}, {"results": {"dual": data}})
        self.assertTrue(pair["confirmed"])
        self.assertFalse(pair["clickDiagnostics"])
        self.assertIsNone(pair["phases"][1]["actors"]["viewer"]["slotCanTake"])
        self.assertNotIn("lastAgreement", pair)
        failed = diagnose.chest_facts(step, {"code": "CLIENT_TIMEOUT"}, True)
        self.assertEqual(failed, {"coverage": "NO_PAIRED_RECEIPTS"})

    def test_mixed_or_inconsistent_stages_rejected(self):
        for key, value in (("slotCanTake", 0), ("windowId", 7), ("immediateCounts", [1, True])):
            step, data = chest.synthetic("desync")
            del data["timeline"]
            data["click"]["viewer"]["client"][key] = value
            with self.assertRaises(ValueError):
                diagnose.chest_facts(step, data, True)
        for key, value in (("actual", [0, 1]), ("participant", "viewer"), ("serverCounts", [0, 4, 0])):
            step, data = chest.synthetic("desync")
            del data["timeline"]
            with self.assertRaises(ValueError):
                diagnose.chest_facts(step, dict(data, **{key: value}), True)

    def test_observe_and_empty_do_not_infer_click(self):
        for name in ("observe", "empty"):
            step, data = chest.synthetic(name)
            report = diagnose.chest_facts(step, data, name == "empty")
            self.assertNotIn("clickDiagnostics", report)
            if name == "empty":
                self.assertEqual(report["coverage"], "EMPTY_BEFORE_CLICK")
            else:
                self.assertIsNone(report["recipient"])

    def test_frame_windows_are_relative_and_checked(self):
        step = {"id": "sample", "op": "client.parallel", "frames": 120}
        report = diagnose.frame_facts(step, frames.result(frames.synthetic()), False)
        self.assertEqual(report["signedOverlapMs"], 370)
        self.assertEqual(report["actors"]["viewer2"]["startLagMs"], 60)
        self.assertNotIn("startedMs", str(report))
        error = dict(code="NO_FRAME_OVERLAP", frameSync=frames.synthetic(2450))
        failed = diagnose.frame_facts(step, error, True)
        self.assertEqual(failed["signedOverlapMs"], -70)
        error["frameSync"]["frames"]["signedOverlapMs"] = -1
        with self.assertRaises(ValueError):
            diagnose.frame_facts(step, error, True)
