import copy
import unittest

from mtb_test_support import TASK, QueueTest, sample_status
from mtb import BridgeError, canonical, loads, scenario, validate


class ContractTest(QueueTest):
    def test_box_vector(self):
        receipt = validate(self.box, sample_status())
        self.assertEqual(TASK, receipt["taskId"])
        self.assertEqual("ab433acd24e1654858b317cbe863bba59e73cf3c14abccc55e7e2902c201e12b",
                         receipt["sha256"])
        self.assertEqual([], receipt["missingCapabilities"])
        self.assertEqual(b'{"a":1,"b":2}', canonical({"b": 2, "a": 1}))
        self.assertEqual('{"卡":"样本"}'.encode(), canonical({"卡": "样本"}))

    def test_strict_json(self):
        for body in (b"\xef\xbb\xbf{}", b"\xff", b'{"a":1,"a":2}', b'{"x":{"b":1,"b":2}}',
                     b"[NaN]", b"[-Infinity]", b"[1e309]", b'["\\ud800"]', b"{}{}"):
            with self.subTest(body=body):
                self.error("INVALID_JSON", loads, body)
        self.error("INVALID_JSON", canonical, {"x": float("nan")})
        self.assertEqual({"x": "💡"}, loads(b'{"x":"\\ud83d\\udca1"}'))

    def test_depth_and_size(self):
        value = "observation"
        for _ in range(33):
            value = [value]
        for extra in (value, {1: "not a string"}, {"é" * 257: 1}, [0] * 262145, 2**63,
                      (1, 2, 3), float("inf"), 1e-310):
            self.box["steps"][-1]["expected"] = extra
            self.error("INVALID_JSON", validate, self.box)
        self.box["steps"][-1]["expected"] = "x" * (8 * 1024 * 1024)
        self.error("TOO_LARGE", validate, self.box)

    def test_invalid_fields(self):
        for path, replacement in (
            (["runId"], "../a"), (["requestId"], "AUX"), (["worldSession"], "lPt9"),
            (["runId"], "1" * 65), (["actor", "permissions"], ["op"]), (["actor", "kind"], "admin"),
            (["steps"], []), (["steps"], self.box["steps"] * 130), (["requires"], ["a", "a"]),
            (["steps", 0, "count"], True), (["steps", 0, "at"], [1, 2, 3.0]),
            (["steps", 0, "item"], "stone"), (["steps", 0, "at"], [1, 2, 3, 4]),
            (["steps", 0, "execute"], "no"), (["steps", 0, "id"], "read"), (["steps", 0, "op"], "admin"),
            (["steps", 1, "from"], "bob"), (["steps", 1, "to"], "read.box"),
            (["steps", 2, "targets"], ["move.box"]), (["steps", 2, "targets"], []),
            (["steps", 2, "targets"], ["alice"] * 33), (["steps", 3, "field"], "check.count"),
            (["steps", 3, "field"], "read..counts"), (["steps", 3, "field"], "read."),
            (["limits", "ticks"], 72001), (["limits", "maxChunks"], 0), (["limits", "seconds"], 4.5),
        ):
            with self.subTest(path=path):
                data = copy.deepcopy(self.box)
                obj = data
                for field in path[:-1]:
                    obj = obj[field]
                obj[path[-1]] = replacement
                with self.assertRaises(BridgeError):
                    validate(data)

    def test_actor_policy_and_references(self):
        self.error("PERMISSION_DENIED", validate, self.box, sample_status(writes=False))
        self.box["actors"] = [{"id": "observer", "kind": "server_actor"}]
        self.box["steps"][1] = {
            "id": "race", "op": "player.race", "from": "prepare.box",
            "item": "minecraft:stone", "contenders": ["observer", "alice"],
        }
        validate(self.box, sample_status())
        self.box["steps"][1]["contenders"] = ["alice", "alice"]
        self.error("INVALID_SCENARIO", validate, self.box)
        self.box["actors"].append(self.box["actor"])
        self.error("INVALID_SCENARIO", validate, self.box)

    def test_machine_field_capability(self):
        field = "sample:slots"
        self.box["steps"] = [
            {"id": "p", "op": "observe.machine", "at": [8, 80, 8], "field": field},
            {"id": "w", "op": "wait.machine", "at": [8, 80, 8], "field": field, "expected": 27, "ticks": 5},
        ]
        self.box["requires"] = []
        status = sample_status()
        self.assertEqual([field], validate(self.box, status)["missingCapabilities"])
        self.error("UNSUPPORTED", validate, self.box, status, strict_capabilities=True)
        self.box["requires"] = [field]
        status["capabilities"].append(field)
        status["machineFields"] = {field: {"type": "number", "unit": "slots", "version": "1", "side": "server"}}
        validate(self.box, status, strict_capabilities=True)
        self.status(**status)
        plan = self.bridge.plan_observation()
        self.assertEqual(status["machineFields"], plan["machineFields"])
        self.assertNotIn(field, [item.get("op") for item in plan["unavailable"]])
        self.assertNotIn(field, [item["op"] for item in plan["operations"]])

    def test_participant_permissions(self):
        self.box["actors"] = [{"id": "observer", "kind": "server_actor"}]
        for op in ("player.disconnect", "player.reconnect", "player.sneak"):
            step = {"id": "act", "op": op, "actor": "observer"}
            if op == "player.sneak":
                step["enabled"] = True
            denied = self.error("PERMISSION_DENIED", validate, {**self.box, "steps": [step]}, sample_status())
            self.assertEqual("observer", denied["actor"])
        self.box["steps"][1]["from"] = "observer"
        self.error("PERMISSION_DENIED", validate, self.box, sample_status())
        self.box["steps"][1].update({"from": "prepare.box", "to": "observer"})
        self.error("PERMISSION_DENIED", validate, self.box, sample_status())
        self.box["steps"] = [
            {"id": "delay", "op": "wait.ticks", "ticks": 2},
            {"id": "view", "op": "player.state", "actor": "observer"},
            {"id": "assert", "op": "assert.equal", "field": "view.connected", "expected": True},
        ]
        validate(self.box, sample_status(writes=False))
        self.box["steps"] = [{"id": "view", "op": "world.scan", "load": True,
                             "at": [0, 0, 0], "size": [1, 1, 1]}]
        self.error("PERMISSION_DENIED", validate, self.box, sample_status(writes=False))

    def test_capture_parameters(self):
        step = {"id": "frame", "op": "client.capture"}
        for options in ({}, {"gui": True}, {"gui": False, "thirdPerson": 0, "fov": 30},
                        {"thirdPerson": 1}, {"thirdPerson": 2, "fov": 110}):
            self.box["steps"] = [{**step, **options}]
            validate(self.box)
        for options in ({"gui": 1}, {"gui": True, "thirdPerson": 0}, {"gui": True, "fov": 70},
                        {"thirdPerson": False}, {"thirdPerson": 3}, {"thirdPerson": -1},
                        {"thirdPerson": 1.0}, {"fov": 29}, {"fov": 111}, {"fov": "70"},
                        {"path": "anything"}):
            self.box["steps"] = [{**step, **options}]
            self.error("INVALID_SCENARIO", validate, self.box)

    def test_blueprint_reference(self):
        plan = {"size": [2, 1, 1], "palette": [{"block": "minecraft:stone", "meta": 0}],
                "runs": [[0, 0, 0, 1, 0]]}
        base = {"id": "a", "op": "blueprint.capture", "at": [0, 0, 0], "plan": plan}
        scan = {"id": "b", "op": "blueprint.verify", "at": [0, 0, 0], "source": "a", "baseline": "a"}
        self.box["steps"] = [base, scan]
        validate(self.box)
        self.box["steps"].reverse()
        self.error("INVALID_SCENARIO", validate, self.box)

    def test_transformed_footprint_and_materials(self):
        plan = {"size": [4, 1, 2], "palette": [{"block": "minecraft:stone", "meta": 0}],
                "runs": [[0, 0, 0, 1, 0]]}
        base = {"id": "a", "op": "blueprint.capture", "at": [4, 80, 4], "plan": plan,
                "rotation": 90, "anchor": [2, 0, 1], "mirror": "z"}
        scan = {"id": "b", "op": "blueprint.verify", "at": [4, 80, 4], "source": "a", "baseline": "a"}
        self.box["steps"] = [base, scan]
        validate(self.box, sample_status())
        self.box["limits"]["maxBlocks"] = 15
        self.error("BUDGET_EXCEEDED", validate, self.box)
        self.box["limits"]["maxBlocks"] = 16
        scan["at"] = [5, 80, 4]
        self.error("INVALID_BLUEPRINT", validate, self.box)
        scan["at"] = base["at"]
        plan["runs"].append([0, 0, 0, 1, 0])
        self.error("INVALID_BLUEPRINT", validate, self.box)
        plan["runs"].pop()
        scoped = sample_status(bounds={"min": [4, 60, 4], "max": [16, 90, 16]})
        self.error("OUT_OF_BOUNDS", validate, self.box, scoped)

    def test_coordinates_and_chunk_budget(self):
        scan = {"id": "read", "op": "world.scan", "at": [-1, 80, -1], "size": [2, 1, 2]}
        self.box["steps"] = [scan]
        self.error("BUDGET_EXCEEDED", validate, self.box)
        self.box["limits"]["maxChunks"] = 4
        validate(self.box, sample_status())
        scan["size"] = [1, 177, 1]
        details = self.error("OUT_OF_BOUNDS", validate, self.box, sample_status())
        self.assertEqual([-1, 256, -1], details["xyz"])
        scan["size"] = [0, 2, 1]
        self.error("INVALID_SCENARIO", validate, self.box)
        self.box["steps"] = [{"id": "p", "op": "world.reachable", "at": [1, 30, 2], "end": [1, -1, 2]}]
        self.error("OUT_OF_BOUNDS", validate, self.box, sample_status())

    def test_builder_never_keeps_mutable_steps(self):
        steps = [{"id": "p", "op": "world.get", "at": [8, 80, 8]}]
        request = scenario("test-01", "one", "two", steps, limits={"ticks": 80})
        steps[0]["at"][0] = 45
        self.assertEqual(8, request["steps"][0]["at"][0])
        self.assertEqual(80, request["limits"]["ticks"])


if __name__ == "__main__":
    unittest.main()
