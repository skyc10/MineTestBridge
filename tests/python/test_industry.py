"""Contract and independent physical layout checks. No simulated furnace execution."""
import unittest

from mtb_test_support import REPO, sample_status
from mtb import BridgeError, loads, validate


ROOT = REPO / "scenarios/industry"
LINE = loads((ROOT / "glass-line.json").read_bytes())
RELOAD = loads((ROOT / "glass-reload.json").read_bytes())


class Industry(unittest.TestCase):
    def setUp(self):
        self.steps = {s["id"]: s for s in LINE["steps"]}
        self.after = {s["id"]: s for s in RELOAD["steps"]}

    def test_wire_and_permissions(self):
        for case, count in ((LINE, 39), (RELOAD, 18)):
            self.assertEqual([], validate(case, sample_status(), strict_capabilities=True)["missingCapabilities"])
            self.assertEqual(count, sum(s["op"].startswith("assert.") for s in case["steps"]))
            self.assertEqual(1, case["limits"]["maxChunks"])
            with self.assertRaises(BridgeError) as err:
                validate(case, sample_status(writes=False))
            self.assertEqual("PERMISSION_DENIED", err.exception.code)
        status = sample_status()
        status["capabilities"].remove("fault.power")
        with self.assertRaises(BridgeError) as err:
            validate(LINE, status, strict_capabilities=True)
        self.assertEqual("UNSUPPORTED", err.exception.code)
        self.assertTrue(all(s["op"] in {"world.load", "wait.ticks", "observe.tile", "assert.equal"}
                            for s in RELOAD["steps"]))

    def test_geometry_and_cold_readback(self):
        # Verify clicked face, resulting destination, push direction and isolated chests.
        directions = ((0,-1,0), (0,1,0), (0,0,-1), (0,0,1), (-1,0,0), (1,0,0))
        def offset(point, face):
            return [a + b for a, b in zip(point, directions[face])]
        s = self.steps
        for name, click, against, meta in (("drain", "fitDrain", "out", "down"),
                                           ("top", "fitTop", "cold", "inlet"),
                                           ("side", "fitSide", "cold", "west")):
            self.assertEqual(s[against]["at"], s[click]["at"])
            self.assertEqual(s[name]["at"], offset(s[click]["at"], s[click]["face"]))
            self.assertEqual(s[against]["at"], offset(s[name]["at"], s[meta]["expected"]))
        self.assertEqual(s["cold"]["at"], offset(s["place"]["at"], s["place"]["face"]))
        self.assertEqual(s["drain"]["at"], offset(s["cold"]["at"], 0))
        self.assertEqual(s["feed"]["at"], offset(s["top"]["at"], 1))
        self.assertEqual(s["fuel"]["at"], offset(s["side"]["at"], 1))
        self.assertEqual(3, len({s[name]["at"][1] for name in ("out", "feed", "fuel")}))
        for name in ("out", "drain", "top", "side", "feed", "fuel", "machine"):
            self.assertEqual(s["cold" if name == "machine" else name]["at"], self.after[name]["at"])

    def test_fault_windows_and_independent_recipe(self):
        s = self.steps
        order = ["lockFuel", "lockDrain", "sand", "coal", "settle", "starved", "releaseFuel",
                 "ignition", "heating", "firstCycle", "mid", "secondCycle", "held", "blocked",
                 "releaseDrain", "drainTime", "delivered"]
        self.assertEqual(order, [key for key in s if key in order])
        for name, hopper in (("Fuel", "side"), ("Drain", "drain")):
            lock, release = s["lock"+name], s["release"+name]
            self.assertEqual({**lock, "id": release["id"], "enabled": False}, release)
            self.assertTrue(lock["enabled"])
            self.assertEqual(1, sum(abs(a-b) for a,b in zip(lock["at"], s[hopper]["at"])))
        self.assertEqual(1600 + 1, s["fuelBudget"]["expected"])
        self.assertEqual(1600 + 1 - 200, s["cycleCost"]["expected"])
        self.assertTrue(200 < s["firstCycle"]["ticks"] < 400)
        self.assertGreaterEqual(s["firstCycle"]["ticks"] + s["secondCycle"]["ticks"], 400)
        self.assertEqual([("minecraft:sand", 2), ("minecraft:coal", 1)],
                         [(step["item"], step["count"]) for step in s.values() if step["op"] == "player.transfer"])
        self.assertFalse(any(step.get("item") == "minecraft:glass" for step in s.values()))
        glass = [{"slot":0, "item":"minecraft:glass", "meta":0, "count":2, "tagged":False}]
        self.assertEqual(glass, s["inChest"]["expected"])
        self.assertEqual(glass, self.after["saved"]["expected"])
        self.assertEqual([], s["notDelivered"]["expected"])
        self.assertEqual(0, s["yield"]["expected"])


if __name__ == "__main__":
    unittest.main()
