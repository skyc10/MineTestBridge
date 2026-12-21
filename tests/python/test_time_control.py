import runpy
import unittest

from mtb_test_support import REPO, sample_status
from mtb import BridgeError, loads, validate


class TimeControl(unittest.TestCase):
    def test_requires_privilege_and_capability(self):
        story = loads((REPO/"scenarios/time/control.json").read_bytes())
        status = sample_status()
        validate(story,status,strict_capabilities=True)
        for override in ({"writes": False}, {"capabilities": ["observe.clock"]}):
            with self.assertRaises(BridgeError):
                validate(story,{**status,**override},strict_capabilities=True)
        for actor in (dict(id="observer",kind="server_actor"),dict(id="alice",kind="fake_player")):
            with self.assertRaises(BridgeError):
                validate({**story,"actor":actor},status,strict_capabilities=True)

    def test_glass_script_preserves_checks(self):
        source = loads((REPO/"scenarios/industry/glass-line.json").read_bytes())
        fast = runpy.run_path(str(REPO/"scenarios/time/glass.py"))["accelerated"](source)
        validate(fast,sample_status(),strict_capabilities=True)
        by_id = {s["id"]:s for s in fast["steps"]}
        for step in source["steps"]:
            if step["op"] not in ("wait.ticks","wait.block"):
                self.assertEqual(step,by_id[step["id"]])
        self.assertEqual(by_id["ignition"]["untilBlock"],"minecraft:lit_furnace")
        self.assertEqual(len([s for s in fast["steps"] if s["op"]=="time.window"]),5)
