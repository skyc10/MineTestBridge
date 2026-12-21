"""Offline blueprint contract checks. Real server tests are launched separately."""
from __future__ import annotations

import csv
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "adapters/blueprint"))
sys.path.insert(0, str(ROOT / "sdk-python"))
import mtb_blueprint as bp

FIXTURES = Path(os.environ.get("MTB_FIXTURES", ROOT / "private/MTB-v1/fixtures"))
GSON = Path(os.environ.get("MTB_GSON", ROOT / ".local/deps/gson-2.2.4.jar"))
SDK_CONTRACT = ROOT / "protocol/actions.json"
SAMPLE = {
    "size": [3, 2, 4],
    "palette": [{"block": "minecraft:stone", "meta": 0}, {"block": "minecraft:air", "meta": 0}],
    "runs": [[0, 0, 1, 2, 0], [1, 1, 0, 2, 1], [1, 3, 2, 1, 0]]
}


def vector(plan, code: str) -> dict:
    vectors = []
    for rotation in (0, 90, 180, 270):
        for mirror in ("none", "x", "z"):
            # Exercise negative chunk coordinates, arbitrary local anchors and anchored Y translation.
            anchor = None if mirror == "none" else [s // 2 for s in plan["size"]]
            p = bp.Placement(plan["size"], [-33, 47, 21], rotation=rotation, mirror=mirror, anchor=anchor)
            digest = hashlib.sha256()
            for y, z, x, n, material in plan["runs"]:
                for xx in range(x, x + n):
                    digest.update(struct.pack(">4i", *p.world([xx, y, z]), material))
            vectors.append({**p.fields(), "size": p.size, "origin": p.origin,
                            "chunks": p.chunks, "digest": digest.hexdigest()})
    return {"id": code, "plan": plan, "placements": vectors,
            "count": sum(row[3] for row in plan["runs"])}


class GeometryTests(unittest.TestCase):
    def test_explicit_air_is_not_a_hole(self):
        summary = bp.validate_plan(SAMPLE)
        self.assertEqual((summary["solid"], summary["explicitAir"], summary["preserve"]), (3, 2, 19))
        self.assertEqual(summary["materials"], {"minecraft:stone@0": 3})
        self.assertEqual(len(list(bp.cells(SAMPLE))), 5)

    def test_rejects_bad_input(self):
        for bad in [{"runs": []}, {"path": "unused"}, {"size": [4096, 4096, 4096]},
                    {"size": [3, -1, 0]}, {"size": [3, True, 4]}, {"sourceSha256": 4},
                    {"palette": SAMPLE["palette"] * 2}, {"runs": [[0, 0, 0, 3, 0], [0, 0, 2, 1, 1]]},
                    {"runs": [[0, 0, 0, 3, 0], [0, 0, 3, 1, 1]]},
                    {"runs": [[1, 0, 0, 3, 0], [0, 0, 2, 1, 1]]},
                    {"runs": [[0, 0, 0, 1, 0], [0, 0, 1, True, 1]]},
                    {"runs": [[0, 0, 0, 1, 0], [0, 0, 1, 1, -1]]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bp.validate_plan({**SAMPLE, **bad})
        for xyz in ([3, 0, 0], [0, -1, 0], [0, 1, 4]):
            with self.subTest(xyz=xyz), self.assertRaises(ValueError):
                bp.Placement(SAMPLE["size"], [0, 10, 0], anchor=xyz)
        with self.assertRaises(ValueError):
            bp.Placement(SAMPLE["size"], [2**31 - 1, 10, 4])
        with self.assertRaises(ValueError):
            bp.fixture(FIXTURES, "../T01")

    def test_omit_can_split_a_segment(self):
        original = {"size": [9, 2, 1], "palette": [SAMPLE["palette"][0]],
                    "runs": [[0, 0, 0, 9, 0], [1, 0, 0, 9, 0]]}
        copy = deepcopy(original)
        cropped = bp.omit_box(original, [2, 0, 0], [4, 1, 1])
        self.assertEqual(original, copy)
        self.assertEqual(cropped["runs"], [[0, 0, 0, 2, 0], [0, 0, 6, 3, 0], [1, 0, 0, 9, 0]])
        with self.assertRaises(ValueError):
            bp.omit_box(original, [8, 0, 0], [2, 1, 1])

    def test_marker_and_fault_world_coordinates(self):
        scene = bp.scene(SAMPLE, [-8, 20, -32], "demo", mode="repair", mirror="x", rotation=90)
        steps = {step["id"]: step for step in scene["steps"]}
        self.assertEqual(steps["marker"]["at"], [-5, 20, -30])
        self.assertEqual(steps["remove"]["at"], [-5, 20, -31])
        self.assertEqual(steps["scan"]["baseline"], "before")
        self.assertEqual(steps["clean"]["clearance"], True)
        self.assertEqual(steps["probe0"]["at"], [-5, 20, -31])
        self.assertEqual(steps["probe1"]["at"], [-8, 21, -32])
        self.assertEqual(scene["limits"]["maxBlocks"], 4 * 24 + 5 + 4 + 2)
        self.assertEqual(scene["limits"]["maxChunks"], 1)

    @unittest.skipUnless(SDK_CONTRACT.is_file(), "SDK contract not built")
    def test_all_modes_pass_the_sdk_schema(self):
        from mtb.protocol import validate
        for mode in bp._MODES:
            with self.subTest(mode=mode):
                scene = bp.scene(SAMPLE, [12, 72, 4], "demo", mode=mode)
                self.assertEqual(validate(scene)["missingCapabilities"], [])

    def test_same_material_merged_across_symbols(self):
        model = {"sizeXYZ": [3, 2, 1], "runs": [[0, 0, 0, 2, "p"], [1, 0, 2, 1, "q"]]}
        plan = bp.compile_model(model, {s: SAMPLE["palette"][0] for s in ("p", "q")})
        self.assertEqual(len(plan["palette"]), 1)
        self.assertEqual(bp.validate_plan(plan)["supply"], [3])
        with self.assertRaises(ValueError):
            bp.compile_model(model, {"p": SAMPLE["palette"][0]})

    def test_axis_orientation_and_single_witness(self):
        p = bp.Placement([1, 1, 1], [1, 2, 3], rotation=90, mirror="z")
        for name, old, new in (("chest", 2, 4), ("log", 6, 10), ("quartz_block", 4, 3)):
            self.assertEqual(bp._oriented({"block": "minecraft:" + name, "meta": old}, p)["meta"], new)
        plan = {"size": [1, 1, 1], "palette": [{"block": "minecraft:quartz_block", "meta": 3}],
                "runs": [[0, 0, 0, 1, 0]]}
        self.assertEqual(bp._witnesses(plan, p), {(1, 2, 3): {"block": "minecraft:quartz_block", "meta": 4}})


@unittest.skipUnless((FIXTURES / "index.json").is_file(), "private fixture snapshot absent")
class FixtureTests(unittest.TestCase):
    @unittest.skipUnless(SDK_CONTRACT.is_file(), "SDK contract not built")
    def test_matrix_selection_stable_before_and_after_restart(self):
        import run_matrix
        subset = ["T02", "T01"]
        build = run_matrix.prepare(FIXTURES, subset, [960, 24, 960], "matrix")
        verify = run_matrix.prepare(FIXTURES, subset, [960, 24, 960], "matrix", verify=True)
        planned = run_matrix.run(build, None)
        self.assertEqual(planned["verdict"], "NOT_RUN")
        self.assertEqual(planned["expectedSolid"], 979 + 53)
        self.assertEqual([s[0]["at"] for s in build], [[1120, 24, 960], [960, 24, 960]])
        for (one, _), (two, request) in zip(build, verify):
            for field in ("card", "at", "size", "rotation", "mirror", "sourceSha256"):
                self.assertEqual(one[field], two[field])
            self.assertNotEqual(one["taskId"], two["taskId"])
            self.assertEqual({s["op"] for s in request["steps"]},
                             {"blueprint.verify", "world.get", "assert.equal"})
        with self.assertRaises(ValueError):
            run_matrix.prepare(FIXTURES, ["T01", "T01"], [960, 24, 960], "matrix")

    def test_manifest_and_scenarios(self):
        cards = json.loads((FIXTURES / "index.json").read_text("utf-8-sig"))
        self.assertEqual(len(cards), 19)
        solids = 0
        for card in cards:
            code = card["id"]
            plan = bp.fixture(FIXTURES, code)
            summary = bp.validate_plan(plan)
            self.assertEqual(summary["solid"], card["solid"])
            self.assertEqual(summary["preserve"], card["preserve"])
            solids += summary["solid"]
            mode = {"T01": "repair", "T02": "obstruct"}.get(code, "native")
            request = bp.scene(plan, [512, 24, 512], "sample", request_id=code, mode=mode, rotation=90)
            if SDK_CONTRACT.is_file():
                from mtb.protocol import validate
                validate(request)
            self.assertLessEqual(request["limits"]["maxBlocks"], 4194304)
            self.assertLessEqual(request["limits"]["maxChunks"], 256)
            self.assertEqual(len([s for s in request["steps"] if "plan" in s]), 1)
        self.assertEqual(solids, 370102)

    def test_anchor_matches_independent_role_table(self):
        table = FIXTURES / "T02/roles.csv"
        with table.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 125)
        for i, face in enumerate(("south", "west", "north", "east")):
            p = bp.Placement([5] * 3, [0, 0, 0], anchor=[2, 0, 4], rotation=i * 90)
            for row in rows:
                local = [int(row[k]) for k in "xyz"]
                self.assertEqual(p.world(local), [int(row[face + "_d" + k]) for k in "xyz"])

    def test_preserve_complete_machine_hole_in_combined_fixture(self):
        plan = bp.fixture(FIXTURES, "T00")
        cropped = bp.omit_box(plan, [5, 1, 20], [5, 5, 5])
        self.assertEqual(bp.validate_plan(cropped)["solid"], 6823 - 53)
        self.assertNotIn("sourceSha256", cropped)
        for (x, y, z), _ in bp.cells(cropped):
            self.assertFalse(5 <= x < 10 and 1 <= y < 6 and 20 <= z < 25)

    def test_digest_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            shutil.copyfile(FIXTURES / "hashes.json", root / "hashes.json")
            (root / "index.json").write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                bp.fixture(root, "T01")


@unittest.skipUnless(GSON.is_file() and shutil.which("javac") and shutil.which("java"),
                     "requires JDK 17+ and a local Gson 2.2.4")
class JavaTests(unittest.TestCase):
    def test_core_and_cross_language_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            src = ROOT / "core/src/main/java/mtb"
            files = [*sorted((src / "blueprint").glob("*.java")),
                     *(src / f"core/{name}.java" for name in ("Problem", "Json", "Budget", "Policy", "Contract", "TickTrace")),
                     ROOT / "tests/blueprint/BlueprintCheck.java"]
            subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                            "-cp", GSON, "-d", directory, *files], check=True, timeout=60)
            inputs = [("sample", SAMPLE)]
            if (FIXTURES / "index.json").is_file():
                cards = json.loads((FIXTURES / "index.json").read_text("utf-8-sig"))
                inputs.extend((card["id"], bp.fixture(FIXTURES, card["id"])) for card in cards)
            paths = []
            for i, (code, plan) in enumerate(inputs):
                dest = directory / f"{i}.json"
                dest.write_bytes(bp._compact(vector(plan, code)))
                paths.append(dest)
            process = subprocess.run(["java", "-Xmx384m", "-cp", os.pathsep.join(map(str, (directory, GSON))),
                                      "BlueprintCheck", *paths], check=True, timeout=180, stdout=subprocess.PIPE)
            output = process.stdout.decode("utf-8")
            self.assertIn(f"BlueprintCheck OK, vectors={len(inputs)}", output)
            if len(inputs) == 20:
                self.assertIn("specified=370107", output)
            if SDK_CONTRACT.is_file():
                scenes = sorted((ROOT / "scenarios/blueprint").glob("*.json"))
                for code, plan in inputs[1:]:
                    mode = {"T01": "repair", "T02": "obstruct"}.get(code, "native")
                    scene = bp.scene(plan, [960, 24, 960], "check", request_id=code, mode=mode)
                    dest = directory / f"scene-{code}.json"
                    dest.write_bytes(bp._compact(scene))
                    scenes.append(dest)
                process = subprocess.run(["java", "-Xmx192m", "-cp", os.pathsep.join(map(str, (directory, GSON))),
                                          "BlueprintCheck", "--actions", SDK_CONTRACT, *scenes],
                                         check=True, timeout=120, stdout=subprocess.PIPE)
                self.assertIn(f"Blueprint scenes OK, count={len(scenes)}", process.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
