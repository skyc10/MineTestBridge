import unittest

from mtb_test_support import REPO, sample_status
from mtb import BridgeError, loads, validate


class RealClock(unittest.TestCase):
    def test_read_only_and_capability(self):
        for name in ("baseline", "watch"):
            scene = loads((REPO / f"scenarios/time/{name}.json").read_bytes())
            status = sample_status(writes=False)
            validate(scene, status, strict_capabilities=True)
            self.assertEqual(len(scene["steps"]) - 1, 7 if name == "baseline" else 0)
            status["capabilities"].remove("observe.clock")
            with self.assertRaises(BridgeError) as error:
                validate(scene, status, strict_capabilities=True)
            self.assertEqual(error.exception.code, "UNSUPPORTED")

    def test_slot_page_expectations(self):
        scene = loads((REPO / "scenarios/client/chest-slots.json").read_bytes())
        validate(scene, sample_status(), strict_capabilities=True)
        checks = [s for s in scene["steps"] if s["op"] == "assert.equal"]
        self.assertEqual(len(checks), 13)
        pages = [s for s in scene["steps"] if s["op"] == "client.gui"]
        self.assertEqual([(s.get("offset",0), s["limit"]) for s in pages], [(0,27),(54,9)])
        for page in pages:
            fields = {s["field"]:s["expected"] for s in checks}
            prefix = page["id"] + ".server.slotCheck."
            self.assertEqual(fields[prefix + "state"], "MATCH")
            self.assertEqual(fields[prefix + "checked"], page["limit"])
