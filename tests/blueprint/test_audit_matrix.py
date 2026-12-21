"""Synthetic archives only. No game, live queue, private card or external JAR required."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "adapters/blueprint"))

import audit_matrix as audit
from mtb import canonical, loads
from mtb.protocol import digest


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(data))


def fixtures(folder):
    """Minimal frozen inputs exercise the real index/CSV compiler and fixed v1 slots."""
    index = []
    for code in ("T03", "T04"):
        root = folder / code
        root.mkdir(parents=True)
        raw = ("synthetic " + code).encode()
        (root / "original.png").write_bytes(raw)
        index.append({"id": code, "sha256": digest(raw), "sizeXYZ": [3, 1, 2], "solid": 2, "preserve": 4})
        geometry = {"counts": {"a": 2}, "sizeXYZ": [3, 1, 2]}
        put(root / "layout.json", geometry)
        put(root / "model.json", {**geometry, "runs": [[0, 0, 0, 2, "a"]]})
        put(root / "mapping.json", {"a": {"block": "minecraft:glass", "meta": 0}})
        put(root / "verification.json", {"sha256": digest(raw), "materials": {"a": 2}, "preserve": 4})
        (root / "materials.csv").write_text("键,注册名,数据值,块数\na,minecraft:glass,0,2\n", encoding="utf-8")
    put(folder / "index.json", index)
    hashes = {f.relative_to(folder).as_posix(): digest(f.read_bytes()) for f in folder.rglob("*") if f.is_file()}
    put(folder / "hashes.json", hashes)
    return digest(canonical(hashes))


def record(root, details, scene, environment):
    """Create independent six-cell observations, including a late publication of partial progress."""
    identity = {key: scene[key] for key in ("runId", "requestId")}
    task = details["taskId"]
    folder = root / "runs" / task
    checksum = digest(canonical(scene))
    results, events = {}, []
    actor = {"actor": "alice", "actorKind": "server_actor"}
    material = {"minecraft:glass@0": 2}
    geometry = {"size": [3, 1, 2], "volume": 6, "chunkCount": 1, "origin": details["at"], "at": details["at"],
                "sourceSha256": details["sourceSha256"], "solid": 2, "preserve": 4, "explicitAir": 0,
                "coordinateSystem": "world_xyz", "mirror": details["mirror"], "rotation": 0,
                "materials": material, "otherObserved": 0}
    tick = 4

    def append(kind, data, **extra):
        events.append({**identity, **actor, "type": kind, "tick": tick,
                       "seq": len(events) + 1, "data": data, **extra})

    append("RECEIVED", {"sha256": checksum}, actor="", actorKind="")
    assertions = 0
    for step in scene["steps"]:
        tick += 4
        name, op = step["id"], step["op"]
        mode = {"assert.equal": "control", "blueprint.build": "fixture", "wait.ticks": "control"}.get(op, "observe")
        append("INTENT", {"at": step.get("at"), "mode": mode}, step=name, op=op)
        tick += 2
        if op == "blueprint.build":
            append("PROGRESS", {"phase": "PLACE"}, step=name, op=op, tick=tick + 1)
            result = {**geometry, "placed": 2, "beforeAir": 2, "path": "native_fixture",
                      "observedMaterials": material, "firstTick": tick - 1, "lastTick": tick}
        elif op == "blueprint.verify":
            result = {**geometry, "firstTick": tick, "lastTick": tick, "scanned": 6, "nonAir": 2, "matched": 6,
                      "observedMaterials": {**material, "minecraft:air@0": 4}, "comparison": "clearance",
                      "ignoredPreserve": 0, "offset": 0, "verified": True, "truncated": False, "differences": [],
                      "chunks": [], "total": 0, "wrong": 0, "changed": 0, "preservedChanged": 0,
                      "unloaded": 0, "missing": 0, "extra": 0}
        elif op == "world.get":
            result = {"xyz": step["at"], "loaded": True, "tile": False, "block": "minecraft:glass",
                      "meta": 0, "tick": tick}
        elif op == "wait.ticks":
            result = {"elapsed": 2, "tick": tick}
        else:
            assert op == "assert.equal"
            assertions += 1
            obj, key = step["field"].split(".")
            result = {"field": step["field"], "passed": True, "expected": step["expected"],
                      "actual": results[obj][key]}
        append("CONFIRMED", result, step=name, op=op)
        results[name] = result
    append("FINISHED", {"verdict": "PASS", "firstDifference": None})
    put(root / "requests" / (task + ".json"), scene)
    put(folder / "scenario.json", scene)
    put(folder / "environment.json", environment)
    put(folder / "world-diff.json", {"coordinateSystem": "world_xyz", "total": 0, "scans": {"scan": results["scan"]}})
    put(folder / "summary.json", {**identity, **actor, "protocol": "1.0", "sha256": checksum,
         "worldSession": scene["worldSession"], "mode": "real_ticks", "startedTick": 4, "endedTick": tick,
         "taskId": task, "assertions": assertions, "results": results, "completed": len(results),
         "evidence": ["environment.json", "scenario.json", "events.jsonl", "world-diff.json", "report.md"],
         "startedMs": 20 if "build" in results else 60, "elapsedMs": 10, "usage": {"blocks": 10 if "build" in results else 8,
         "chunks": 1}, "state": "FINISHED", "verdict": "PASS", "firstDifference": None})
    (folder / "report.md").write_text(f"{task} **PASS** {checksum} {scene['worldSession']}", encoding="utf-8")
    (folder / "events.jsonl").write_bytes(b"".join(canonical(event) + b"\n" for event in events))
    return folder


class MatrixArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.fixtures = base / "fixtures"
        self.pin = fixtures(self.fixtures)
        self.enterContext(patch.object(audit.bp, "V1_MANIFEST", self.pin))
        self.one, self.two = base / "one" / "mtb", base / "two" / "mtb"
        snapshot, jar = base / "cold", base / "target.jar"
        self.opts = {"run_id": "build", "verify_run_id": "read", "cards": ["T03"], "jar": jar, "snapshot": snapshot}
        build = {"sourceCommit": "a" * 40, "sourceSha256": "b" * 64, "sourceDirty": False,
                 "version": "0.1.0", "target": "1.7.10-10.13.4.1614"}
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("mtb/build.json", canonical(build))
        binary = digest(jar.read_bytes())
        self.world = snapshot / "MTB_Test"
        self.region = self.world / "region/r.2.1.mca"
        self.region.parent.mkdir(parents=True)
        self.region.write_bytes(b"synthetic region placeholder")
        self.region.with_name("r.3.1.mca").write_bytes(b"other region placeholder")
        (self.world / ".mtb-isolated").write_bytes(b"one\n")
        (self.world / "level.dat").write_bytes(b"synthetic metadata")
        put(snapshot / "manifest.json", {"kind": "mtb-cold-snapshot-v1", "instance": "one",
            "profile": "forge", "mods": {"main.jar": binary}, "files": audit.lab.tree_hashes(self.world),
            "lastStop": {"instance": "one", "startMs": 10, "clean": True, "exitCode": 0, "stopMs": 40}})
        seal = digest((snapshot / "manifest.json").read_bytes())
        put(self.two / "policy.json", {"instance": "two", "profile": "forge", "snapshot": seal,
                                       "packSha256": "c" * 64})
        self.tasks = {}
        for folder, run, verify in ((self.one, "build", False), (self.two, "read", True)):
            batch = audit.matrix.prepare(self.fixtures, ["T03", "T04"], [960, 24, 960], run,
                                         session=run + "-session", verify=verify)
            for details, scene in batch:
                env = {"worldSession": scene["worldSession"], "protocol": "1.0", "side": "dedicated_server",
                       "writes": True, "serverOnly": True, "mode": "real_ticks", "seed": 77, "profile": "forge",
                       "world": "MTB_Test", "dimension": 0, "minecraft": "1.7.10", "forge": "10.13.4.1614",
                       "instance": folder.parent.name, "build": build, "packSha256": "c" * 64,
                       "jarSha256": binary, "mods": {"minetestbridge": "0.1.0"}, "capabilities": scene["requires"]}
                if verify:
                    env["snapshot"] = seal
                self.tasks[run, details["card"]] = record(folder, details, scene, env)
        self.task = self.tasks["read", "T03"]

    def audit(self, **opts):
        return audit.audit(self.fixtures, self.one, self.two, **{**self.opts, **opts})

    def change(self, file, field, value):
        path = self.task / file
        obj = loads(path.read_bytes())
        current = obj
        for key in field[:-1]:
            current = current[key]
        current[field[-1]] = value
        put(path, obj)

    def test_selected_content_cold_and_target(self):
        result = self.audit(cards=["T03", "T04"])
        self.assertEqual(result["verdict"], "PASS")
        self.assertFalse(result["allCards"])
        self.assertEqual(result["expectedSolid"], 4)
        self.assertEqual(result["verify"]["scanned"], 12)
        self.assertEqual(result["build"]["assertions"], 22)
        self.assertEqual(result["verify"]["assertions"], 20)
        self.assertEqual(result["coldRestore"]["binding"], "environment_and_policy")
        self.assertTrue(result["artifact"]["sameJar"])

    def test_missing_summary_keeps_other_card(self):
        (self.task / "summary.json").unlink()
        result = self.audit(cards=["T03", "T04"])
        self.assertEqual(result["verdict"], "NOT_RUN")
        self.assertEqual([row["check"] for row in result["verify"]["cards"]], ["NOT_RUN", "PASS"])

    def test_explicit_matrix_file_absent_or_inconsistent(self):
        report = self.one.parent / "aggregate.json"
        self.assertEqual(self.audit(build_report=report)["verdict"], "NOT_RUN")
        put(report, {"execution": "dedicated_server", "verdict": "PASS", "expectedSolid": 2, "passed": 1,
                     "cards": [{"card": "T03", "expectedSolid": 2, "taskId": "unrelated.native"}]})
        item = self.audit(build_report=report)["build"]["cards"][0]
        self.assertEqual((item["reported"], item["check"]), ("PASS", "FAIL"))
        self.assertIn("matrix.", item["issue"])

    def test_legacy_same_commit_different_product(self):
        env = self.task / "environment.json"
        record = loads(env.read_bytes())
        del record["snapshot"], record["build"]["sourceDirty"]
        record["jarSha256"] = "0" * 64
        record["build"]["sourceSha256"] = "1" * 64
        put(env, record)
        result = self.audit()
        self.assertEqual(result["contentVerdict"], "PASS")
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertEqual(result["coldRestore"]["binding"], "legacy_policy_only")
        self.assertIn("build.sourceSha256", result["artifact"]["changes"])
        self.assertIn("jarSha256", result["artifact"]["changes"])
        self.assertIn("CLEAN_BUILD_UNPROVEN", result["artifact"]["issues"])

    def test_no_specific_target_or_missing_snapshot(self):
        self.assertEqual(self.audit(jar=None)["verdict"], "NOT_RUN")
        self.assertEqual(self.audit(snapshot=None)["coldRestore"]["verdict"], "NOT_RUN")

    def test_changed_frozen_manifest_or_snapshot(self):
        self.region.write_bytes(b"changed")
        self.assertEqual(self.audit()["coldRestore"]["verdict"], "FAIL")
        put(self.fixtures / "hashes.json", {})
        with self.assertRaisesRegex(ValueError, "manifest digest"):
            self.audit()

    def test_policy_identity_and_receipt(self):
        self.change("environment.json", ["snapshot"], "c" * 64)
        self.assertEqual(self.audit()["coldRestore"]["verdict"], "FAIL")
        self.change("environment.json", ["instance"], "one")
        self.assertIn("new instance", self.audit()["coldRestore"]["issue"])

    def test_queued_input_changed(self):
        incoming = self.two / "requests/read.T03-verify.json"
        incoming.write_bytes(incoming.read_bytes() + b"\n")
        self.assertIn("queued request digest", self.audit()["verify"]["cards"][0]["issue"])

    def test_rehashed_scene_cannot_rebuild_or_change_transform(self):
        scene = loads((self.task / "scenario.json").read_bytes())
        scene["steps"][0]["mirror"] = "none"
        put(self.task / "scenario.json", scene)
        self.change("summary.json", ["sha256"], digest(canonical(scene)))
        self.assertIn("frozen matrix", self.audit()["verify"]["cards"][0]["issue"])

    def test_original_verdict_preserved(self):
        self.change("summary.json", ["verdict"], "FAIL")
        row = self.audit()["verify"]["cards"][0]
        self.assertEqual((row["reported"], row["check"]), ("FAIL", "FAIL"))

    def test_summary_cannot_mask_bad_observations(self):
        saved = (self.task / "summary.json").read_bytes()
        for path, value in ((["scan", "sourceSha256"], "0" * 64), (["scan", "matched"], 5),
                            (["scan", "unloaded"], False), (["scan", "scanned"], 4), (["scan", "verified"], False),
                            (["scan", "mirror"], "z"), (["probe0", "xyz"], [0, 0, 0]), (["check1", "passed"], False)):
            with self.subTest(field=path):
                (self.task / "summary.json").write_bytes(saved)
                self.change("summary.json", ["results", *path], value)
                row = self.audit()["verify"]["cards"][0]
                self.assertEqual((row["reported"], row["check"]), ("PASS", "FAIL"))
                self.assertIn(path[-1], row["issue"])

    def test_future_progress_allowed_but_no_orphan_confirmation(self):
        path = self.task / "events.jsonl"
        events = [loads(line) for line in path.read_bytes().splitlines()]
        events.pop(1)
        for i, event in enumerate(events, 1):
            event["seq"] = i
        path.write_bytes(b"".join(canonical(event) + b"\n" for event in events))
        self.assertIn("event", self.audit()["verify"]["cards"][0]["issue"])

    def test_world_diff_must_agree(self):
        self.change("world-diff.json", ["scans", "scan", "matched"], 0)
        self.assertEqual(self.audit()["verify"]["cards"][0]["issue"], "world-diff.json")

    def test_mixed_session_metadata(self):
        self.change("environment.json", ["seed"], 1234)
        group = self.audit(cards=["T03", "T04"])["verify"]
        self.assertEqual(group["verdict"], "FAIL")
        self.assertEqual(group["cards"][1]["issue"], "mixed environments")


if __name__ == "__main__":
    unittest.main()
