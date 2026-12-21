"""Synthetic game-clock boundaries, independent of stored gameplay results."""
from copy import deepcopy
from unittest.mock import patch
import unittest

import chest_timeline
import evidence
from test_slot_trace import add_listener
from test_timeline import observed, runs, synthetic


def paired(case="race", transition="late"):
    step, record = synthetic(case)
    for i, track in enumerate(record["timeline"]["actors"].values()):
        srv = track["server"]
        data = track["worldEnd"] = deepcopy(srv)
        data["samples"] -= 1
        data["runs"][0].update(first=103, worldFirst=1003)
        data.update(openingCounter=0xfffffffc, lastCounter=(0xfffffffc + data["samples"]) % (1 << 32),
                    gaps={"missing": 0, "duplicate": 0, "mismatch": 0, "unreadable": 0})
        if case in ("race", "desync"):
            before, after = data["runs"][1:3]
            if transition == "late":
                before.update(last=109, worldLast=1009)
                after.update(first=110, worldFirst=1010)
            srv["runs"][2]["state"].update(cachedSlot0=i, canClick=not i)
    return step, record


def audit_only(report, request="parallel-race", **opts):
    summary = {"requestId": request, "startedTick": 90, "endedTick": 500}
    with patch.object(evidence, "inspect", return_value=({"paired": report}, {}, summary)):
        return evidence.audit(["synthetic"], **opts)


class WorldEndTests(unittest.TestCase):
    def test_intervals_and_cache_are_observations(self):
        for case in ("race", "desync"):
            for when in ("late", "early"):
                step, record = paired(case, when)
                result = (evidence.verify_dual if case == "race" else evidence.verify_dual_failure)(step, record)
                if case == "desync":
                    self.assertEqual(result["code"], "CLIENT_DESYNC")
                first, second = result["timeline"]["actors"].values()
                pair = second["slot0Transition"]
                self.assertEqual(pair["toTick"], 109)
                self.assertEqual(pair["after"]["slot0"], 0)
                self.assertEqual(pair["before"]["slot0"], 1)
                if when == "early":
                    self.assertEqual((pair["from"], pair["fromTick"], pair["to"]), ("serverEnd", 108, "worldEnd"))
                else:
                    self.assertEqual((pair["from"], pair["fromTick"], pair["to"]), ("worldEnd", 109, "serverEnd"))
                    self.assertFalse(pair["after"]["canClick"])
                    self.assertEqual(pair["after"]["cachedSlot0"], 1)
                    self.assertEqual(first["slot0Transition"]["after"]["cachedSlot0"], 0)
                self.assertEqual(first["worldEnd"]["samples"], first["server"]["samples"] - 1)

    def test_observe_empty_no_inferred_click(self):
        for case in ("observe", "empty"):
            step, record = paired(case)
            result = (evidence.verify_dual(step, record) if case == "observe" else
                      evidence.verify_dual_failure(step, record, empty=True))
            for actor in result["timeline"]["actors"].values():
                self.assertNotIn("slot0Transition", actor)
                self.assertEqual(actor["worldEnd"]["unavailableTicks"], 0)

    def test_gaps_explicit_and_never_fill_missing_cache(self):
        step, record = paired()
        add_listener(record)
        actor = record["timeline"]["actors"]["viewer2"]
        world = actor["worldEnd"]
        world["runs"][1].update(last=108, worldLast=1008)
        world["runs"].insert(2, dict(first=109, last=109, worldFirst=-1, worldLast=-1, state={"unavailable": True}))
        world["gaps"]["duplicate"] += 1
        result = evidence.verify_dual(step, record)
        actor = result["timeline"]["actors"]["viewer2"]
        self.assertIsNone(actor["slot0Transition"])
        self.assertEqual(actor["worldEnd"]["unavailableTicks"], 1)
        with self.assertRaisesRegex(ValueError, "Incomplete paired server"):
            audit_only(result, require_slot_evidence=True)
        for obj, key, wrong in ((world["gaps"], "duplicate", 0), (world["runs"][2], "worldLast", 0),
                                (world, "openingCounter", False), (world, "lastCounter", 4),
                                (world, "samples", world["samples"] - 1)):
            old = obj[key]
            obj[key] = wrong
            with self.assertRaises(ValueError):
                evidence.verify_dual(step, record)
            obj[key] = old

    def test_unrelated_window_and_rle_truncation(self):
        def sample(n, window=4):
            return observed(window, 0, n, server=True)
        srv = runs(0, 199, (0, sample(1)), (50, sample(0)))
        points = [*range(1, 17), *range(184, 200)]
        data = runs(1, 199, *((i, sample(int(i < 17))) for i in points))
        data["runs"][15].update(last=16, worldLast=916)
        data["omittedTicks"] = 167
        data.update(openingCounter=1000, lastCounter=1199,
                    gaps={"missing": 3, "duplicate": 0, "mismatch": 0, "unreadable": 0})
        result = chest_timeline.verify_world(data, 0, 199)
        self.assertEqual(result["omittedTicks"], 167)
        self.assertIsNone(chest_timeline.slot_transition(srv, data, 4, 1, 199))
        other = runs(1, 199, (1, sample(1, 5)), (50, sample(0, 5)))
        self.assertIsNone(chest_timeline.slot_transition(srv, other, 4, 1, 199))
        data["gaps"]["missing"] = 168
        with self.assertRaises(ValueError):
            chest_timeline.verify_world(data, 0, 199)

    def test_legacy_and_strict_evidence(self):
        step, record = synthetic("race")
        old = evidence.verify_dual(step, record)
        audit_only(old)
        with self.assertRaisesRegex(ValueError, "Incomplete paired server"):
            audit_only(old, require_slot_evidence=True)
        step, record = paired()
        with self.assertRaisesRegex(ValueError, "incomplete client slot"):
            audit_only(evidence.verify_dual(step, record), require_slot_evidence=True)
        add_listener(record)
        audit_only(evidence.verify_dual(step, record), require_slot_evidence=True)
        first = record["timeline"]["actors"]["viewer"]
        first["worldEnd"]["openingCounter"] -= 1
        first["worldEnd"]["lastCounter"] -= 1
        with self.assertRaisesRegex(ValueError, "different server counters"):
            evidence.verify_dual(step, record)
        del first["worldEnd"]
        with self.assertRaisesRegex(ValueError, "partial world"):
            evidence.verify_dual(step, record)


if __name__ == "__main__":
    unittest.main()
