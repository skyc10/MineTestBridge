import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from mtb_test_support import BOX, TASK, QueueTest, cli, complete, echo_observation
from mtb import Bridge, canonical, loads, validate
from mtb.protocol import _actions


class TransportTest(QueueTest):
    def test_exact_bytes_and_marker_repair(self):
        submitted = self.bridge.run(self.box)
        self.assertFalse(submitted["duplicate"])
        self.assertEqual((self.root / "requests" / (TASK + ".json")).read_bytes(), canonical(self.box))
        marker = self.root / "inbox" / (TASK + ".ready")
        self.assertEqual(marker.read_bytes(), b"")
        marker.unlink()
        self.assertTrue(self.bridge.run(self.box)["duplicate"])
        self.assertTrue(marker.exists())
        marker.unlink()
        complete(self.root)
        self.status(worldSession="session-02")
        self.assertTrue(self.bridge.run(self.box)["duplicate"])
        self.assertFalse(marker.exists())
        self.box["steps"][0]["count"] = 2
        self.error("REQUEST_CONFLICT", self.bridge.run, self.box)

    def test_competing_clients_and_cli(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            clients = [pool.submit(cli, self.root, "run", str(BOX)) for _ in range(8)]
            replies = []
            for client in clients:
                run = client.result(timeout=20)
                self.assertEqual(0, run.returncode, run.stderr)
                replies.append(loads(run.stdout))
        self.assertEqual(1, sum(not record["duplicate"] for record in replies))
        self.assertEqual({TASK}, {record["taskId"] for record in replies})
        self.assertEqual(1, len(list((self.root / "inbox").iterdir())))
        self.assertEqual(1, len(list((self.root / "requests").iterdir())))
        self.assertEqual([], list(self.root.rglob("*.tmp")))

    def test_marker_failure_is_recoverable(self):
        with patch("mtb.store.Store.marker", side_effect=OSError("cannot write")):
            self.error("IO_ERROR", self.bridge.run, self.box)
        self.assertFalse((self.root / "inbox").exists())
        self.assertTrue(self.bridge.run(self.box)["duplicate"])
        self.assertTrue((self.root / "inbox" / (TASK + ".ready")).exists())

    def test_no_root_or_handshake(self):
        with patch.dict(os.environ, {"MTB_ROOT": ""}):
            self.error("NO_ROOT", Bridge)
        (self.root / "status.json").unlink()
        self.error("OFFLINE", self.bridge.run, self.box)
        self.status(state="STOPPED")
        self.assertFalse(self.bridge.status()["ready"])
        self.error("OFFLINE", self.bridge.run, self.box)
        self.status(heartbeatMs=0)
        self.error("OFFLINE", self.bridge.run, self.box)
        self.status(worldSession="qa-session-02")
        self.error("STALE_SESSION", self.bridge.run, self.box)
        self.status(protocol="2.0")
        self.error("PROTOCOL_MISMATCH", self.bridge.run, self.box)
        self.assertFalse((self.root / "requests").exists())

    def test_missing_capability_modes(self):
        self.box["requires"].append("optional.machine")
        details = self.error("UNSUPPORTED", self.bridge.run, self.box, strict_capabilities=True)
        self.assertEqual(["optional.machine"], details["missingCapabilities"])
        self.assertFalse((self.root / "inbox").exists())
        self.assertEqual(["optional.machine"], self.bridge.run(self.box)["missingCapabilities"])

    def test_archived_only_retransmission(self):
        self.bridge.run(self.box)
        archive = complete(self.root)
        (self.root / "requests" / (TASK + ".json")).unlink()
        self.assertTrue(self.bridge.run(self.box)["duplicate"])
        self.assertFalse((self.root / "requests" / (TASK + ".json")).exists())
        self.box["steps"][0]["count"] = 2
        self.error("REQUEST_CONFLICT", self.bridge.run, self.box)
        (archive / "scenario.json").write_bytes(canonical(self.box))
        self.error("INVALID_REPORT", self.bridge.export, TASK)
        (archive / "scenario.json").unlink()
        self.error("INDETERMINATE", self.bridge.run, self.box)

    def test_directory_confusion_and_fixed_reports(self):
        for task in ("../path.json", ".bad", "one./abs", "C:\\", "one.a/b", "one.a.b", "NUL.one", "x.CON"):
            self.error("INVALID_TASK_ID", self.bridge.result, task)
            self.error("INVALID_TASK_ID", self.bridge.cancel, task)
            self.error("INVALID_TASK_ID", self.bridge.report, task)
        for name in ("../status.json", "report.md:stream", "private", "progress.json", "C:\\"):
            self.error("INVALID_REPORT", self.bridge.report, TASK, name)
        self.error("NOT_FOUND", self.bridge.result, TASK)
        (self.root / "requests").mkdir()
        (self.root / "requests" / (TASK + ".json")).mkdir()
        self.error("UNSAFE_PATH", self.bridge.run, self.box)

    def test_linked_directory_refused(self):
        with tempfile.TemporaryDirectory() as external:
            links = self.root / "requests"
            try:
                links.symlink_to(external, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                # Windows can create directory junctions without developer-mode symlink permission.
                import subprocess
                setup = subprocess.run([
                    "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    "New-Item -ItemType Junction -Path $env:MTB_LINK -Target $env:MTB_TARGET | Out-Null",
                ], env={**os.environ, "MTB_LINK": str(links), "MTB_TARGET": external},
                    capture_output=True, timeout=20)
                self.assertEqual(0, setup.returncode, setup.stderr)
            try:
                self.error("UNSAFE_PATH", self.bridge.run, self.box)
                self.assertEqual([], list(Path(external).iterdir()))
            finally:
                if links.is_symlink():
                    links.unlink()
                else:
                    links.rmdir()

    def test_timeout_cancel_and_paging(self):
        self.bridge.run(self.box)
        page = self.bridge.result(TASK)
        self.assertFalse(page["done"])
        self.assertEqual("QUEUED", page["state"])
        self.error("WAIT_TIMEOUT", self.bridge.wait, TASK, 0)
        self.error("WAIT_TIMEOUT", list, self.bridge.events(TASK, timeout=0))
        self.assertFalse((self.root / "cancel").exists())
        self.assertFalse(self.bridge.cancel(TASK)["duplicate"])
        self.assertTrue(self.bridge.cancel(TASK)["duplicate"])
        complete(self.root, state="CANCELLED", verdict="BLOCKED")
        self.assertFalse(self.bridge.cancel(TASK)["requested"])
        page = self.bridge.result(TASK, limit=2)
        self.assertTrue(page["done"] and page["hasMore"])
        self.assertEqual(2, page["nextCursor"])
        tail = self.bridge.result(TASK, cursor=page["nextCursor"])
        self.assertEqual([3], [event["seq"] for event in tail["events"]])
        self.assertFalse(tail["hasMore"])
        self.assertEqual([1, 2, 3], [event["seq"] for event in self.bridge.events(TASK)])
        self.assertEqual("CANCELLED", self.bridge.wait(TASK, 0)["state"])

    def test_partial_event_and_invalid_sequence(self):
        self.bridge.run(self.box)
        run = self.root / "runs" / TASK
        run.mkdir(parents=True)
        events = run / "events.jsonl"
        events.write_bytes(b'{"seq":1}\n{"seq":2')
        (run / "progress.json").write_bytes(b'{"state":"RUNNING"}')
        page = self.bridge.result(TASK)
        self.assertEqual(1, page["nextCursor"])
        self.assertEqual("RUNNING", page["state"])
        with events.open("ab") as stream:
            stream.write(b'}\n')
        self.assertEqual(2, self.bridge.result(TASK, cursor=1)["nextCursor"])
        with events.open("ab") as stream:
            stream.write(b'{"seq":2}\n')
        self.error("INVALID_REPORT", self.bridge.result, TASK)

    def test_invalid_summary_never_passes(self):
        self.bridge.run(self.box)
        complete(self.root, verdict="PASS", assertions=0)
        self.error("INVALID_REPORT", self.bridge.wait, TASK, 0)
        complete(self.root, taskId="other.task")
        self.error("INVALID_REPORT", self.bridge.result, TASK)

    def test_interrupted_event_preserves_recovery_state(self):
        self.bridge.run(self.box)
        run = complete(self.root, state="INDETERMINATE", verdict="BLOCKED")
        with (run / "events.jsonl").open("ab") as stream:
            stream.write(b'{"seq":4,"type":"INT')
        summary = self.bridge.result(TASK)
        self.assertEqual("INDETERMINATE", summary["state"])
        self.assertEqual(3, summary["nextCursor"])

    def test_reproduction_and_checkpoint(self):
        self.bridge.run(self.box)
        complete(self.root, verdict="FAIL", firstDifference={"step": "move", "xyz": [8, 80, 8]})
        self.assertEqual(self.box, self.bridge.export(TASK))
        prefix = self.bridge.export(TASK, through_failure=True)
        self.assertEqual(["prepare", "move"], [s["id"] for s in prefix["steps"]])
        self.assertIn("离线传输样例", self.bridge.report(TASK, "report.md"))
        self.error("UNSAFE_REPLAY", self.bridge.replay, TASK, "new", "copy", world_session="qa-session-01")
        self.status(worldSession="restored")
        submitted = self.bridge.replay(TASK, "new", "copy", world_session="restored", through_failure=True)
        self.assertEqual("new.copy", submitted["taskId"])
        copy_scene = loads((self.root / "requests/new.copy.json").read_bytes())
        self.assertEqual("restored", copy_scene["worldSession"])
        self.assertEqual(prefix["steps"], copy_scene["steps"])
        complete(self.root, state="INDETERMINATE", verdict="BLOCKED")
        self.error("UNSAFE_REPLAY", self.bridge.replay, TASK, "next", "copy", world_session="restored")

    def test_cold_restore_replay_uses_separate_root(self):
        self.bridge.run(self.box)
        complete(self.root)
        with tempfile.TemporaryDirectory() as restored:
            target = Path(restored)
            info = self.bridge.status()
            info["worldSession"] = "fresh-session"
            (target / "status.json").write_bytes(canonical(info))
            receipt = Bridge(target).replay(TASK, "cold", "copy", world_session="fresh-session",
                                            source=self.bridge)
            self.assertFalse(receipt["duplicate"])
            self.assertTrue((target / "requests/cold.copy.json").is_file())
            self.assertFalse((self.root / "requests/cold.copy.json").exists())

    def test_observations(self):
        with echo_observation(self.root):
            info = self.bridge.discover("items", "minecraft", offset=2, limit=4)
        self.assertEqual("OBSERVED", info["verdict"])
        echoed = info["results"]["read"]["echo"]
        self.assertEqual("minecraft", echoed["namespace"])
        self.assertEqual((2, 4), (echoed["offset"], echoed["limit"]))
        with echo_observation(self.root):
            info = self.bridge.snapshot([-1, 78, -1], [2, 4, 2])
        self.assertNotIn("load", info["results"]["read"]["echo"])
        limits = self.bridge.report(info["taskId"], "scenario.json")["limits"]
        self.assertEqual(4, limits["maxChunks"])
        self.assertEqual(16, limits["maxBlocks"])
        self.error("INVALID_ARGUMENT", self.bridge.discover, "none")
        self.error("INVALID_ARGUMENT", self.bridge.discover, "mods", namespace="../")
        self.error("INVALID_ARGUMENT", self.bridge.snapshot, [0, 0, 0], [1, 2, -3])
        self.error("INVALID_ARGUMENT", self.bridge.result, TASK, cursor=True)
        self.error("INVALID_ARGUMENT", self.bridge.result, TASK, wait_seconds=-1)

    def test_plan_only_reads_and_never_uses_untrusted_op(self):
        self.status(writes=False, capabilities=["world.scan", "discover", "world.set", "unknown.op"])
        plan = self.bridge.plan_observation("minecraft", [8, 80, 8], offset=1, limit=3)
        self.assertTrue(plan["observationOnly"])
        scene = plan["scenario"]
        self.assertEqual("observer", scene["actor"]["id"])
        self.assertEqual(["discover", "world.scan"], scene["requires"])
        self.assertEqual(6, len(scene["steps"]))
        self.assertTrue(all(not s.get("load") and _actions()[s["op"]]["mode"] == "observe"
                            for s in scene["steps"]))
        self.assertIn({"op": "unknown.op", "code": "MISSING_CONTRACT"}, plan["unavailable"])
        self.assertFalse((self.root / "requests").exists())
        validate(scene, self.bridge.status(), strict_capabilities=True)
        self.status(capabilities=["world.set"])
        self.assertIsNone(self.bridge.plan_observation()["scenario"])
        self.status(actors=[])
        self.assertIsNone(self.bridge.plan_observation()["scenario"])

    def test_adapter_metadata_limits(self):
        meta = {"mode": "observe", "required": {"kind": "str"},
                "optional": {"offset": "nat", "limit": "positive", "namespace": "str"},
                "explore": {"kinds": ["machines", "maps"], "maxLimit": 4,
                            "maxOffset": 16, "maxNamespace": 16}}
        with patch.dict(_actions(), {"test.discover": meta, "bad.discover": {**meta, "mode": "fixture"}}):
            self.status(capabilities=["test.discover", "bad.discover"])
            plan = self.bridge.plan_observation("example", limit=20)
            steps = plan["scenario"]["steps"]
            self.assertEqual(["machines", "maps"], [s["kind"] for s in steps])
            self.assertTrue(all(s["limit"] == 4 and s["op"] == "test.discover" for s in steps))
            self.assertIn({"op": "bad.discover", "code": "NOT_READ_ONLY"}, plan["unavailable"])
            self.assertIsNone(self.bridge.plan_observation(offset=25)["scenario"])

    def test_cli_exploration_scene_reusable(self):
        plan = cli(self.root, "explore", "--namespace", "minecraft", "--scene-only")
        self.assertEqual(0, plan.returncode, plan.stderr)
        self.assertFalse((self.root / "requests").exists())
        scene = loads(plan.stdout)
        self.assertTrue(all(s["op"] != "assert.equal" for s in scene["steps"]))
        self.assertFalse(self.bridge.run(scene)["duplicate"])

    def test_cli_fresh_and_existing_records(self):
        self.status(worldSession="reloaded")
        queued = cli(self.root, "run", str(BOX), "--fresh")
        self.assertEqual(0, queued.returncode, queued.stderr)
        task = loads(queued.stdout)["taskId"]
        self.assertNotEqual(TASK, task)
        record = loads((self.root / "requests" / (task + ".json")).read_bytes())
        self.assertEqual("reloaded", record["worldSession"])
        complete(self.root, task)
        finished = cli(self.root, "run", "-", "--wait", "1", data=canonical(record))
        self.assertEqual(0, finished.returncode, finished.stderr)
        self.assertEqual(self.bridge.wait(task), loads(finished.stdout))
        invalid = cli(self.root, "run", "-", data=b'{"bad":1,"bad":2}')
        self.assertEqual(2, invalid.returncode)
        self.assertEqual(b"", invalid.stdout)
        self.assertEqual("INVALID_JSON", loads(invalid.stderr)["error"]["code"])


if __name__ == "__main__":
    unittest.main()
