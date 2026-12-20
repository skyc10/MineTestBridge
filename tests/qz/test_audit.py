"""Check that equal grand totals cannot hide swapped materials or an unrelated shortage."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qz_audit", ROOT / "scenarios/qz/audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "png": {"solid": 4, "preserve": 3, "kinds": 2, "materials": [
                {"block": "minecraft:wool", "meta": 3, "count": 2},
                {"block": "minecraft:wool", "meta": 4, "count": 2}]},
            "stock": {"server": {"fixture": {"issued": 3, "before": [0, 0], "counts": [1, 2]}}},
            "supply": {"client": {"actualMoved": 3, "code": "PARTIAL"},
                       "server": {"moved": 3, "before": [1, 2], "after": [0, 0]}},
            "scan": {"materials": {"minecraft:wool@3": 2, "minecraft:wool@4": 2},
                     "observedMaterials": {"minecraft:wool@3": 1, "minecraft:wool@4": 2,
                                           "minecraft:air@0": 3, "minecraft:stone@0": 1},
                     "missing": 1, "firstDifference": {"kind": "missing", "expected": "minecraft:wool@3",
                                                        "xyz": [25, 82, 16], "local": [1, 2, 0]}},
            "job": {"client": {"mode": "SURVIVAL", "state": "COMPLETE_WITH_ERRORS",
                               "usageComplete": True, "itemsUsed": 3, "placed": 3, "missing": 1, "already": 3,
                               "materialUsage": [
                                   {"item": "minecraft:wool", "meta": 3, "used": 1, "returned": 0, "uncertain": 0},
                                   {"item": "minecraft:wool", "meta": 4, "used": 2, "returned": 0, "uncertain": 0}],
                               "issues": [{"count": 1, "status": "NEEDED", "item": "minecraft:wool",
                                           "xyz": [25, 82, 16], "local": [1, 2, 0]}]}}
        }

    def test_correct_shortage(self):
        audit.materials(self.payload, 1)

    def test_material_identity(self):
        first, second = self.payload["job"]["client"]["materialUsage"]
        first["used"], second["used"] = 2, 1
        with self.assertRaisesRegex(ValueError, "consumption"):
            audit.materials(self.payload, 1)

    def test_world_mix(self):
        self.payload["scan"]["observedMaterials"]["minecraft:wool@4"] = 1
        with self.assertRaisesRegex(ValueError, "Observed"):
            audit.materials(self.payload, 1)

    def test_missing_coordinate(self):
        self.payload["job"]["client"]["issues"][0]["xyz"][0] += 1
        with self.assertRaisesRegex(ValueError, "locations"):
            audit.materials(self.payload, 1)

    def test_backpack(self):
        self.payload["supply"]["server"]["after"][1] = 1
        with self.assertRaisesRegex(ValueError, "Inventory"):
            audit.materials(self.payload, 1)

    def test_batch_totals(self):
        run = self.payload
        run["job"]["instance"] = "same"
        for batch, suffix, values in ((1, "1", [1, 0]), (2, "", [0, 2])):
            left = 2 if batch == 1 else 0
            run["stock" + suffix] = {
                "instance": "same", "server": {"fixture": {
                    "batch": batch, "before": [0, 0], "counts": values, "issued": sum(values),
                    "remaining": left, "totalIssued": 3 - left}}}
            run["supply" + suffix] = {
                "instance": "same", "client": {"actualMoved": sum(values), "code": "PARTIAL"},
                "server": {"batch": batch, "reconciled": True, "before": values, "after": [0, 0],
                           "moved": sum(values), "totalMoved": 3 - left, "remaining": left}}
        audit.materials(run, 1)
        run["supply1"]["server"]["totalMoved"] = 2
        with self.assertRaisesRegex(ValueError, "Batch totals"):
            audit.materials(run, 1)

    def test_exact_slot_deposits(self):
        run = self.payload
        slots = [{"slot": 35, "item": "minecraft:wool", "meta": 3, "count": 1},
                 {"slot": 34, "item": "minecraft:wool", "meta": 4, "count": 2}]
        run["stock"]["server"]["fixture"]["issuedSlots"] = slots
        run["supply"]["client"].update(method="fillMaterial", deposits=[dict(v) for v in slots], code="OK")
        audit.materials(run, 1)
        run["supply"]["client"]["deposits"][1]["slot"] = 33
        with self.assertRaisesRegex(ValueError, "slot transfers"):
            audit.materials(run, 1)


if __name__ == "__main__":
    unittest.main()
