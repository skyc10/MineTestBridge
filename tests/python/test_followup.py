import os
import subprocess
import sys
import unittest
from copy import deepcopy
from unittest.mock import patch

from mtb_test_support import OBSERVATION, REPO, QueueTest, cli, environment, observation_fixture, sample_status
from mtb import canonical, loads, validate
from mtb.protocol import MAX_LIMITS, _actions
from mtb_mcp.tools import call


SPEC = {"source": "fixture-contract-v2", "checks": {"point.cells.1.block": "minecraft:stone"}}


class ObservationTest(QueueTest):
    def setUp(self):
        super().setUp()
        self.directory = observation_fixture(self.root)

    def plan(self, **args):
        return self.bridge.plan_observation(source_task=OBSERVATION, **args)

    def edit(self, name, **updates):
        path = self.directory / name
        path.write_bytes(canonical({**loads(path.read_bytes()), **updates}))

    def no_submission(self):
        self.assertFalse((self.root / "inbox").exists())
        self.assertEqual([OBSERVATION + ".json"], [p.name for p in (self.root / "requests").iterdir()])

    def test_verified_read_and_described_structure(self):
        self.status(writes=False, worldSession="fresh")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        plan = self.plan()
        self.assertEqual("qa-session-01", plan["source"]["worldSession"])
        self.assertEqual("fresh", plan["worldSession"])
        self.assertEqual("live", plan["target"])
        self.assertFalse(plan["automaticSubmission"])
        self.assertTrue(plan["observationOnly"] and plan["readOnly"])
        self.assertEqual("alice", plan["source"]["actor"]["id"])
        self.assertEqual(["repeat:blocks", "repeat:point"], plan["selected"])
        self.assertEqual(["minecraft:stone"], plan["observations"][0]["keys"])
        self.assertEqual("string", plan["observations"][1]["fields"]["point.cells.1.block"])
        self.assertNotIn(b"never include this game string", canonical(plan))
        self.assertEqual(1, plan["observations"][1]["unloaded"])
        self.assertEqual([16, 80, 8], plan["focus"]["xyz"])
        self.assertIn("tile:point:1", plan["choices"])
        scene = plan["scenario"]
        self.assertEqual({"id": "observer", "kind": "server_actor"}, scene["actor"])
        self.assertEqual((2, 2), (scene["limits"]["maxChunks"], scene["limits"]["maxBlocks"]))
        self.assertEqual(self.bridge.export(OBSERVATION)["steps"], scene["steps"])
        self.assertNotEqual(scene["requestId"], self.plan()["scenario"]["requestId"])
        validate(scene, self.bridge.status(), strict_capabilities=True)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.no_submission()

    def test_next_registry_tile_and_explicit_machine_field(self):
        field = "sample:slots"
        status = sample_status()
        status["machineFields"] = {field: {"type": "number", "unit": "slots", "side": "server", "version": "1"}}
        status["capabilities"] += [field, "unsafe:missing", "unknown.op"]
        self.status(**status)
        plan = self.plan()
        self.assertIn({"op": "unknown.op", "code": "MISSING_CONTRACT"}, plan["unavailable"])
        self.assertIn({"field": "unsafe:missing", "code": "MISSING_DESCRIPTION"}, plan["unavailable"])
        self.assertFalse(any(s["op"] == "observe.machine" for s in plan["scenario"]["steps"]))
        selected = ["next:blocks", "get:point:1", "tile:point:1", "machine:point:1:sample:slots"]
        next_scene = self.plan(follow=selected)["scenario"]
        self.assertEqual([plan["choices"][key] for key in selected], next_scene["steps"])
        self.assertTrue(all(not s.get("load") and _actions()[s["op"]]["mode"] == "observe"
                            for s in next_scene["steps"]))
        self.assertEqual(1, next_scene["steps"][0]["offset"])
        self.assertEqual("minecraft", next_scene["steps"][0]["namespace"])
        self.assertIn(field, next_scene["requires"])
        self.assertEqual(3, next_scene["limits"]["maxBlocks"])
        self.assertEqual(1, next_scene["limits"]["maxChunks"])
        self.assertNotIn("observe.series", plan["scenario"]["requires"])
        key = "series:point:1:sample:slots"
        short = self.plan(follow=[key])["scenario"]
        self.assertEqual([{"op": "observe.series", "id": "series-1", "at": [16, 80, 8],
                           "fields": [field], "ticks": 8}], short["steps"])
        self.assertEqual(8, short["limits"]["maxBlocks"])
        self.assertEqual(["observe.series", field], short["requires"])
        self.error("INVALID_REFERENCE", self.plan, follow=["machine:point:1:unsafe:missing"])
        self.error("INVALID_REFERENCE", self.plan, follow=["world.set"])
        self.no_submission()

    def test_series_reuse_and_precise_budget(self):
        names = ["sample:slots", "sample:lit"]
        columns = [{"type": kind, "version": "1", "unit": "", "side": "server"} for kind in ("number", "boolean")]
        status = sample_status(machineFields=dict(zip(names, columns)))
        status["capabilities"].extend(names)
        step = {"id": "s", "op": "observe.series", "at": [8, 80, 8], "fields": names, "ticks": 3}
        result = {"fields": names, "columns": columns, "count": 3, "requested": 3, "firstTick": 40,
                  "lastTick": 42, "xyz": step["at"], "changes": [1, 1],
                  "samples": [{"tick": 40 + i, "values": v}
                              for i, v in enumerate([[1, False], [1.0, False], [2, True]])]}
        observation_fixture(self.root, steps=[step], results={"s": result}, status=status)
        self.status(**status)
        self.assertEqual([step], self.plan()["scenario"]["steps"])
        mixed = self.plan(follow=["repeat:s", "get:s:0"],
                          expectations={"source": "spec", "checks": {"s.samples.2.values.1": True}})
        self.assertEqual(7, mixed["scenario"]["limits"]["maxBlocks"])
        self.assertTrue(set(names) <= set(mixed["scenario"]["requires"]))
        for limit in ({"ticks": 4}, {"maxBlocks": 6}):
            self.status(**{**status, "limits": {**MAX_LIMITS, **limit}})
            self.error("BUDGET_EXCEEDED", self.plan, follow=["repeat:s", "get:s:0"])
        self.status(**{**status, "capabilities": status["capabilities"][:-1]})
        self.assertNotIn("repeat:s", self.plan()["choices"])
        changed = deepcopy(status)
        changed["machineFields"][names[0]]["version"] = "2"
        self.status(**changed)
        self.assertIn("DESCRIPTION_CHANGED", [e["code"] for e in self.plan()["unavailable"]])
        for override in ({"fields": names[::-1]}, {"changes": [1, True]}, {"count": 2}, {"firstTick": 39},
                         {"columns": columns[::-1]}, {"samples": result["samples"][:-1]},
                         {"samples": [result["samples"][0]] * 3},
                         {"samples": [*result["samples"][:2], {"tick": 42, "values": [2, 1]}]}):
            observation_fixture(self.root, steps=[step], results={"s": {**result, **override}}, status=status)
            self.error("INVALID_OBSERVATION", self.plan, archived=True)
        self.no_submission()

    def test_tile_adapter_uses_only_trusted_marker_and_verified_position(self):
        spec = {"mode": "observe", "required": {"at": "pos"}, "optional": {"side": "str"},
                "explore": {"tile": True}}
        catalog = {"demo.inspect": spec, "demo.unavailable": spec, "demo.set": {**spec, "mode": "fixture"},
                   "demo.extra": {**spec, "required": {"at": "pos", "side": "str"}},
                   "demo.unmarked": {**spec, "explore": {}}, "demo.false": {**spec, "explore": {"tile": 1}}}
        with patch.dict(_actions(), catalog):
            status = sample_status(writes=False, adapters={"untrusted": {"op": "demo.unmarked", "at": [5, 6, 7]}})
            status["capabilities"].extend([op for op in catalog if op != "demo.unavailable"])
            self.status(**status)
            key = "adapter:point:1:demo.inspect"
            plan = self.plan()
            self.assertEqual([key], [k for k in plan["choices"] if k.startswith("adapter:") and ":demo." in k])
            self.assertNotIn("demo.inspect", plan["scenario"]["requires"])
            self.assertEqual([{"id": "adapter-1", "op": "demo.inspect", "at": [16, 80, 8]}],
                             self.plan(follow=[key])["scenario"]["steps"])
            self.error("INVALID_REFERENCE", self.plan, at=[15, 80, 8], follow=[key])
            result = self.bridge.report(OBSERVATION)["results"]
            result["point"]["cells"][1]["tile"] = False
            observation_fixture(self.root, results=result)
            self.assertNotIn(key, self.plan()["choices"])
            observation_fixture(self.root)
            self.status(**{**status, "actors": []})
            self.assertNotIn(key, self.plan()["choices"])
        self.no_submission()

    def test_gt_tile_followups_match_loaded_adapter_and_do_not_auto_submit(self):
        self.status(writes=False)
        keys = ["adapter:point:1:gt.ports", "adapter:point:1:gt.read"]
        plan = self.plan()
        self.assertEqual(keys, sorted(k for k in plan["choices"] if ":gt." in k))
        self.assertFalse(set(keys) & set(plan["selected"]))
        scene = self.plan(follow=keys)["scenario"]
        self.assertEqual(["gt.ports", "gt.read"], [step["op"] for step in scene["steps"]])
        self.assertEqual([[16, 80, 8]] * 2, [step["at"] for step in scene["steps"]])
        self.assertEqual(2, scene["limits"]["maxBlocks"])
        validate(scene, self.bridge.status(), strict_capabilities=True)
        self.status(writes=False, capabilities=[k for k in _actions() if not k.startswith("gt.")])
        self.assertFalse(any(":gt." in k for k in self.plan()["choices"]))
        self.error("INVALID_REFERENCE", self.plan, follow=keys)
        self.no_submission()

    def test_plan_response_and_nesting_limits(self):
        steps = [{"op": "player.state", "id": f"p{i}"} for i in range(32)]
        data = {"x" * 90: {"y" * 84 + str(i): 1 for i in range(48)}}
        observation_fixture(self.root, steps=steps, results={s["id"]: data for s in steps})
        plan = self.plan()
        self.assertLessEqual(len(canonical(plan)), 192 * 1024)
        self.assertTrue(all(i["truncated"] for i in plan["observations"]))
        self.status(adapters={"oversized": "x" * 200000})
        self.error("BUDGET_EXCEEDED", self.plan)
        nested = []
        for _ in range(550):
            nested = [nested]
        self.error("INVALID_JSON", self.plan, expectations={"source": "spec", "checks": {"p0.field": nested}})
        self.no_submission()

    def test_unloaded_cell_never_becomes_air_or_implicitly_loads(self):
        plan = self.plan(at=[15, 80, 8], follow=["chunk:point:0"])
        self.assertFalse(plan["focus"]["loaded"])
        self.assertIn({"code": "NOT_LOADED", "xyz": [15, 80, 8]}, plan["unavailable"])
        self.assertEqual("world.chunk", plan["scenario"]["steps"][0]["op"])
        self.assertNotIn("tile:point:0", plan["choices"])
        self.error("INVALID_REFERENCE", self.plan, at=[15, 80, 8], follow=["tile:point:1"])
        self.error("INVALID_REFERENCE", self.plan, at=[19, 80, 8])
        self.error("INVALID_ARGUMENT", self.plan, at=[True, 80, 8])
        self.error("INVALID_REFERENCE", self.plan, expectations={
            "source": "abc", "checks": {"point.cells.0.block": "minecraft:air"}})
        self.no_submission()

    def test_external_expectations_do_not_copy_results(self):
        # The fixture observed a chest. The independent specification deliberately expects stone.
        plan = self.plan(expectations=SPEC)
        self.assertFalse(plan["observationOnly"])
        self.assertTrue(plan["readOnly"])
        self.assertEqual("external", plan["expectations"]["origin"])
        self.assertEqual("caller_declared", plan["expectations"]["independence"])
        self.assertEqual(["repeat:point"], plan["selected"])
        steps = plan["scenario"]["steps"]
        self.assertEqual(2, len(steps))
        self.assertEqual({"op": "assert.equal", "id": "external-fixture-contract-v2-1",
                          "field": "point.cells.1.block", "expected": "minecraft:stone"}, steps[-1])
        self.assertNotIn("verdict", plan)
        self.assertNotIn(b"minecraft:chest", canonical(plan["scenario"]))
        self.assertEqual(["assert.equal", "world.scan"], plan["scenario"]["requires"])
        checks = {"point.firstDifference": None, "point.complete": False, "point.origin": [15, 80, 8]}
        steps = self.plan(expectations={"source": "sample", "checks": checks})["scenario"]["steps"]
        self.assertEqual(checks, {s["field"]: s["expected"] for s in steps[1:]})
        self.no_submission()

    def test_invalid_or_unseen_expectations_are_rejected(self):
        for value in ({}, {"checks": {"point.complete": True}}, {"source": "test", "checks": {}},
                      {**SPEC, "source": "   "}, {**SPEC, "source": "a" * 41},
                      {**SPEC, "load": True}, {**SPEC, "checks": []}):
            self.error("INVALID_EXPECTATIONS", self.plan, expectations=value)
        for path in ("", "point", "other.field", "point.cells.1.nope", "point.cells.01.block",
                     "point.cells.-1.block", "point.cells.9", "point..block", "point.complete.abc"):
            self.error("INVALID_REFERENCE", self.plan, expectations={"source": "abc", "checks": {path: 1}})
        self.error("INVALID_REFERENCE", self.plan, expectations=SPEC, follow=["next:blocks"])
        self.error("INVALID_REFERENCE", self.plan, follow=["repeat:point", "repeat:point"])
        self.error("INVALID_REFERENCE", self.plan, follow=[])
        self.error("INVALID_ARGUMENT", self.bridge.plan_observation, expectations=SPEC)
        self.error("INVALID_ARGUMENT", self.plan, namespace="minecraft")
        self.no_submission()

    def test_mismatched_environment_summary_or_journal(self):
        self.edit("environment.json", worldSession="different")
        self.error("INVALID_OBSERVATION", self.plan)
        observation_fixture(self.root)
        self.edit("summary.json", completed=True)
        self.error("INVALID_OBSERVATION", self.plan)
        observation_fixture(self.root)
        self.edit("summary.json", results={"point": {}})
        self.error("INVALID_OBSERVATION", self.plan)
        observation_fixture(self.root)
        path = self.directory / "events.jsonl"
        events = [loads(line) for line in path.read_bytes().splitlines()]
        for index, fields in ((0, {"data": {"sha256": "wrong"}}), (1, {"data": {"mode": "fixture"}}),
                              (2, {"actor": "bob"}), (3, {"op": "fault.remove"}), (4, {"step": "blocks"}),
                              (5, {"type": "ERROR"}), (6, {"type": "PROGRESS"}), (7, {"seq": 9})):
            records = deepcopy(events)
            records[index].update(fields)
            path.write_bytes(b"".join(canonical(row) + b"\n" for row in records))
            self.error("INVALID_OBSERVATION", self.plan)
        events[6]["data"]["cells"][1]["loaded"] = 1  # True == 1 is insufficient.
        path.write_bytes(b"".join(canonical(row) + b"\n" for row in events))
        self.error("INVALID_OBSERVATION", self.plan)
        observation_fixture(self.root)
        self.edit("scenario.json", runId="different")
        self.error("INVALID_REPORT", self.plan)
        self.no_submission()

    def test_only_settled_non_loading_observations(self):
        for fields in ({"state": "INDETERMINATE", "verdict": "BLOCKED"}, {"verdict": "FAIL"},
                       {"assertions": 1}, {"firstDifference": {"pendingIntent": True}}):
            observation_fixture(self.root)
            self.edit("summary.json", **fields)
            self.error("NOT_OBSERVATION", self.plan)
        for step in ({"id": "point", "op": "world.set", "at": [8, 80, 8], "block": "minecraft:stone"},
                     {"id": "point", "op": "world.scan", "load": True, "at": [8, 80, 8], "size": [1, 1, 1]}):
            observation_fixture(self.root, steps=[step], results={"point": {}})
            self.error("NOT_OBSERVATION", self.plan)
        (self.directory / "summary.json").unlink()
        self.error("WAIT_TIMEOUT", self.plan)
        self.no_submission()

    def test_missing_current_capabilities_and_actor(self):
        self.status(capabilities=["world.set"])
        plan = self.plan()
        self.assertIsNone(plan["scenario"])
        self.assertFalse(plan["choices"])
        self.assertIn("world.scan", {entry.get("op") for entry in plan["unavailable"]})
        self.status(actors=[])
        self.assertIsNone(self.plan()["scenario"])
        self.status(capabilities=["world.scan"])
        self.error("UNSUPPORTED", self.plan, expectations=SPEC)
        self.no_submission()

    def test_live_bounds_and_budget_rechecked(self):
        for limit in ({"maxChunks": 1}, {"maxBlocks": 1}, {"ticks": 2}):
            self.status(limits={**MAX_LIMITS, **limit})
            self.error("BUDGET_EXCEEDED", self.plan)
        self.status(bounds={"min": [0, 0, 0], "max": [15, 255, 8]})
        self.error("OUT_OF_BOUNDS", self.plan)
        self.status()
        self.error("BUDGET_EXCEEDED", self.plan, expectations={
            "source": "spec", "checks": {"point.complete": "x" * 16384}})
        steps = [{"id": f"p{i}", "op": "world.chunk", "at": [8, 80, 8]} for i in range(33)]
        results = {s["id"]: {"xyz": s["at"], "loaded": True} for s in steps}
        observation_fixture(self.root, steps=steps, results=results)
        self.error("BUDGET_EXCEEDED", self.plan)
        observation_fixture(self.root, steps=steps[:32], results={s["id"]: results[s["id"]] for s in steps[:32]})
        self.error("BUDGET_EXCEEDED", self.plan, follow=[f"repeat:p{i}" for i in range(32)],
                   expectations={"source": "spec", "checks": {"p0.loaded": True}})
        self.no_submission()

    def test_corrupt_coordinates_and_cursor_even_when_journal_matches(self):
        source = self.bridge.report(OBSERVATION)["results"]
        for case in range(4):
            changed = deepcopy(source)
            if case == 0:
                changed["point"]["cells"][1]["xyz"] = [20, 80, 8]
            elif case == 1:
                changed["point"]["unloaded"] = 0
            elif case == 2:
                changed["point"]["cells"][0]["block"] = "minecraft:air"
            else:
                changed["blocks"]["nextOffset"] = 44
            observation_fixture(self.root, results=changed)
            self.error("INVALID_OBSERVATION", self.plan)

    def test_pinned_adapter_paging_and_manual_only_observation(self):
        query = {"id": "maps", "op": "gt.discover", "kind": "maps", "namespace": "sample", "limit": 1}
        page = {"kind": "maps", "items": [{"name": "sample.map"}], "offset": 0, "limit": 1, "nextOffset": 1}
        observation_fixture(self.root, steps=[query], results={"maps": page})
        plan = self.plan(follow=["next:maps"])
        expected = {**query, "id": "next-1", "offset": 1}
        self.assertEqual([expected], plan["scenario"]["steps"])
        self.assertEqual(["sample.map"], plan["observations"][0]["keys"])
        observation_fixture(self.root, steps=[{"id": "state", "op": "player.state"}],
                            results={"state": {"mode": "server_actor"}})
        plan = self.plan()
        self.assertIsNone(plan["scenario"])
        self.assertEqual("MANUAL_ONLY", plan["unavailable"][0]["code"])
        self.assertEqual("string", plan["observations"][0]["fields"]["state.mode"])
        self.no_submission()

    def test_removed_machine_field_unavailable_and_untrusted_text_never_executed(self):
        field = "sample:slots"
        status = sample_status()
        status["capabilities"].append(field)
        status["machineFields"] = {field: {"type": "number", "unit": "slots", "side": "server", "version": "1"}}
        step = {"id": "p", "op": "observe.machine", "at": [8, 80, 8], "field": field}
        result = {"xyz": step["at"], "field": field, "value": 27, "op": "fault.remove"}
        observation_fixture(self.root, steps=[step], results={"p": result}, status=status)
        plan = self.plan()
        self.assertIn({"choice": "repeat:p", "field": field, "code": "UNSUPPORTED"}, plan["unavailable"])
        self.assertIsNone(plan["scenario"])
        self.assertFalse(any(s["op"] == "fault.remove" for s in plan["choices"].values()))
        available = self.plan(archived=True, expectations={"source": "spec", "checks": {"p.value": 32}})
        self.assertIn(field, available["scenario"]["requires"])
        self.assertEqual(32, available["scenario"]["steps"][-1]["expected"])
        status["machineFields"][field]["side"] = "client"
        self.status(**status)
        self.assertIsNone(self.plan()["scenario"])
        self.no_submission()

    def test_examples_from_stopped_queue(self):
        xyz = [520, 80, 520]
        step = {"id": "read", "op": "world.scan", "at": xyz, "size": [1, 1, 1]}
        result = {"origin": xyz, "size": step["size"], "order": "YZX", "volume": 1, "unloaded": 0,
                  "complete": True, "cells": [{"xyz": xyz, "block": "minecraft:chest", "tile": True,
                                                "loaded": True}]}
        observation_fixture(self.root, steps=[step], results={"read": result})
        (self.root / "status.json").unlink()
        folder = REPO / "sdk-python/examples"
        for options, op in (([], "observe.tile"), (["--box-contract"], "assert.equal")):
            proc = subprocess.run([sys.executable, "-B", str(folder / "follow_observation.py"),
                                   OBSERVATION, "--archived", *options], capture_output=True, timeout=15,
                                  env={**os.environ, **environment(), "MTB_ROOT": str(self.root)})
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual(op, loads(proc.stdout)["scenario"]["steps"][-1]["op"])
        checks = loads((folder / "box-expectations.json").read_bytes())
        self.assertEqual(self.plan(archived=True, expectations=checks)["scenario"]["steps"],
                         loads(proc.stdout)["scenario"]["steps"])
        self.no_submission()

    def test_offline_cli_and_mcp(self):
        (self.root / "status.json").unlink()
        self.error("OFFLINE", self.plan)
        command = ["explore", "--source-task", OBSERVATION, "--archived"]
        plan = cli(self.root, *command)
        self.assertEqual(0, plan.returncode, plan.stderr)
        self.assertEqual("archive", loads(plan.stdout)["target"])
        scene = cli(self.root, *command, "--follow", "repeat:point", "--expectations", "-", "--scene-only",
                    data=canonical(SPEC))
        self.assertEqual(0, scene.returncode, scene.stderr)
        validate(loads(scene.stdout))
        mcp = call(self.bridge, "mtb_explore", {"sourceTask": OBSERVATION, "archived": True,
                                                "follow": ["repeat:point"], "expectations": SPEC})
        self.assertEqual(loads(scene.stdout)["steps"], mcp["scenario"]["steps"])
        invalid = cli(self.root, *command, "--follow", "nope")
        self.assertEqual(2, invalid.returncode)
        self.assertEqual("INVALID_REFERENCE", loads(invalid.stderr)["error"]["code"])
        self.no_submission()


if __name__ == "__main__":
    unittest.main()
