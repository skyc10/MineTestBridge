"""Check export-only scene generation. No bridge instances, queues or client connections."""
import importlib.util
import json
import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "private/MTB-v1/fixtures"
spec = importlib.util.spec_from_file_location("qz_run", ROOT / "scenarios/qz/run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
spec = importlib.util.spec_from_file_location("qz_suite", ROOT / "scenarios/qz/suite.py")
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


def scene(plan, mode, **kwargs):
    with patch.object(runner, "fixture", return_value=plan):
        data = runner.scenario(None, "demo", "offline", mode=mode, at=[128, 12, 144], **kwargs)
    runner.validate(data)
    return data


class ScenarioTest(unittest.TestCase):
    def setUp(self):
        self.plan = {"size": [4, 1, 1], "palette": [{"block": "minecraft:wool", "meta": 3}],
                     "runs": [[0, 0, 0, 4, 0]], "sourceSha256": "1" * 64}

    def test_solid_without_preserve(self):
        data = scene(self.plan, "build")
        commands = {s["id"]: s["op"] for s in data["steps"]}
        self.assertNotIn("marker", commands)
        self.assertNotIn("checkMarker", commands)
        self.assertEqual(commands["job"], "qz.construct")

    def test_project_only(self):
        data = scene(self.plan, "project", rotation=90, mirror="z", anchor=[1, 0, 0])
        cmds = {s["id"]: s for s in data["steps"]}
        self.assertEqual(cmds["project"]["anchor"], [1, 0, 0])
        self.assertTrue(cmds["still"]["unchanged"])
        self.assertEqual(cmds["release"]["op"], "qz.remove")
        self.assertNotIn("qz.construct", data["requires"])
        self.assertNotIn("qz.provision", data["requires"])

    def test_post_scan_in_large_project(self):
        self.plan["size"] = [129, 209, 129]
        data = scene(self.plan, "project")
        cmds = {s["id"]: s for s in data["steps"]}
        self.assertEqual(cmds["postProjection"]["op"], "blueprint.capture")
        self.assertNotIn("before", cmds)
        self.assertNotIn("still", cmds)

    def test_manual_slot_transfer_is_explicit(self):
        for mode, expected in (("auto", False), ("replenish", False), ("slots", True)):
            data = scene(self.plan, "build", supply_mode=mode)
            row = next(step for step in data["steps"] if step["op"] == "qz.prepare")
            self.assertEqual(row.get("bySlot", False), expected)

    def test_standby_order(self):
        data = scene(self.plan, "build", build_view="standby", samples=40)
        rows = {step["id"]: step for step in data["steps"]}
        ids = list(rows)
        self.assertLess(ids.index("project"), ids.index("standby"))
        self.assertLess(ids.index("standby"), ids.index("stock"))
        self.assertLess(ids.index("scan"), ids.index("returnCamera"))
        self.assertLess(ids.index("review"), ids.index("returnCamera"))
        self.assertLess(ids.index("returnCamera"), ids.index("completeFrames"))
        self.assertEqual(rows["standby"]["at"][2], rows["project"]["at"][2] - 192)
        self.assertEqual(rows["returnCamera"]["at"], rows["camera"]["at"])
        quiet = scene(self.plan, "build", build_view="standby")
        self.assertNotIn("returnCamera", {step["id"] for step in quiet["steps"]})

    def test_larger_than_one_backpack(self):
        self.plan["size"] = [20, 12, 10]
        self.plan["runs"] = [[y, z, 0, 20, 0] for y in range(12) for z in range(10)]
        data = scene(self.plan, "shortage")
        stocks = [row for row in data["steps"] if row["op"] == "qz.provision"]
        self.assertEqual(len(stocks), 2)
        self.assertEqual([row["deficit"] for row in stocks], [1, 0])
        self.assertEqual(sum(row["op"] == "qz.prepare" for row in data["steps"]), 2)
        with self.assertRaisesRegex(ValueError, "More than 200"):
            scene(self.plan, "build", batch_items=1)

    def test_stop_after_failed_preflight(self):
        class NoWorld:
            requests = 0

            def run(self, data, **options):
                self.requests += 1
                return {"taskId": data["runId"] + "." + data["requestId"]}

            def wait(self, task, **options):
                return {"taskId": task, "state": "FINISHED", "verdict": "FAIL"}

        fake = NoWorld()
        group = [({"card": "demo", "verification": "separate_empty_and_clearance"},
                  [{"runId": "x", "requestId": name, "limits": {"seconds": 1}}
                   for name in ("before", "build", "after")])]
        with contextlib.redirect_stderr(io.StringIO()):
            report = suite.execute(fake, group * 2, ROOT)
        self.assertEqual(fake.requests, 1)
        self.assertEqual(report[0]["verdict"], "FAIL")

    @unittest.skipUnless((FIXTURES / "index.json").exists(), "private fixture pack absent")
    def test_split_giant(self):
        group = list(suite.schedule(FIXTURES, "offline", "matrix", cards=["T00", "A09"]))
        self.assertEqual([len(tasks) for _, tasks in group], [1, 3])
        self.assertEqual([row["batches"] for row, _ in group], [6, 145])
        _, (before, job, after) = group[-1]
        self.assertEqual(before["steps"][0]["op"], "blueprint.capture")
        self.assertTrue(after["steps"][0]["clearance"])
        self.assertTrue(all(s["bySlot"] for s in job["steps"] if s["op"] == "qz.prepare"))
        self.assertIn("standby", {s["id"] for s in job["steps"]})
        self.assertNotIn("blueprint.build", job["requires"])
        self.assertLessEqual(len(job["steps"]), 512)
        self.assertLessEqual(job["limits"]["maxChunks"], 256)
        self.assertLessEqual(job["limits"]["maxBlocks"], 4_194_304)

    @unittest.skipUnless((FIXTURES / "index.json").exists(), "private fixture pack absent")
    def test_dense_exports_are_bounded(self):
        for row, tasks in suite.schedule(FIXTURES, "offline", "matrix", cards=["C01", "A09"], samples=40):
            expected = {"C01": (875037, 28, 152), "A09": (3477969, 145, 418)}
            volume, batches, steps = expected[row["card"]]
            head, build, tail = tasks
            self.assertEqual((row["volume"], row["batches"], len(build["steps"])), (volume, batches, steps))
            self.assertEqual(head["limits"]["maxBlocks"], volume)
            self.assertEqual(tail["limits"]["maxBlocks"], volume)
            self.assertEqual(head["steps"][0]["plan"], tail["steps"][0]["plan"])
            plan = head["steps"][0]["plan"]
            place = runner.Placement(plan["size"], row["at"])
            for name, cost in runner.build_budget(build["steps"], place, runner.validate_plan(plan)).items():
                self.assertLessEqual(cost, build["limits"][name])
        with self.assertRaisesRegex(ValueError, "Too many steps"):
            list(suite.schedule(FIXTURES, "offline", "matrix", cards=["A09"], batch_items=1024, samples=40))

    @unittest.skipUnless((FIXTURES / "index.json").exists(), "private fixture pack absent")
    def test_private_export_matrix(self):
        counts = {key: 0 for key in ("read", "project", "build", "damage", "shortage", "reload")}
        for row in json.loads((FIXTURES / "index.json").read_bytes()):
            plan = runner.fixture(FIXTURES, row["id"])
            for mode in counts:
                with self.subTest(card=row["id"], mode=mode):
                    try:
                        with patch.object(runner, "fixture", return_value=plan):
                            data = runner.scenario(FIXTURES, row["id"], "offline", mode=mode, at=[512, 12, 512],
                                                   rotation=90, mirror="x", samples=40,
                                                   instance="11111111-2222-3333-4444-555555555555"
                                                   if mode == "reload" else None)
                    except ValueError as exc:
                        if "Single-task budget exceeded" in str(exc):
                            continue
                        raise
                    runner.validate(data)
                    counts[mode] += 1
        self.assertEqual(counts, {"read": 19, "project": 19, "build": 17,
                                  "damage": 17, "shortage": 17, "reload": 18})


if __name__ == "__main__":
    unittest.main()
