"""Synthetic fixtures to verify the live port audit fails closed, never game evidence."""
from copy import deepcopy
import unittest

from live import FACES, check_ports


def fixtures():
    results = {}
    for i, key in enumerate(("furnace", "bus", "tank", "power")):
        inventory = {"size": 5 if key == "bus" else 0}
        energy = {"stored": 0, "capacity": 0, "inputVoltage": 0, "outputVoltage": 0}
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
            tanks = [{"capacity": 16000, "empty": True}] if key == "tank" else []
            accepts = (key == "power" and side == "EAST") or (key == "furnace" and side != "WEST")
            fluid_direction = key != "furnace" or side != "WEST"
            sample["sides"][side] = {
                "offset": list(offset), "opposite": reverse, "covered": False,
                "energy": {"input": accepts, "output": False, "cachedInput": accepts, "cachedOutput": False},
                "items": {"slots": slots, "inventorySize": inventory["size"], "count": len(slots), "truncated": False},
                "fluids": {"inputDeclared": fluid_direction, "outputDeclared": fluid_direction,
                           "visible": {"side": side, "size": len(tanks), "tanks": tanks, "truncated": False}}}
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


if __name__ == "__main__":
    unittest.main()
