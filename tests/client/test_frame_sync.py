"""Synthetic loopback windows only. No game, client connection, or live evidence."""
from copy import deepcopy
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import evidence


def synthetic(second=2010):
    def row(frames, accepted, start, end, tick, received, now):
        result = dict(state="complete", frames=frames, acceptedMs=accepted, startedMs=start,
                      endedMs=end, clientTick=tick, replyTick=received, replyMs=now)
        if frames == 120:
            result["startLagMs"] = start - 1950
        return result

    ready = dict(dispatchedTick=30, dispatchedMs=1000, completedTick=38, completedMs=1400,
                 viewer=row(8, 1020, 1050, 1130, 20, 33, 1150),
                 viewer2=row(8, 1230, 1250, 1380, 25, 38, 1400))
    sample = dict(dispatchedTick=39, dispatchedMs=1450, completedTick=68, completedMs=2900,
                  releaseMs=1950, signedOverlapMs=2380 - second,
                  viewer=row(120, 1460, 1970, 2380, 45, 59, 2450),
                  viewer2=row(120, 1510, second, 2840, 54, 68, 2900))
    return dict(version=1, warmupFrames=8, leadMs=500, requestedFrames=120, ready=ready, frames=sample)


def result(sync):
    frames = sync["frames"]
    stage = {k: frames[k] for k in ("dispatchedTick", "completedTick")}
    for actor in ("viewer", "viewer2"):
        receipt = frames[actor]
        client = {k: receipt[k] for k in ("frames", "acceptedMs", "startedMs", "endedMs", "clientTick")}
        client.update(clock="RenderTickEvent.END interval", framePhase="frames", releaseMs=1950,
                      start={"gl": {}}, end={"gl": {}}, medianMs=2, p95Ms=3, maxMs=8)
        stage[actor] = dict(source="network_client", server={"tick": receipt["replyTick"]}, client=client)
    identities = {name: dict(kind="real_client", uuid=uuid) for name, uuid in evidence.chest_timeline.UUIDS.items()}
    server = dict(dispatchedTick=30, completedTick=68, overlapMs=frames["signedOverlapMs"], overlapConfirmed=True,
                  tickTimes=dict(samples=38, meanMspt=5, p95Mspt=6, maxMspt=7))
    return dict(frameSync=sync, stages={"frames": stage}, server=server,
                source="paired_network_clients", identities=identities)


class FrameSyncTests(unittest.TestCase):
    def setUp(self):
        self.scene = evidence.loads((evidence.TEMPLATES / "parallel.json").read_bytes())
        self.step = self.scene["steps"][0]

    def test_completed_and_legacy(self):
        fresh = result(synthetic())
        report = evidence.verify_dual(self.step, fresh)
        self.assertEqual(report["overlapMs"], 370)
        self.assertEqual(report["frameSync"]["frames"]["viewer2"]["startLagMs"], 60)
        del fresh["frameSync"]
        with self.assertRaises(ValueError):
            evidence.verify_dual(self.step, fresh)
        for actor in ("viewer", "viewer2"):
            client = fresh["stages"]["frames"][actor]["client"]
            for key in ("framePhase", "releaseMs", "acceptedMs"):
                del client[key]
        old = evidence.verify_dual(self.step, fresh)
        self.assertNotIn("frameSync", old)
        with patch.object(evidence, "inspect", return_value=({"paired": old}, {}, {"requestId": "parallel"})):
            with self.assertRaisesRegex(ValueError, "Missing paired frame barrier"):
                evidence.audit(["archive"], require_frame_sync=True)

    def test_bad_release_warmup_and_timestamps(self):
        for path, invalid in (("ready.viewer.state", "waiting"), ("ready.viewer.frames", 7),
                              ("ready.viewer.clientTick", 45), ("ready.completedTick", 39), ("leadMs", 0),
                              ("ready.viewer.replyMs", 1000), ("frames.releaseMs", 1951),
                              ("frames.viewer.startedMs", 1949), ("frames.viewer.startLagMs", 21),
                              ("frames.viewer2.clientTick", 1), ("frames.signedOverlapMs", 371),
                              ("frames.viewer2.acceptedMs", 1400), ("frames.viewer2.endedMs", 2901),
                              ("frames.viewer2.frames", 119), ("frames.completedTick", 69), ("version", True)):
            with self.subTest(path=path):
                data = result(synthetic())
                parent = data["frameSync"]
                *keys, key = path.split(".")
                for name in keys:
                    parent = parent[name]
                parent[key] = invalid
                with self.assertRaises(ValueError):
                    evidence.verify_dual(self.step, data)
        for key, invalid in (("releaseMs", 2020), ("acceptedMs", 2000), ("clock", "tick"), ("framePhase", "ready")):
            data = result(synthetic())
            data["stages"]["frames"]["viewer2"]["client"][key] = invalid
            with self.assertRaises(ValueError):
                evidence.verify_dual(self.step, data)

    def test_refusal_needs_complete_disjoint_measurements(self):
        for second in (2380, 2450):
            sync = synthetic(second)
            self.assertEqual(evidence.frame_sync.verify(self.step, sync), sync)
            with self.assertRaises(ValueError):
                evidence.verify_dual(self.step, result(sync))
        bad = synthetic(2450)
        del bad["frames"]["viewer2"]["endedMs"]
        for invalid in (bad, synthetic(), None):
            with self.assertRaises(ValueError):
                evidence.frame_sync.verify(self.step, invalid)

    def test_audit_no_overlap_opt_in(self):
        raw = evidence.canonical(self.scene)
        digest = hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, self.scene["runId"] + ".parallel")
            path.mkdir()
            env = dict(instance="synthetic", worldSession=self.scene["worldSession"], protocol="1.0", world="MTB_Test",
                       mode="real_ticks", side="dedicated_server", adapters={"client": "synthetic"})
            diff = dict(step="sample", phase="frames", code="NO_FRAME_OVERLAP", frameSync=synthetic(2450))
            common = dict(runId=self.scene["runId"], requestId="parallel")
            summary = dict(**common, taskId=path.name, worldSession=env["worldSession"], protocol="1.0",
                           state="FINISHED", verdict="BLOCKED", startedTick=28, endedTick=70, sha256=digest,
                           actor="viewer", actorKind="real_client", mode="real_ticks", completed=0, assertions=0,
                           firstDifference=diff, results={})
            step = dict(actor="viewer", actorKind="real_client", step="sample", op="client.parallel")
            events = [dict(type="RECEIVED", tick=28, data={"sha256": digest}), dict(type="INTENT", tick=29, **step),
                      dict(type="ERROR", tick=68, data=diff, **step),
                      dict(type="FINISHED", tick=70, data=dict(verdict="BLOCKED", firstDifference=diff))]
            (path / "scenario.json").write_bytes(raw)
            (path / "environment.json").write_bytes(evidence.canonical(env))

            def publish():
                (path / "summary.json").write_bytes(evidence.canonical(summary))
                (path / "events.jsonl").write_bytes(b"\n".join(evidence.canonical(dict(**common, seq=i, **event))
                                                              for i, event in enumerate(events, 1)))

            publish()
            with self.assertRaises(ValueError):
                evidence.audit([path])
            output = subprocess.check_output([sys.executable, "-B", evidence.__file__, "--require-frame-sync",
                                              "--allow-no-overlap", str(path)])
            report, = evidence.loads(output)
            self.assertEqual(report["verdict"], "BLOCKED")
            self.assertEqual(report["paired"]["frameSync"]["frames"]["signedOverlapMs"], -70)
            for key, value in (("code", "CLIENT_OFFLINE"), ("phase", "ready"), ("frameSync", synthetic())):
                previous = deepcopy(diff[key])
                diff[key] = value
                publish()
                with self.assertRaises(ValueError):
                    evidence.audit([path], allow_no_overlap=True)
                diff[key] = previous
            del diff["frameSync"]
            publish()
            with self.assertRaisesRegex(ValueError, "windows unavailable"):
                evidence.audit([path], allow_no_overlap=True)
