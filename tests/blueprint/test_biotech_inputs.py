"""V1 fixture handoff checks. Runs offline and never creates, reads or writes a game instance."""
from __future__ import annotations

from collections import Counter
import csv
import hashlib
import io
from itertools import product
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "adapters/blueprint"))

import biotech_inputs as handoff
import mtb_blueprint as bp
from mtb import canonical, validate

FIXTURES = Path(os.environ.get("MTB_FIXTURES", handoff.DEFAULT_FIXTURES))


class IntegrityTests(unittest.TestCase):
    def test_requires_frozen_digest_manifest_before_reading_any_models(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            (path / "hashes.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected v1 digest"):
                handoff.inputs(path, [2, 20, 2])

    def test_refuses_output_inside_snapshot(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            target = path / "derived"
            with self.assertRaisesRegex(ValueError, "inside frozen fixtures"):
                handoff.export(path, target, [4, 20, 4], "west")
            self.assertFalse(target.exists())


@unittest.skipUnless((FIXTURES / "T02/roles.csv").is_file(), "private v1 inputs absent")
class HandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roles, cls.plan = handoff.inputs(FIXTURES, [800, 72, 800])

    def test_every_combined_part_and_derived_identity(self):
        parts = self.roles["parts"]
        self.assertEqual(len(parts), 12)
        self.assertEqual(sum(p["checked"] for p in parts), 11204)
        self.assertEqual(sum(p["solid"] for p in parts), 4577)
        self.assertNotIn("sourceSha256", self.plan)
        self.assertEqual(self.roles["derivedPlanSha256"], hashlib.sha256(canonical(self.plan)).hexdigest())
        self.assertEqual(self.roles["verification"], "offline_geometry_only")
        self.assertEqual(self.roles["roleCounts"], {
            "FRAME": 34, "GLASS": 9, "STEM": 4, "CONTROLLER": 1, "INPUT": 1, "LEAF": 1,
            "OUTPUT": 1, "ENERGY": 1, "MAINTENANCE": 1, "AIR": 72,
        })

    def test_only_125_cells_constrained_to_air(self):
        original = dict(bp.cells(bp.fixture(FIXTURES, "T00")))
        derived = dict(bp.cells(self.plan))
        removed = 0
        for xyz in product(range(65), range(34), range(37)):
            x, y, z = xyz
            if 5 <= x < 10 and 1 <= y < 6 and 20 <= z < 25:
                self.assertEqual(derived[xyz], {"block": "minecraft:air", "meta": 0})
                removed += int(xyz in original)
            else:
                self.assertEqual(original.get(xyz), derived.get(xyz))
        self.assertEqual(removed, 53)
        info = bp.validate_plan(self.plan)
        self.assertEqual((info["solid"], info["explicitAir"], info["preserve"]), (6770, 125, 74875))

    def test_role_world_points_reconcile_with_csv_for_all_facings(self):
        with (FIXTURES / "T02/roles.csv").open("r", encoding="utf-8-sig", newline="") as stream:
            given = {(int(r["x"]), int(r["y"]), int(r["z"])): r for r in csv.DictReader(stream)}
        self.assertEqual(len(given), 125)
        expected_origins = {
            "south": [798, 72, 796], "west": [800, 72, 798],
            "north": [798, 72, 800], "east": [796, 72, 798],
        }
        for face, view in self.roles["views"].items():
            with self.subTest(face=face):
                self.assertEqual(view["bay"]["origin"], expected_origins[face])
                self.assertEqual(len(view["cells"]), 125)
                self.assertEqual(len({tuple(c["world"]) for c in view["cells"]}), 125)
                k = next(c for c in view["cells"] if c["symbol"] == "K")
                self.assertEqual(k["t02Local"], [2, 0, 4])
                self.assertEqual(k["t00Local"], [7, 1, 24])
                self.assertEqual(k["world"], [800, 72, 800])
                for cell in view["cells"]:
                    row = given[tuple(cell["t02Local"])]
                    self.assertEqual((cell["symbol"], cell["role"]), (row["symbol"], row["role"]))
                    self.assertEqual(cell["mustBeAir"], row["must_be_air"] == "1")
                    expected = [n + int(row[f"{face}_d{axis}"]) for n, axis in zip((800, 72, 800), "xyz")]
                    self.assertEqual(cell["world"], expected)

    def test_rejects_malformed_coordinate_table_even_without_file_digest(self):
        original = (FIXTURES / "T02/roles.csv").read_bytes()
        model = json.loads((FIXTURES / "T02/model.json").read_text("utf-8-sig"))
        with self.assertRaisesRegex(ValueError, "delta mismatch"):
            handoff._rows(original.replace(b",-2,0,-4,", b",-1,0,-4,", 1), model)
        with self.assertRaisesRegex(ValueError, "role mismatch"):
            handoff._rows(original.replace(b",F,FRAME,", b",G,GLASS,", 1), model)
        with self.assertRaisesRegex(ValueError, "missing T02 positions"):
            handoff._rows(b"\n".join(original.splitlines()[:-1]), model)

    def test_bay_preflight_precedes_every_build(self):
        for face, view in self.roles["views"].items():
            for mode in ("preflight", "build", "verify"):
                with self.subTest(face=face, mode=mode):
                    scene = handoff.scenario(view, self.plan, mode, session="demo", run_id="b3-b5", actor="alice")
                    self.assertEqual(validate(scene)["missingCapabilities"], [])
                    steps = {step["id"]: step for step in scene["steps"]}
                    writes = [i for i, step in enumerate(scene["steps"]) if step["op"] not in (
                        "blueprint.verify", "world.clearance", "world.get", "assert.equal", "wait.ticks")]
                    if mode == "build":
                        self.assertEqual(writes, [6])
                        self.assertEqual(steps["build"]["op"], "blueprint.build")
                        self.assertEqual(steps["build"]["anchor"], [7, 1, 24])
                        self.assertEqual(steps["build"]["at"], [800, 72, 800])
                        self.assertEqual(steps["build"]["rotation"], view["rotation"])
                        self.assertEqual(steps["build"]["plan"], self.plan)
                    else:
                        self.assertEqual(writes, [])
                    if mode != "verify":
                        self.assertEqual(steps["space"]["anchor"], [2, 0, 4])
                        self.assertEqual(bp.validate_plan(steps["space"]["plan"])["explicitAir"], 125)
                        self.assertEqual(steps["spaceCheck"]["expected"], 0)
                        self.assertEqual(steps["emptyBefore"]["at"], view["bay"]["origin"])
                    if mode != "preflight":
                        self.assertEqual(steps["scan"]["clearance"], True)
                        self.assertEqual(steps["emptyAfter"]["at"], view["bay"]["origin"])
                        self.assertEqual(steps["emptyAfterCheck"]["expected"], 0)

    def test_output_hashes_frozen_and_repeat_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as work:
            destination = Path(work) / "bundle"
            manifest = handoff.export(FIXTURES, destination, [800, 72, 800], "west")
            self.assertEqual(manifest["execution"], "NOT_RUN")
            self.assertEqual(manifest["bench"]["entry"], [788, 71, 830])
            self.assertEqual(manifest["bench"]["origin"], [788, 71, 793])
            self.assertEqual(len(manifest["files"]), 9)
            self.assertEqual(json.loads((destination / "manifest.json").read_bytes()), manifest)
            self.assertEqual(manifest["files"]["B5-plan.json"], self.roles["derivedPlanSha256"])
            for filename, digest in manifest["files"].items():
                self.assertEqual(hashlib.sha256((destination / filename).read_bytes()).hexdigest(), digest)
            rows = list(csv.DictReader(io.StringIO((destination / "roles.csv").read_text("utf-8"))))
            self.assertEqual(Counter(row["facing"] for row in rows), dict.fromkeys(handoff.ROTATION, 125))
            with self.assertRaises(FileExistsError):
                handoff.export(FIXTURES, destination, [1, 64, 1], "south")
            self.assertEqual(json.loads((destination / "manifest.json").read_bytes()), manifest)


if __name__ == "__main__":
    unittest.main()
