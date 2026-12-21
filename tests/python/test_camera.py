import math
import os
import subprocess
import sys
import unittest

from mtb_test_support import QueueTest, REPO, sample_status
from mtb import camera_angles, camera_scenario, canonical, loads, validate


class CameraTest(QueueTest):
    def scene(self, **kw):
        opts = {"target": [100, 120, 100], "viewpoints": {"north": [100, 120, 97]}, **kw}
        return camera_scenario("qa-session-01", "camera", "views", **opts)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(REPO / "scenarios/client/camera.py"), *args],
                              cwd=self.root, env={**os.environ, "MTB_ROOT": str(self.root)},
                              capture_output=True, timeout=15)

    def test_cardinal_vertical_and_projected_direction(self):
        feet = [-2, 64, -2]
        for dx, dz, yaw in ((0, 3, 0), (3, 0, -90), (0, -3, 180), (-3, 0, 90)):
            self.assertEqual((yaw, 20), camera_angles(feet, [-2 + dx, 64, -2 + dz]))
        self.assertEqual((0, -90), camera_angles(feet, [-2, 66, -2]))
        self.assertEqual((0, 90), camera_angles(feet, [-2, 63, -2]))
        for x in range(-4, 1):
            for z in range(-4, 1):
                for y in (50, 64, 69, 132):
                    if (x, y, z) == tuple(feet):
                        continue
                    yaw, pitch = map(math.radians, camera_angles(feet, [x, y, z]))
                    ray = (-math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch))
                    vector = (x + 2, y + .5 - 65.62, z + 2)
                    cosine = sum(a * b for a, b in zip(ray, vector)) / math.hypot(*vector)
                    self.assertGreater(cosine, math.cos(math.radians(.71)))

    def test_gt_stations_match_prepared_fixture_and_existing_aim(self):
        stage = loads((REPO / "scenarios/gt-client/stage.json").read_bytes())["steps"]
        furnace = loads((REPO / "scenarios/gt-client/furnace.json").read_bytes())["steps"]
        target = next(s["at"] for s in stage if s["op"] == "gt.read")
        views = {s["id"]: [s["at"][0], s["at"][1] + 1, s["at"][2]] for s in stage
                 if s["op"] == "world.set" and s["block"] == "minecraft:stone"}
        scene = self.scene(target=target, viewpoints=views, status=sample_status(), fovs=[40, 70])
        proc = self.cli("--gt-stage", "--session", "qa-session-01", "--fov", "40", "70")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(canonical(scene) + b"\n", proc.stdout)
        self.assertEqual({"id": "viewer", "kind": "real_client"}, scene["actor"])
        self.assertEqual(12, scene["limits"]["maxBlocks"])
        self.assertEqual(1, scene["limits"]["maxChunks"])
        steps = scene["steps"]
        self.assertEqual(["client.pose"] + ["client.view", "wait.ticks", "client.frames", "world.get",
                         "client.pose", "client.capture", "client.capture"] * 3 + ["client.pose"],
                         [s["op"] for s in steps])
        self.assertEqual(sorted({s["op"] for s in steps}), scene["requires"])
        for name in views:
            original = next(s for s in furnace if s["id"] == name)
            self.assertIn({**original, "id": f"view-{name}"}, steps)
        self.assertEqual([f"shot-{name}-{fov}" for name in views for fov in (40, 70)],
                         [s["id"] for s in steps if s["op"] == "client.capture" and s["thirdPerson"] == 0])
        self.assertFalse(any(s.get("load") for s in steps))
        self.assertFalse((self.root / "requests").exists())

    def test_custom_stations_budgets_and_detached_inputs(self):
        target = [-17, 68, 0]
        views = {"west": [-20, 67, -1], "east": [-1, 68, 1]}
        scene = self.scene(target=target, viewpoints=views, settle_ticks=8, frames=7, fovs=[30, 110])
        target[0] = 3
        views["west"][2] = 20
        self.assertEqual([-20, 67, -1], scene["steps"][1]["at"])
        self.assertEqual(8, scene["steps"][2]["ticks"])
        self.assertEqual(7, scene["steps"][3]["frames"])
        self.assertEqual([-17, 68, 0], scene["steps"][4]["at"])
        self.assertEqual(3, scene["limits"]["maxChunks"])
        self.assertEqual(8, scene["limits"]["maxBlocks"])
        validate(scene, sample_status(), strict_capabilities=True)
        default = self.scene()["steps"]
        self.assertEqual({"id": "shot-north-70", "op": "client.capture", "thirdPerson": 0, "fov": 70},
                         default[-2])

    def test_status_checks_target_standing_envelope_and_permissions(self):
        self.error("INVALID_STATUS", self.scene, status={})
        self.error("STALE_SESSION", self.scene, status=sample_status(worldSession="other"))
        self.error("PERMISSION_DENIED", self.scene, status=sample_status(writes=False))
        self.error("PERMISSION_DENIED", self.scene, actor_id="alice", status=sample_status())
        self.error("UNSUPPORTED", self.scene, status=sample_status(capabilities=["client.view"]))
        for low, high, y in ((120, 255, 119), (0, 120, 121)):
            bounds = {"min": [0, low, 0], "max": [200, high, 200]}
            err = self.error("OUT_OF_BOUNDS", self.scene, status=sample_status(bounds=bounds))
            self.assertEqual([100, y, 97], err["xyz"])
        self.error("OUT_OF_BOUNDS", self.scene, target=[1500, 120, 100], status=sample_status())
        self.error("BUDGET_EXCEEDED", self.scene, status=sample_status(limits={"maxBlocks": 3}))

    def test_malformed_and_oversized_input(self):
        for views in ({}, [], {"..": [1, 2, 3]}, {"North": [1, 2, 3], "north": [1, 2, 4]},
                      {"CON": [1, 2, 3]}, {"a": [1, 2, 3], "b": [1, 2, 3]}, {"p": [0, 2, True]},
                      {"p": [100, 120, 100]}, {"p": [100, 119, 100]}):
            self.error("INVALID_ARGUMENT", self.scene, viewpoints=views)
        for fovs in (None, [], [40, 40], [True], [30.0], [29], [111], "70", [[]]):
            self.error("INVALID_ARGUMENT", self.scene, fovs=fovs)
        for opts in ({"frames": 0}, {"frames": 241}, {"settle_ticks": True}, {"settle_ticks": 201},
                     {"target": [1, 2]}, {"target": [1, 2, 3.5]}):
            self.error("INVALID_ARGUMENT", self.scene, **opts)
        for xyz in ([100, 0, 97], [0, 255, 0], [30000001, 1, 1]):
            self.error("OUT_OF_BOUNDS", self.scene, viewpoints={"p": xyz})
        views = {f"v{i}": [i, 80, 8] for i in range(9)}
        self.error("BUDGET_EXCEEDED", self.scene, viewpoints=views)
        self.error("BUDGET_EXCEEDED", self.scene, fovs=list(range(50, 57)))
        views.pop("v8")
        self.error("BUDGET_EXCEEDED", self.scene, viewpoints=views, fovs=[50, 60, 70, 80])

    def test_cli_writes_only_an_explicit_new_json_file(self):
        args = ["--target", "0", "66", "-3", "--view", "left", "-3", "64", "-3", "--out", "plan.json"]
        result = self.cli(*args)
        self.assertEqual(0, result.returncode, result.stderr)
        path = self.root / "plan.json"
        original = path.read_bytes()
        self.assertEqual("offline-plan", loads(original)["worldSession"])
        for other in (args, ["--gt-stage", "--out", "NUL.json"], ["--target", "1", "2", "3"],
                      ["--gt-stage", "--view", "a", "1", "2", "3"], ["--gt-stage", "--out", "plan:other.json"],
                      [*args[:-2], "--view", "left", "0", "1", "2"], ["--gt-stage", "--fov", "999"]):
            failure = self.cli(*other)
            self.assertEqual(2, failure.returncode)
            self.assertEqual(b"", failure.stdout)
        self.assertEqual(original, path.read_bytes())
        self.assertEqual({"plan.json", "status.json"}, {p.name for p in self.root.iterdir()})


if __name__ == "__main__":
    unittest.main()
