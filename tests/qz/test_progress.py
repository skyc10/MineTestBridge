"""A synthetic, fully independent three-phase site. No game, queue, or original cards are used."""
from copy import deepcopy
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scenarios/qz"))

import audit
import evidence
import postmortem
import progress
import report
import suite
from mtb.protocol import canonical, digest, validate
from ledger import describe_issue
from run import Placement


def save(path, data):
    path.write_bytes(canonical(data))


class Experiment:
    def __init__(self, root, card="demo", source="2"):
        self.root = root
        self.card = card
        self.plan = {"size": [3, 1, 2], "palette": [{"block": "minecraft:wool", "meta": 3}],
                     "runs": [[0, 0, 0, 2, 0]], "sourceSha256": "1" * 64}
        self.environment = {"protocol": "1.0", "worldSession": "local", "mode": "real_ticks",
                            "world": "empty", "instance": "copy", "minecraft": "1.7.10", "forge": "10.13.4.1614",
                            "mods": {"qz_architect": "0.1.0-beta3"}, "adapters": {"client": "0.1.0", "qz": "0.1.0"},
                            "build": {"sourceCommit": "a" * 40, "sourceSha256": source * 64}, "jarSha256": "3" * 64}
        self.folder = root / "runs" / f"trial.{card}-build"
        self.ref = {"identity": "card", "sha256": "1" * 64, "pages": 1, "records": 2}
        (root / card).mkdir()
        save(root / card / "verification.json", self.ref)
        p = Placement(self.plan["size"], [12, 72, 10], rotation=90, mirror="x", anchor=[1, 0, 0])
        steps = [{"op": "qz.read", "id": "png", "card": card, "sha256": self.ref["sha256"]},
                 {"op": "qz.project", "id": "project", **p.fields()}]
        site = {"xyz": p.origin, "instance": "projection"}
        build = {"png": {**self.ref, "card": card, "sizeXYZ": [3, 1, 2], "solid": 2, "preserve": 4,
                         "materials": [{"block": "minecraft:wool", "meta": 3, "count": 2}], "kinds": 1},
                 "project": {**site, "client": {"identity": "card", "instance": "projection", "sizeXYZ": [3, 1, 2],
                                                "basis": [-3, 2, -1], "worldAnchor": [12, 72, 11],
                                                "placed": True, "sampled": True, "projectionActive": True,
                                                "previewFailed": False},
                             "server": {"min": [11, 72, 9], "max": [12, 72, 11], "sizeXYZ": [2, 1, 3]}}}
        for batch, suffix in enumerate(("1", ""), 1):
            steps.extend([{"op": "qz.provision", "id": "stock" + suffix, "batchItems": 1},
                          {"op": "qz.prepare", "id": "supply" + suffix, "bySlot": True}])
            issued = [{"item": "minecraft:wool", "meta": 3, "slot": 35, "count": 1}]
            ledger = {"remaining": 2 - batch, "batch": batch}
            build["stock" + suffix] = {
                **site, "client": {"authorized": True},
                "server": {"fixture": {**ledger, "mode": "fixture", "issued": 1, "totalIssued": batch,
                                       "counts": [1], "before": [0], "slots": 1, "issuedSlots": issued}}}
            build["supply" + suffix] = {
                **site, "client": {"method": "fillMaterial", "actualMoved": 1, "requested": 1, "unresolved": 0,
                                  "reconstructionUnavailable": False, "deposits": deepcopy(issued),
                                  "containerRevision": batch, "code": "OK"},
                "server": {**ledger, "moved": 1, "before": [1], "after": [0], "reconciled": True, "totalMoved": batch}}
        steps.extend([{"op": "qz.construct", "id": "job"},
                      {"op": "assert.equal", "id": "complete", "field": "job.client.state", "expected": "COMPLETE"}])
        build["job"] = {**site, "server": {"elapsedTicks": 33},
                        "client": {"state": "COMPLETE", "mode": "SURVIVAL", "usageComplete": True,
                                   "materialUsage": [{"item": "minecraft:wool", "meta": 3, "used": 2,
                                                      "returned": 0, "uncertain": 0}],
                                   "attempted": 6, "total": 6, "already": 4, "placed": 2, "itemsUsed": 2,
                                   "itemsReturned": 0, "itemsUncertain": 0, "missing": 0, "errors": 0,
                                   "conflicts": 0, "unsupported": 0}}
        task = {"protocol": "1.0", "worldSession": "local", "runId": "trial", "requestId": card + "-build",
                "actor": {"id": "viewer", "kind": "real_client"}, "steps": steps,
                "limits": {"ticks": 1200, "seconds": 300, "maxBlocks": 8, "maxChunks": 25}}
        self.tasks = {"before": suite.scan_task(task, self.plan, p, before=True), "build": task,
                      "after": suite.scan_task(task, self.plan, p, before=False)}
        scan = {**p.fields(), "size": p.size, "origin": p.origin, "sourceSha256": "1" * 64, "volume": 6, "scanned": 6,
                "solid": 2, "preserve": 4, "materials": {"minecraft:wool@3": 2}, "otherObserved": 0}
        self.results = {"build": build,
                        "before": {"scan": {**scan, "nonAir": 0, "observedMaterials": {"minecraft:air@0": 6}}},
                        "after": {"scan": {**scan, "nonAir": 2, "verified": True, "comparison": "clearance",
                                           "matched": 6, "total": 0, "ignoredPreserve": 0,
                                           "observedMaterials": {"minecraft:air@0": 4, "minecraft:wool@3": 2}}}}

    def path(self, name):
        return self.folder if name == "build" else self.folder.with_name(self.folder.name + "-" + name)

    def write(self, name, *, stop=None, state="FINISHED", verdict="PASS", problem=None, torn=False,
              start=None, environment=None):
        path = self.path(name)
        path.mkdir(parents=True, exist_ok=True)
        data = self.tasks[name]
        actor = {"actor": data["actor"]["id"], "actorKind": data["actor"]["kind"]}
        ids = {"requestId": data["requestId"], "runId": data["runId"]}
        identity = validate(data)
        save(path / "scenario.json", data)
        save(path / "environment.json", self.environment if environment is None else environment)
        if start is None:
            start = {"before": 10, "build": 100, "after": 200}[name]
        rows = []

        def event(kind, fields, **extra):
            seq = len(rows) + 1
            rows.append({"seq": seq, "tick": start + seq - 1, **ids, **actor, **extra, "type": kind, "data": fields})

        event("RECEIVED", {"sha256": identity["sha256"]}, actor="", actorKind="")
        confirmed = {}
        assertions = 0
        for step in data["steps"]:
            key = step["id"]
            action = {"op": step["op"], "step": key}
            event("INTENT", {"at": step.get("at")}, **action)
            if key == stop:
                event("PROGRESS", {"awaiting": step["op"], "elapsedTicks": 40}, **action)
                if state == "FINISHED" and problem:
                    event("ERROR", problem, **action)
                break
            if step["op"] == "assert.equal":
                assertions += 1
                value = {"field": step["field"], "passed": True, "expected": step["expected"],
                         "actual": step["expected"]}
            else:
                value = self.results[name][key]
            event("CONFIRMED", value, **action)
            confirmed[key] = value
        summary = path / "summary.json"
        if state is not None:
            if state == "INDETERMINATE" and problem and problem["code"] == "RECOVERY_REQUIRED":
                confirmed = {}
                assertions = 0
            else:
                event(state, {"verdict": verdict, "firstDifference": problem})
            limits = data["limits"]
            usage = {"blocks": min(8, limits["maxBlocks"]), "chunks": min(25, limits["maxChunks"])}
            save(summary, {**ids, **actor, "taskId": identity["taskId"], "sha256": identity["sha256"],
                           "worldSession": data["worldSession"], "protocol": data["protocol"], "mode": "real_ticks",
                           "state": state, "verdict": verdict, "results": confirmed, "completed": len(confirmed),
                           "assertions": assertions, "startedTick": start, "endedTick": rows[-1]["tick"],
                           "elapsedMs": 1000, "usage": usage if name == "build" else {"blocks": 6, "chunks": 1},
                           "firstDifference": problem})
        elif summary.exists():
            summary.unlink()
        (path / "events.jsonl").write_bytes(b"".join(canonical(r) + b"\n" for r in rows) + (b'{"seq":' if torn else b""))

    def write_all(self):
        for name in self.tasks:
            self.write(name)

    def inspect(self, **kwargs):
        return progress.inspect_build(self.folder, self.root, self.plan, **kwargs)[0]


class ProgressTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.exp = Experiment(self.root)
        save(self.root / "index.json", [{"id": "demo"}])

    def matrix(self, **kwargs):
        with patch.object(report, "fixture", return_value=self.exp.plan):
            return report.matrix(self.root, self.root, ["trial"], **kwargs)

    def test_complete_read_only(self):
        self.exp.write_all()

        def files():
            return {p: digest(p.read_bytes()) for p in self.root.rglob("*") if p.is_file()}

        original = files()
        result = self.exp.inspect()
        self.assertEqual(result["verdict"], "PASS", result)
        self.assertEqual(result["audit"]["matched"], 6)
        self.assertEqual(result["materials"]["confirmedBatches"], 2)
        self.assertEqual(result["materials"]["confirmedSlots"], 2)
        self.assertEqual(result["materials"]["itemsUsed"], 2)
        self.assertFalse(result["automaticRetry"])
        matrix = self.matrix(expected_commit="a" * 40, expected_source_sha256="2" * 64, expected_jar_sha256="3" * 64)
        self.assertEqual(matrix["scope"], "CANDIDATE")
        self.assertEqual(matrix["passed"], 1)
        self.assertEqual(matrix["totalsFromVerifiedRuns"]["elapsedMs"], 3000)
        self.assertNotIn(str(self.root), json.dumps(matrix))
        self.assertEqual(original, files())

    def test_missing_and_partial_are_not_pass(self):
        self.exp.write("before")
        row = self.matrix()["cards"][0]
        self.assertEqual(row["verdict"], "BLOCKED")
        self.assertEqual(row["missingPhases"], ["build", "after"])
        self.exp.write("build")
        result = self.exp.inspect()
        self.assertEqual(result["verdict"], "BLOCKED")
        self.assertEqual(result["nextAction"], "VERIFY_RETAINED_WORLD_ONLY")
        self.assertEqual(result["missingPhases"], ["after"])
        self.assertEqual(self.matrix()["passed"], 0)

    def test_build_and_after_without_empty_scan(self):
        self.exp.write("build")
        self.exp.write("after")
        result = self.exp.inspect()
        self.assertEqual(result["missingPhases"], ["before"])
        self.assertEqual(result["verdict"], "BLOCKED")

    def test_retained_world_is_observation_only(self):
        self.exp.write("before")
        self.exp.write("build")
        with patch.object(postmortem, "fixture", return_value=self.exp.plan):
            task = postmortem.inspection(self.exp.folder, self.root, "copy", "observe")
            self.assertEqual(task["requires"], ["blueprint.verify"])
            self.assertTrue(task["steps"][0]["clearance"])
            self.assertEqual(task["steps"][0]["at"], self.exp.tasks["before"]["steps"][0]["at"])
            with self.assertRaisesRegex(ValueError, "different session"):
                postmortem.inspection(self.exp.folder, self.root, "local", "observe")
            self.exp.write("after")
            with self.assertRaisesRegex(ValueError, "missing or failed"):
                postmortem.inspection(self.exp.folder, self.root, "copy", "observe")

    def test_pending_deposit_and_torn_tail(self):
        self.exp.write("before")
        self.exp.write("build", stop="supply", state=None, torn=True)
        result = self.exp.inspect()
        self.assertEqual(result["nextAction"], "OBSERVE_EXISTING_TASK")
        self.assertEqual(result["materials"]["confirmedTransferred"], 1)
        self.assertEqual(result["materials"]["issuedUnconfirmed"], 1)
        self.assertEqual(result["materials"]["issued"], 2)
        self.assertIsNone(result["materials"]["itemsUsed"])
        phase = result["phases"]["build"]
        self.assertTrue(phase["tornTail"])
        self.assertEqual(phase["pendingIntent"]["id"], "supply")
        self.assertEqual(phase["lastProgress"]["elapsedTicks"], 40)
        self.assertEqual(self.matrix()["cards"][0]["progress"]["issuedUnconfirmed"], 1)

    def source_layout(self, manual):
        for step in self.exp.tasks["build"]["steps"]:
            if step["op"] == "qz.prepare":
                step["bySlot"] = manual
        rows = self.exp.results["build"]
        for suffix in ("1", ""):
            fixture = rows["stock" + suffix]["server"]["fixture"]
            fixture.update(inventorySlots=40, sourceLimit=36, freeSlots=34)
            client = rows["supply" + suffix]["client"]
            client.update(checkedSlots=1, pageSources=3)
            if not manual:
                client.pop("deposits")
                client["method"] = "replenishMaterials"
        return rows

    def test_supply_methods_are_separate_and_check_the_input_page(self):
        for manual in (True, False):
            self.source_layout(manual)
            self.exp.write_all()
            result = self.exp.inspect()
            self.assertEqual(result["verdict"], "PASS")
            issue = result["phases"]["build"]["lastIssue"]
            self.assertEqual((issue["inventorySlots"], issue["sourceLimit"], issue["highestSlot"]), (40, 36, 35))
            self.assertEqual(issue["outsideSourceWindow"], [])
            summary = self.matrix()["cards"][0]
            self.assertEqual(summary["checkedSourceSlots"], 2)
            self.assertEqual(summary["confirmedManualSlots"], 2 if manual else 0)
            self.assertEqual(summary["supplyMethod"], "fillMaterial" if manual else "replenishMaterials")

    def test_automatic_supply_cannot_hide_invalid_source_slots(self):
        rows = self.source_layout(False)
        self.exp.write_all()
        stock = rows["stock1"]["server"]["fixture"]
        client = rows["supply1"]["client"]
        source = stock["issuedSlots"][0]
        for field, key, value in ((source, "slot", 36), (source, "slot", -1), (source, "count", 0),
                                  (source, "meta", 4), (stock, "freeSlots", 0), (stock, "inventorySlots", 35),
                                  (stock, "sourceLimit", 40), (client, "checkedSlots", 0),
                                  (client, "pageSources", 37), (client, "method", "fillMaterial")):
            with self.subTest(key=key):
                old = field[key]
                field[key] = value
                self.exp.write("build")
                self.assertEqual(self.exp.inspect()["verdict"], "BLOCKED")
                field[key] = old
        client["deposits"] = deepcopy(stock["issuedSlots"])
        self.exp.write("build")
        self.assertEqual(self.exp.inspect()["reason"], "UNEXPECTED_SLOT_DEPOSITS")

    def test_legacy_rejected_materials_page_preserves_unconfirmed_issue(self):
        for step in self.exp.tasks["build"]["steps"]:
            if step["op"] == "qz.prepare":
                step["bySlot"] = False
        self.exp.results["build"]["stock1"]["server"]["fixture"]["issuedSlots"][0]["slot"] = 39
        self.exp.write("before")
        self.exp.write("build", stop="supply1", verdict="BLOCKED",
                       problem={"code": "QZ_HOST_REJECTED", "message": "qz.prepare 背包槽位或数量无效"})
        result = self.exp.inspect()
        self.assertEqual(result["reason"], "QZ_HOST_REJECTED")
        self.assertEqual(result["materials"]["issuedUnconfirmed"], 1)
        self.assertEqual(result["materials"]["confirmedTransferred"], 0)
        self.assertIsNone(result["materials"]["itemsUsed"])
        phase = result["phases"]["build"]
        self.assertEqual(phase["lastIssue"]["outsideSourceWindow"], [39])
        self.assertEqual(phase["diagnostic"]["requestedMethod"], "replenishMaterials")
        self.assertNotIn("hostStage", phase["diagnostic"])
        self.assertFalse(result["automaticRetry"])

    def test_t01_boundary_diagnostic_does_not_infer_backpack_length(self):
        # Synthetic counts with the reported total and range. CheckSourceSlots decodes the real palette.
        counts = [64, 7] + [53] * 16 + [60]
        rows = [{"slot": 36 - i, "count": count} for i, count in enumerate(counts)]
        self.assertEqual(sum(r["count"] for r in rows), 979)
        info = describe_issue({"issuedSlots": rows})
        self.assertEqual((info["listedSlots"], info["lowestSlot"], info["highestSlot"]), (19, 18, 36))
        self.assertEqual(info["outsideSourceWindow"], [36])
        self.assertEqual(info["invalidCounts"], 0)
        self.assertNotIn("inventorySlots", info)

    def test_extended_inventory_capacity_blocks_before_issuing(self):
        self.exp.write("before")
        self.exp.write("build", stop="stock1", verdict="BLOCKED",
                       problem={"code": "QZ_SOURCE_OUT_OF_RANGE", "inventorySlots": 40,
                                "sourceLimit": 36, "freeSlots": 32, "sourceSlot": 39})
        result = self.exp.inspect()
        self.assertEqual(result["materials"]["issued"], 0)
        self.assertEqual(result["phases"]["build"]["diagnostic"]["sourceSlot"], 39)
        self.assertEqual(result["reason"], "QZ_SOURCE_OUT_OF_RANGE")
        self.exp.write("build", stop="supply1", verdict="BLOCKED",
                       problem={"code": "QZ_HOST_REJECTED", "message": "qz.prepare materials private"})
        diagnosis = self.exp.inspect()["phases"]["build"]["diagnostic"]
        self.assertEqual(diagnosis["hostStage"], "materials")
        self.assertEqual(diagnosis["requestedMethod"], "fillMaterial")
        self.assertNotIn("private", json.dumps(diagnosis))

    def test_freshness_is_only_a_hint(self):
        self.exp.write("before")
        self.exp.write("build", stop="job", state=None)
        heartbeat = {"state": "RUNNING", "worldSession": "local", "currentTask": "trial.demo-build",
                     "heartbeatMs": int(time.time() * 1000)}
        for changes, expected in (({}, "CURRENT"), ({"worldSession": "new"}, "OTHER_SESSION"),
                                  ({"heartbeatMs": 1}, "STALE"), ({"currentTask": None}, "NOT_CURRENT")):
            save(self.root / "status.json", {**heartbeat, **changes})
            data = self.exp.inspect(live_status=True)
            self.assertEqual(data["heartbeat"]["signal"], expected)
            self.assertEqual(data["verdict"], "BLOCKED")
            self.assertIsNone(data["materials"]["placed"])

    def test_terminal_failures_do_not_infer_consumption(self):
        self.exp.write("before")
        for state, error in (("TIMED_OUT", "TIMEOUT"), ("FINISHED", "QZ_CHANNEL_CLOSED"),
                             ("INDETERMINATE", "RECOVERY_REQUIRED"), ("CANCELLED", "CANCELLED")):
            self.exp.write("build", stop="job", state=state, verdict="BLOCKED",
                           problem={"code": error, "step": "job", "xyz": [11, 72, 9], "unconfirmedReceipt": True},
                           torn=state == "INDETERMINATE")
            result = self.exp.inspect()
            self.assertEqual(result["reason"], error, result)
            self.assertEqual(result["stoppedPhase"], "build")
            self.assertEqual(result["materials"]["confirmedTransferred"], 2)
            self.assertIsNone(result["materials"]["itemsUsed"])
            self.assertEqual(result["phases"]["build"]["diagnostic"]["xyz"], [11, 72, 9])
            self.assertEqual(result["nextAction"], "PRESERVE_AND_RECONCILE")

    def test_contract_rejection_before_actor_binding(self):
        self.exp.write("before")
        self.exp.write("build")
        folder = self.exp.folder
        summary = json.loads((folder / "summary.json").read_bytes())
        first = json.loads((folder / "events.jsonl").read_bytes().splitlines()[0])
        error = {"code": "UNSUPPORTED"}
        last = {**first, "seq": 2, "type": "REJECTED", "data": {"firstDifference": error, "verdict": "UNSUPPORTED"}}
        (folder / "events.jsonl").write_bytes(canonical(first) + b"\n" + canonical(last) + b"\n")
        summary.update(actor="", actorKind="", results={}, completed=0, assertions=0, firstDifference=error,
                       state="REJECTED", verdict="UNSUPPORTED", endedTick=first["tick"], usage={})
        save(folder / "summary.json", summary)
        data = self.exp.inspect()
        self.assertEqual(data["verdict"], "UNSUPPORTED")
        self.assertEqual(data["materials"]["issued"], 0)
        self.assertIsNone(data["materials"]["itemsUsed"])

    def test_site_failure_exposes_coordinates(self):
        self.exp.write_all()
        self.exp.results["after"]["scan"].update(
            total=1, matched=5, verified=False, firstDifference={"xyz": [11, 72, 10], "kind": "missing"})
        self.exp.write("after", stop="expectedtotal", verdict="FAIL", problem={"code": "ASSERTION_FAILED"})
        result = self.exp.inspect()
        self.assertEqual(result["verdict"], "FAIL")
        self.assertEqual(result["stoppedPhase"], "after")
        self.assertEqual(result["phases"]["after"]["diagnostic"]["worldDifference"]["xyz"], [11, 72, 10])

    def test_inconsistent_phase_cannot_verify(self):
        self.exp.write_all()
        self.exp.write("after", start=80)
        self.assertEqual(self.exp.inspect()["reason"], "PHASE_ORDER_MISMATCH")
        self.exp.write("after", environment={**self.exp.environment, "jarSha256": "5" * 64})
        self.assertEqual(self.exp.inspect()["reason"], "PHASE_BUILD_MISMATCH")
        self.exp.tasks["after"]["worldSession"] = "foreign"
        self.exp.write("after", environment={**self.exp.environment, "worldSession": "foreign"})
        self.assertEqual(self.exp.inspect()["reason"], "PHASE_SESSION_MISMATCH")
        self.exp.tasks["after"]["worldSession"] = "local"
        self.exp.tasks["after"]["steps"][0]["mirror"] = "none"
        self.exp.write("after")
        self.assertEqual(self.exp.inspect()["reason"], "PHASE_PLACEMENT_MISMATCH")

    def test_consistent_local_forgery_is_not_independent_evidence(self):
        self.exp.write_all()
        rows = self.exp.results["build"]
        for target, key, bad in ((rows["project"]["client"], "basis", [1, 2, 3]),
                                 (rows["stock"]["server"]["fixture"], "batch", 1),
                                 (rows["supply"]["client"], "containerRevision", 1),
                                 (rows["supply1"]["client"]["deposits"][0], "slot", 14),
                                 (rows["supply1"]["client"], "unresolved", 1),
                                 (rows["job"]["client"]["materialUsage"][0], "meta", 4),
                                 (rows["job"]["client"], "itemsUsed", 3),
                                 (rows["job"]["client"], "usageComplete", False)):
            with self.subTest(field=key):
                original = target[key]
                target[key] = bad
                self.exp.write("build")
                self.assertEqual(self.exp.inspect()["verdict"], "BLOCKED")
                target[key] = original

    def test_untrusted_terminal_or_journal(self):
        self.exp.write_all()
        summary = self.exp.folder / "summary.json"
        original = json.loads(summary.read_bytes())
        for data in ({**original, "sha256": "4" * 64}, {**original, "results": {}},
                     {**original, "assertions": 0}, {**original, "actor": "another"},
                     {**original, "usage": {"blocks": 7, "chunks": 25}}):
            save(summary, data)
            self.assertEqual(self.exp.inspect()["verdict"], "BLOCKED")
        self.exp.write("build", torn=True)
        self.assertEqual(self.exp.inspect()["phases"]["build"]["reason"], "TORN_TERMINAL_RECORD")
        self.exp.write("build")
        journal = self.exp.folder / "events.jsonl"
        events = [json.loads(row) for row in journal.read_bytes().splitlines()]
        for index, key, value in ((1, "seq", 30), (0, "data", {"sha256": "0" * 64}), (4, "op", "world.set")):
            previous = events[index][key]
            events[index][key] = value
            journal.write_bytes(b"".join(canonical(row) + b"\n" for row in events))
            self.assertEqual(self.exp.inspect()["verdict"], "BLOCKED")
            events[index][key] = previous

    def test_inconsistent_archive_identity(self):
        self.exp.write_all()
        for value in (None, "", "unknown", "0" * 40, "bogus", "b" * 39):
            self.exp.environment["build"]["sourceCommit"] = value
            self.exp.write_all()
            self.assertEqual(self.matrix()["candidatePassed"], 0)
            self.assertEqual(self.exp.inspect()["phases"]["build"]["reason"], "MISSING_BUILD_IDENTITY")

    def test_release_requires_explicit_clean_provenance(self):
        self.exp.write_all()
        self.assertEqual(self.matrix(require_clean=True)["scope"], "REJECTED_UNCLEAN_BUILD")
        self.exp.environment["build"]["sourceDirty"] = True
        self.exp.write_all()
        self.assertEqual(self.matrix()["scope"], "REJECTED_UNCLEAN_BUILD")
        self.assertEqual(self.matrix(historical=True)["passed"], 1)
        self.exp.environment["build"]["sourceDirty"] = False
        self.exp.write_all()
        self.assertEqual(self.matrix(require_clean=True)["candidatePassed"], 1)

    def test_scenario_model_and_budget_must_match(self):
        self.exp.write_all()
        self.exp.tasks["build"]["limits"]["maxBlocks"] = 7
        self.exp.write("build")
        self.assertEqual(self.exp.inspect()["reason"], "QZ_BUDGET_SHORTFALL")
        self.exp.tasks["build"]["limits"]["maxBlocks"] = 8
        self.exp.tasks["build"]["limits"]["maxChunks"] = 24
        self.exp.write("build")
        self.assertEqual(self.exp.inspect()["reason"], "QZ_BUDGET_SHORTFALL")
        self.exp.tasks["build"]["limits"]["maxChunks"] = 25
        self.exp.write("build")
        self.exp.tasks["after"]["steps"][0]["plan"] = {**self.exp.plan, "runs": [[0, 1, 0, 2, 0]]}
        self.exp.write("after")
        self.assertEqual(self.exp.inspect()["reason"], "INVALID_SCAN_STAGE")

    def test_only_explicit_history_can_combine_candidates(self):
        self.exp.write_all()
        other = Experiment(self.root, card="second", source="4")
        other.write_all()
        save(self.root / "index.json", [{"id": "demo"}, {"id": "second"}])
        mixed = self.matrix()
        self.assertEqual(mixed["scope"], "REJECTED_MIXED_BUILD")
        self.assertEqual(mixed["individuallyVerified"], 2)
        self.assertEqual(mixed["passed"], 0)
        self.assertIn("REJECTED_MIXED_BUILD", report.markdown(mixed))
        history = self.matrix(historical=True)
        self.assertEqual(history["scope"], "HISTORICAL_MIXED")
        self.assertEqual(history["passed"], 2)
        self.assertEqual(history["candidatePassed"], 0)
        self.assertEqual(self.matrix(cards=["demo"], expected_commit="b" * 40)["scope"], "REJECTED_UNEXPECTED_BUILD")
        with self.assertRaises(ValueError):
            self.matrix(historical=True, expected_commit="a" * 40)

    def test_malformed_data_and_size_limits(self):
        self.exp.write_all()
        file = self.exp.folder / "summary.json"
        with self.assertRaisesRegex(ValueError, "EVIDENCE_SIZE_LIMIT"):
            evidence.raw(file, 8)
        file.write_bytes(b'{"verdict":"PASS","verdict":"PASS"}')
        self.assertEqual(self.exp.inspect()["verdict"], "BLOCKED")
        file.unlink()
        file.mkdir()
        self.assertEqual(self.exp.inspect()["phases"]["build"]["reason"], "UNSAFE_EVIDENCE_PATH")

    def test_repeated_or_mismatched_preflight_stops_before_writes(self):
        group = [({"card": self.exp.card, "verification": "separate_empty_and_clearance"}, list(self.exp.tasks.values()))]
        self.exp.write_all()

        class TestBridge:
            def __init__(self, exp, duplicate, corrupt):
                self.exp, self.duplicate, self.corrupt = exp, duplicate, corrupt
                self.submitted = []

            def run(self, data, **kwargs):
                self.submitted.append(data["requestId"])
                return {**validate(data), "duplicate": self.duplicate}

            def wait(self, task, **kwargs):
                result = json.loads((self.exp.root / "runs" / task / "summary.json").read_bytes())
                return {**result, "sha256": "b" * 64} if self.corrupt else result

        for duplicate, corrupt, count in ((True, False, 1), (False, True, 1), (False, False, 3)):
            fake = TestBridge(self.exp, duplicate, corrupt)
            with redirect_stderr(io.StringIO()), patch.object(suite, "fixture", return_value=self.exp.plan), \
                    patch.object(audit, "fixture", return_value=self.exp.plan):
                results = suite.execute(fake, group, self.root, self.root)
            self.assertEqual(len(fake.submitted), count)
            self.assertEqual(results[0]["verdict"], "PASS" if count == 3 else "BLOCKED")


if __name__ == "__main__":
    unittest.main()
