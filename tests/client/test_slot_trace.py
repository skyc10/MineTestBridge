"""Synthetic same-tick transitions and an isolated InventoryBasic listener test."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import chest_timeline
import evidence
from test_timeline import synthetic


ROOT = Path(__file__).resolve().parents[2]
DEPS = ROOT / ".local/deps"
SRC = ROOT / "client/forge1710/src/main/java/mtb/client"


def add_listener(record):
    for who, actor in record["timeline"]["actors"].items():
        window = record.get("stages", record)["open"][who]["client"]["windowId"]
        value = 1
        for phase, exchange in actor["exchanges"].items():
            observed = exchange["client"]
            trace = {"windowId": window, "initial": value, "callbacks": 0, "omittedChanges": 0, "changes": []}
            observed["slotTrace"] = trace
            if phase == "click":
                tick = observed["clickTick"]
                trace["callbacks"] = 4
                trace["changes"] = [{"tick": tick, "slot0": 0, "localClick": True},
                                    {"tick": tick, "slot0": 1, "localClick": True}]
                if who == "viewer":
                    value = 0
                    trace["changes"].append({"tick": tick + 1, "slot0": 0, "localClick": False})


class SlotTraceTests(unittest.TestCase):
    @unittest.skipUnless((DEPS / "forge-dev.jar").is_file() and (DEPS / "gson-2.2.4.jar").is_file(),
                         "Requires the local Forge SDK and Gson")
    def test_inventory_basic_callbacks(self):
        files = [SRC / name for name in ("visual/ClientSlotTrace.java", "ChestSample.java", "Wire.java",
                                         "TickHistory.java")]
        files.append(Path(__file__).with_name("test_slot_listener.java"))
        with tempfile.TemporaryDirectory() as work:
            cp = os.pathsep.join(map(str, (work, DEPS / "forge-dev.jar", DEPS / "gson-2.2.4.jar")))
            subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                            "-cp", cp, "-d", work, *map(str, files)], check=True)
            raw = subprocess.check_output(["java", "-Djava.awt.headless=true", "-cp", cp,
                                           "mtb.client.visual.SlotListenerChecks"])
        segment = json.loads(raw)
        chest_timeline.slot_trace(segment, 6, 10, 11, 10, None)
        self.assertEqual([r["slot0"] for r in segment["changes"]], [0, 1, 0])

    def test_same_tick_changes_and_unavailable(self):
        step, result = synthetic("race")
        add_listener(result)
        for exchange in result["timeline"]["actors"]["viewer2"]["exchanges"].values():
            exchange["client"]["slotTrace"] = {"unavailable": True}
        actors = evidence.verify_dual(step, result, timeline=True)["timeline"]["actors"]
        slot = actors["viewer"]["exchanges"]["click"]["client"]["slotTrace"]
        self.assertEqual(slot["callbacks"], 4)
        self.assertEqual([r["localClick"] for r in slot["changes"]], [True, True, False])
        self.assertEqual(actors["viewer2"]["exchanges"]["open"]["client"]["slotTrace"], {"unavailable": True})

    def test_desync_remains_desync(self):
        step, result = synthetic("desync")
        add_listener(result)
        report = evidence.verify_dual_failure(step, result, timeline=True)
        self.assertEqual(report["code"], "CLIENT_DESYNC")
        self.assertEqual(report["actual"], [4, 1])

    def test_corrupt_markers_and_windows(self):
        step, result = synthetic("race")
        add_listener(result)
        exchanges = result["timeline"]["actors"]["viewer"]["exchanges"]
        click = exchanges["click"]["client"]
        slot = click["slotTrace"]
        for obj, key, wrong in (
                (slot, "callbacks", 2), (slot, "callbacks", True), (slot, "initial", 0), (slot, "windowId", 7),
                (slot, "omittedChanges", 1), (slot, "changes", 17 * slot["changes"]),
                (slot["changes"][1], "slot0", 0), (slot["changes"][1], "tick", click["clickTick"] - 1),
                (slot["changes"][2], "localClick", True), (slot["changes"][2], "localClick", 0),
                (slot["changes"][0], "slot0", -2), (exchanges["sync"]["client"]["slotTrace"], "initial", 1),
                (exchanges["open"]["client"], "slotTrace", {"unavailable": True})):
            with self.subTest(key=key):
                original = obj[key]
                obj[key] = wrong
                with self.assertRaises(ValueError):
                    evidence.verify_dual(step, result, timeline=True)
                obj[key] = original
        del click["slotTrace"]
        with self.assertRaisesRegex(ValueError, "partial slot trace"):
            evidence.verify_dual(step, result, timeline=True)

    def test_middle_omission_is_explicit(self):
        rows = [{"tick": i, "slot0": i % 2, "localClick": False} for i in [*range(1, 9), *range(10, 18)]]
        data = {"initial": 0, "callbacks": 34, "changes": rows, "omittedChanges": 1, "windowId": 2}
        chest_timeline.slot_trace(data, 2, 1, 17, None, None)
        with self.assertRaisesRegex(ValueError, "redundant"):
            chest_timeline.slot_trace(dict(data, omittedChanges=0), 2, 1, 17, None, None)


if __name__ == "__main__":
    unittest.main()
