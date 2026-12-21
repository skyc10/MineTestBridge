"""Synthetic fixtures to verify the live port audit fails closed, never game evidence."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from live import FACES, ROOT, check_ports
from expect_ports import audit, validate_plan
from mtb import BridgeError, canonical, loads
from mtb.protocol import digest


def fixtures():
    results = {}
    for i, key in enumerate(("furnace", "bus", "tank", "power")):
        inventory = {"size": 5 if key == "bus" else 0}
        energy = {"unit": "EU", "stored": 0, "capacity": 0,
                  "inputVoltage": 2048 if key == "power" else 0, "outputVoltage": 0}
        identity = {"tick": 100, "source": "gregtech.tile", "xyz": [100 + i % 2 * 4, 120, 100 + i // 2 * 4],
                    "block": "gregtech:gt.blockmachines", "meta": 1, "metaTileId": i, "name": key, "facing": "EAST"}
        before = dict(identity, inventory=inventory, energy=energy, progress={"active": False}, fluids={})
        results[key + "Before"] = before
        results[key + "After"] = deepcopy(before)
        sample = dict(identity, energy=dict(energy, outputDeclared=False, inputDeclared=key in ("power", "furnace")),
                      sides={}, backFacing="WEST", transfer="NOT_TESTED")
        results[key] = sample
        if key == "furnace":
            sample["mainFacing"] = "WEST"
        if key in ("tank", "bus"):
            sample["itemRules"] = {"insertFaces": ["EAST"], "extractFaces": ["EAST"]}
        for side, offset in FACES.items():
            reverse = next(s for s, d in FACES.items() if d == tuple(-v for v in offset))
            slots = [0, 1, 2, 3] if key == "bus" else []
            tanks = [{"index": 0, "capacity": 16000, "empty": True}] if key == "tank" else []
            accepts = (key == "power" and side == "EAST") or (key == "furnace" and side != "WEST")
            fluid_direction = key != "furnace" or side != "WEST"
            sample["sides"][side] = {
                "offset": list(offset), "opposite": reverse, "covered": False,
                "energy": {"input": accepts, "output": False, "cachedInput": accepts, "cachedOutput": False},
                "items": {"slots": slots, "inventorySize": inventory["size"], "count": len(slots), "truncated": False},
                "fluids": {"inputDeclared": fluid_direction, "outputDeclared": fluid_direction,
                           "visible": {"unit": "mB", "side": side, "size": len(tanks),
                                       "tanks": tanks, "truncated": False}}}
    return results


class PortAudit(unittest.TestCase):
    def test_idle(self):
        results = fixtures()
        self.assertEqual(check_ports(results), {"inspectedFaces": 24, "cacheDifferences": [], "transfer": "NOT_TESTED"})
        results["power"]["sides"]["EAST"]["energy"]["cachedInput"] = False
        difference, = check_ports(results)["cacheDifferences"]
        self.assertEqual(difference["side"], "EAST")
        self.assertEqual(difference["xyz"], results["power"]["xyz"])

    def test_wrong_port(self):
        for device, side, field, key, wrong in (
            ("power", "EAST", "energy", "input", False),
            ("power", "WEST", "energy", "input", True),
            ("power", "WEST", "energy", "cachedInput", None),
            ("furnace", "WEST", "energy", "input", True),
            ("bus", "NORTH", "items", "slots", [0, 1, 2, 4]),
            ("bus", "DOWN", "items", "slots", [-1, 1, 2, 3]),
            ("bus", "UP", "items", "slots", [0, 0, 2, 3]),
            ("tank", "NORTH", "fluids", "inputDeclared", False),
            ("furnace", "WEST", "fluids", "outputDeclared", True),
            ("tank", "SOUTH", "fluids", "visible", {"side": "DOWN", "truncated": False}),
        ):
            results = fixtures()
            results[device]["sides"][side][field][key] = wrong
            with self.subTest(device=device, side=side), self.assertRaises(RuntimeError):
                check_ports(results)

    def test_wrong_identity(self):
        for field, wrong in (("xyz", [104, 120, 100]), ("backFacing", "EAST")):
            results = fixtures()
            results["power"][field] = wrong
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                check_ports(results)

    def test_changed_during_read(self):
        for key in ("energy", "inventory", "fluids", "progress"):
            results = fixtures()
            results["busAfter"][key]["changed"] = True
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                check_ports(results)

    def test_incomplete(self):
        results = fixtures()
        del results["bus"]["sides"]["DOWN"]
        with self.assertRaises(RuntimeError):
            check_ports(results)
        results = fixtures()
        results["power"]["transfer"] = "PASS"
        with self.assertRaises(RuntimeError):
            check_ports(results)


class ArchivedPortAudit(unittest.TestCase):
    task = "offline.ports"

    def setUp(self):
        (ROOT / "build").mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=ROOT / "build")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "runs" / self.task
        self.run.mkdir(parents=True)
        # A synthetic archive for the SDK reader. These fixtures never assert that a game ran.
        identity = dict(protocol="1.0", runId="offline", requestId="ports", worldSession="example-session")
        self.env = dict(identity, side="dedicated_server", mode="real_ticks", mods={"gregtech": "5.09.54.279"},
                        adapters={"gt": "0.2.1"})
        steps = [{"id": "probe_E", "op": "gt.ports", "at": [104, 120, 104]},
                 {"id": "in2", "op": "gt.ports", "at": [104, 120, 100]},
                 {"id": "port-3", "op": "gt.ports", "at": [100, 120, 104]}]
        self.scene = dict(identity, actor={"id": "alice", "kind": "server_actor"}, steps=steps,
                          limits={"ticks": 100, "seconds": 30, "maxBlocks": 3, "maxChunks": 1})
        synthetic = fixtures()
        values = {"probe_E": synthetic["power"], "in2": synthetic["bus"], "port-3": synthetic["tank"]}
        self.report = dict(identity, mode="real_ticks", state="FINISHED", verdict="OBSERVED", assertions=0,
                           taskId=self.task, results=values, sha256=digest(canonical(self.scene)))
        self.events = [dict(identity, type="CONFIRMED", op="gt.ports", step=key, data=sample, tick=100, seq=i)
                       for i, (key, sample) in enumerate(values.items(), start=1)]
        self.plan = {
            "动力仓(1)": {"step": "probe_E", "at": [104, 120, 104],
                       "expect": {"facing": "EAST", "energy.inputVoltage": 2048, "energy.stored": 0,
                                  "sides.EAST.energy.input": True, "sides.EAST.energy.output": False,
                                  "sides.EAST.items.slots": []}},
            "item/2": {"step": "in2", "at": [104, 120, 100],
                       "expect": {"itemRules.insertFaces": ["EAST"], "sides.DOWN.items.slots": [0, 1, 2, 3]}},
            "fluid.test": {"step": "port-3", "at": [100, 120, 104],
                           "expect": {"sides.UP.fluids.inputDeclared": True,
                                      "sides.UP.fluids.visible.tanks.0.capacity": 16000,
                                      "sides.UP.fluids.visible.tanks.0.empty": True}}}

    def write(self):
        for key, value in (("scenario", self.scene), ("environment", self.env), ("summary", self.report)):
            (self.run / (key + ".json")).write_bytes(canonical(value))
        (self.run / "events.jsonl").write_bytes(b"".join(canonical(e) + b"\n" for e in self.events))

    def cli(self, expected_exit):
        self.write()
        path = self.root / "expect.json"
        path.write_bytes(canonical(self.plan))
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "tests/gt/expect_ports.py"),
                               "--root", str(self.root), "--task", self.task, "--expect", str(path)],
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, expected_exit, proc.stderr or proc.stdout)
        self.assertEqual((self.run / "summary.json").read_bytes(), canonical(self.report))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["expect.json", "runs"])
        return loads(proc.stdout)

    def test_cli_separate_outcomes(self):
        result = self.cli(0)
        self.assertEqual(result["status"], "MATCH")
        self.assertEqual(result["sourceVerdict"], "OBSERVED")
        self.assertEqual(result["transfer"], "NOT_TESTED")
        self.assertEqual(set(result["roles"]), set(self.plan))
        self.plan["动力仓(1)"]["expect"]["sides.EAST.energy.input"] = False
        self.plan["item/2"]["at"] = [103, 120, 100]
        result = self.cli(1)
        self.assertEqual(result["status"], "MISMATCH")
        self.assertIs(result["roles"]["动力仓(1)"]["checks"]["sides.EAST.energy.input"]["actual"], True)
        self.assertEqual(result["roles"]["item/2"]["xyz"], [104, 120, 100])
        self.assertEqual(result["roles"]["item/2"]["reason"], "WRONG_POSITION")
        self.events.pop()
        self.assertEqual(self.cli(2)["error"]["code"], "INVALID_REPORT")

    def test_archive_version_is_visible_and_not_live(self):
        from live import gt_environment
        self.assertTrue(gt_environment(self.env))
        self.env["adapters"]["gt"] = "0.2.0"
        self.assertFalse(gt_environment(self.env))
        self.assertEqual(self.cli(0)["gtAdapterVersion"], "0.2.0")
        self.env["mods"]["minetestbridge"] = "0.2.1"
        self.assertEqual(self.cli(2)["error"]["code"], "INVALID_REPORT")
        self.env["adapters"]["gt"] = "0.1.0"
        self.env["mods"]["minetestbridge"] = "0.1.0"
        self.assertEqual(self.cli(2)["error"]["code"], "INVALID_REPORT")

    def test_unknown_is_not_empty(self):
        power, bus, tank = self.report["results"].values()
        power["energy"]["stored"] = False
        power["facing"] = "UNKNOWN"
        power["sides"]["EAST"]["energy"]["unavailable"] = {"output": "NO_DATA"}
        del power["sides"]["EAST"]["energy"]["output"]
        bus["sides"]["DOWN"]["items"]["truncated"] = True
        tank["sides"]["UP"]["fluids"]["visible"]["tanks"][0] = {"index": 0, "unavailable": True}
        self.write()
        result = audit(self.root, self.task, canonical(self.plan))
        self.assertEqual(result["status"], "UNAVAILABLE")
        checks = result["roles"]["动力仓(1)"]["checks"]
        self.assertEqual(checks["energy.stored"]["status"], "UNAVAILABLE")
        self.assertEqual(checks["facing"]["status"], "UNAVAILABLE")
        self.assertEqual(checks["sides.EAST.energy.output"]["reason"], "NO_DATA")
        self.assertEqual(checks["sides.EAST.energy.input"]["status"], "MATCH")
        self.assertEqual(result["roles"]["item/2"]["checks"]["sides.DOWN.items.slots"]["reason"], "INCOMPLETE_LIST")
        self.assertEqual(result["roles"]["fluid.test"]["status"], "UNAVAILABLE")

    def test_units_and_zero_amount(self):
        power, bus, tank = self.report["results"].values()
        view = tank["sides"]["UP"]["fluids"]["visible"]
        record = view["tanks"][0]
        record.update(empty=False, fluid={"unit": "mB", "amount": 0, "fluid": "water"})
        prefix = "sides.UP.fluids.visible.tanks.0."
        self.plan["fluid.test"]["expect"] = {prefix + "fluid.fluid": "water", prefix + "fluid.amount": 0,
                                             prefix + "empty": False}
        self.write()
        self.assertEqual(audit(self.root, self.task, canonical(self.plan))["status"], "MATCH")
        power["energy"]["unit"] = "FE"
        bus["sides"]["DOWN"]["offset"] = [0, 1, 0]
        record["fluid"]["unit"] = "L"
        self.write()
        result = audit(self.root, self.task, canonical(self.plan))
        self.assertTrue(all(row["status"] == "UNAVAILABLE" for row in result["roles"].values()))

    def test_no_matching_step_and_blocked_run(self):
        self.plan["item/2"]["step"] = "missing"
        self.write()
        result = audit(self.root, self.task, canonical(self.plan))
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["roles"]["item/2"]["reason"], "NO_PORT_STEP")
        self.report.update(verdict="BLOCKED", firstDifference={"code": "GT_NOT_MACHINE", "xyz": [108, 120, 108]})
        self.write()
        result = audit(self.root, self.task, canonical(self.plan))
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["firstDifference"], self.report["firstDifference"])

    def test_example_references_only_recorded_ports(self):
        plan = loads((ROOT / "tests/gt/ports-expected.json").read_bytes())
        validate_plan(plan)
        scene = loads((ROOT / "scenarios/gt/ports.json").read_bytes())
        self.assertEqual({row["step"]: row["at"] for row in plan.values()},
                         {step["id"]: step["at"] for step in scene["steps"] if step["op"] == "gt.ports"})

    def test_reject_absent_or_invalid_expectations(self):
        for fields in ({}, {"energy.inputVoltage": True}, {"sides.EAST.energy.input": 1}, {"facing": "UNKNOWN"},
                       {"transfer": "NOT_TESTED"}, {"energy.inputDeclared": None}, {"itemRules.insertFaces": ["BAD"]}):
            self.plan["item/2"]["expect"] = fields
            with self.subTest(fields=fields), self.assertRaises(BridgeError) as caught:
                audit(self.root, self.task, canonical(self.plan))
            self.assertEqual(caught.exception.code, "INVALID_EXPECTATION")
        for raw in (b"{}", b'{"a":1,"a":2}'):
            with self.assertRaises(BridgeError):
                audit(self.root, self.task, raw)

    def test_crossed_evidence(self):
        for record, field, wrong in ((self.report, "sha256", "0" * 64), (self.env, "worldSession", "different"),
                                     (self.env, "mods", {}), (self.events[0], "data", {}),
                                     (self.events[0], "tick", 99), (self.events[1], "step", "probe_E")):
            original = record[field]
            record[field] = wrong
            self.write()
            with self.subTest(field=field), self.assertRaises(BridgeError):
                audit(self.root, self.task, canonical(self.plan))
            record[field] = original


if __name__ == "__main__":
    unittest.main()
