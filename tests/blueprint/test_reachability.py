"""Offline search tests using the production Java implementation and an independent T00 reference."""
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scenarios/blueprint"))
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import canonical, validate
import walk_t00

FIXTURES = Path(os.environ.get("MTB_FIXTURES", ROOT / "private/MTB-v1/fixtures"))
GSON = Path(os.environ.get("MTB_GSON", ROOT / ".local/deps/gson-2.2.4.jar"))
SCENES = ROOT / "scenarios/blueprint"


def reference():
    """Enumerate all standable floors and flood-fill their graph, independently of the Java column probe."""
    model = json.loads((FIXTURES / "T00/model.json").read_text("utf-8-sig"))
    info = json.loads((FIXTURES / "T00/layout.json").read_text("utf-8-sig"))
    blocks = {(x, y, z) for y, z, x0, count, _ in model["runs"] for x in range(x0, x0 + count)}
    floors = {(x, y, z) for x, y, z in blocks if (x, y + 1, z) not in blocks and (x, y + 2, z) not in blocks}
    start = tuple(info["start"])
    paths = {start: 0}
    queue = deque([start])
    while queue:
        x, y, z = queue.popleft()
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for dy in (-1, 0, 1):
                dest = (x + dx, y + dy, z + dz)
                if dest not in floors or dest in paths:
                    continue
                # A one-block height change requires a third clear cell above the lower floor.
                if dy:
                    a, b, c = dest if dy == -1 else (x, y, z)
                    if (a, b + 3, c) in blocks:
                        continue
                paths[dest] = paths[x, y, z] + 1
                queue.append(dest)
    highest = max(p[1] for p in paths)
    if (len(paths), highest) != (info["reachable"], info["highest"]):
        raise AssertionError("independent flood-fill differs from the frozen layout")
    target = (32, 3, 27)
    req = {"at": [start[0], start[1] + 1, start[2]], "end": [target[0], target[1] + 1, target[2]],
           "maxNodes": 4096, "maxStep": 1, "maxDrop": 1}
    return {"runs": model["runs"], "request": req, "all": {**req, "end": [-5, 1, 0]},
            "reachable": len(paths), "distance": paths[target], "rise": target[1] - start[1]}


class ReachabilityTests(unittest.TestCase):
    def test_examples_validate(self):
        for name in ("walk-heights", "walk-limit", "walk-unloaded"):
            with self.subTest(scene=name):
                request = json.loads((SCENES / f"{name}.json").read_bytes())
                self.assertEqual(validate(request)["missingCapabilities"], [])

    @unittest.skipUnless((FIXTURES / "index.json").is_file(), "private T00 absent")
    def test_private_generator(self):
        data = reference()
        for verify in (True, False):
            scene = walk_t00.scene(FIXTURES, [1800, 64, 1800], verify)
            by_id = {s["id"]: s for s in scene["steps"]}
            self.assertEqual("build" in by_id, not verify)
            self.assertEqual(data["reachable"], 1862)
            self.assertEqual(by_id["outbound"]["at"], [1837, 65, 1836])
            self.assertEqual(by_id["outbound"]["end"], [1832, 68, 1827])
            self.assertEqual(by_id["return"]["end"], by_id["outbound"]["at"])
            self.assertEqual(by_id["outbound1"]["expected"], data["distance"])
            self.assertEqual(by_id["outbound2"]["expected"], data["rise"])
            self.assertEqual(by_id["return3"]["expected"], data["rise"])

    @unittest.skipUnless(GSON.is_file() and shutil.which("javac") and shutil.which("java"),
                         "requires JDK 17+ and local Gson 2.2.4")
    def test_java_search(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            core = ROOT / "core/src/main/java/mtb/core"
            files = [core / "Problem.java", core / "Json.java",
                     ROOT / "platform/forge1710/src/main/java/mtb/forge/WalkSearch.java",
                     ROOT / "tests/blueprint/WalkChecks.java"]
            subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                            "-cp", GSON, "-d", folder, *files], check=True, timeout=60)
            inputs = [ROOT / "scenarios/world/walk-and-power.json", SCENES / "walk-heights.json"]
            if (FIXTURES / "T00/layout.json").is_file():
                vector = folder / "vector.json"
                vector.write_bytes(canonical(reference()))
                emitted = folder / "T00-test.json"
                emitted.write_bytes(canonical(walk_t00.scene(FIXTURES, [1800, 64, 1800])))
                inputs.extend([vector, emitted])
            result = subprocess.run(["java", "-Xmx192m", "-cp", os.pathsep.join(map(str, (folder, GSON))),
                                     "mtb.forge.WalkChecks", *inputs], check=True, timeout=60,
                                    stdout=subprocess.PIPE, text=True)
            self.assertIn("Walk observations checked: 4", result.stdout)
            self.assertIn("Walk observations checked: 17", result.stdout)
            self.assertIn("Walk checks OK", result.stdout)
            if len(inputs) == 4:
                self.assertIn("Private standing positions: 1862", result.stdout)
                self.assertIn("Walk observations checked: 12", result.stdout)


if __name__ == "__main__":
    unittest.main()
