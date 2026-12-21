"""Synthetic, intentionally distinct from an in-game GT acceptance run."""
from copy import deepcopy
import unittest

from power_audit import check_cycle, check_reload


def fixture():
    def point(tick, stored, raw, done):
        source = dict(tick=tick, xyz=[105,112,104], occupiedSlots=4, emitsWest=True,
                      outputVoltage=32, totalEU=stored, facing="WEST", block="gt", metaTileId=1, name="source")
        machine = dict(tick=tick, xyz=[104,112,104], acceptsEast=True, inputVoltage=32, rawEU=raw,
                       facing="NORTH", block="gt", metaTileId=2, name="machine")
        machine["input"] = dict(count=0) if done else dict(item="minecraft:cobblestone", count=1, meta=0, tagged=False)
        machine["output"] = dict(item="minecraft:stone", count=1, meta=0, tagged=False) if done else dict(count=0)
        return dict(xyz=[104,112,104], tick=tick, source=source, machine=machine, totalEU=stored + raw)
    samples = [dict(tick=101+i, energy={"stored":1024-4*min(128,max(0,i-39))},
                    progress={"current":(i-39)%128, "max":128, "active":True} if 40 <= i < 168
                    else {"current":0, "max":0, "active":False}) for i in range(200)]
    return dict(start=point(100, 400000, 0, False), end=point(500, 396928, 2048, True),
                sample=dict(xyz=[104,112,104], missedTicks=0, count=200, tick=300, samples=samples))


class PowerAudit(unittest.TestCase):
    def test_energy_report(self):
        data = check_cycle(fixture())
        self.assertEqual((3072, 2048, 1024), (data["sourceDropEU"], data["machineGainEU"], data["netDebitEU"]))
        self.assertEqual("NOT_ISOLATED", data["transmissionLoss"])
        self.assertEqual([128], data["observedDurationTicks"])
        self.assertEqual((512,80,512),(data["recipeEU"],data["inferredPackets"],data["sourceOverheadEU"]))

    def test_partial_or_impossible_cycle(self):
        for delta in ("progress","energy","packet"):
            result = fixture()
            sample = result["sample"]["samples"][74]
            if delta=="progress":
                sample["progress"]["current"]+=1
            elif delta=="energy":
                sample["energy"]["stored"]+=1
            else:
                result["end"]["machine"]["rawEU"]-=1
                result["end"]["totalEU"]-=1
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                check_cycle(result)

    def test_energy_and_count_disagreement(self):
        for field in ("output", "source", "cache", "connection", "scope"):
            result = fixture()
            last = result["end"]
            if field == "output":
                last["machine"]["output"]["count"] = 2
            elif field == "source":
                last["source"]["totalEU"] += 1
            elif field == "cache":
                last["machine"]["rawEU"] = 0
                last["totalEU"] = last["source"]["totalEU"]
            elif field == "connection":
                last["source"]["emitsWest"] = False
            else:
                last["machine"]["xyz"][0] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_cycle(result)

    def test_missing_progress_or_gap(self):
        result = fixture()
        samples = result["sample"]["samples"]
        samples[80]["tick"] -= 1
        with self.assertRaisesRegex(ValueError, "SERIES_GAP"):
            check_cycle(result)
        samples[80]["tick"] += 1
        for sample in samples:
            sample["progress"]["active"] = False
        with self.assertRaisesRegex(ValueError, "NO_PROGRESS_WITNESS"):
            check_cycle(result)

    def test_reload(self):
        before = fixture()["end"]
        first = dict(worldSession="a", instance="same", jarSha256="jar", build={}, adapters={})
        second = dict(first, worldSession="b")
        check_reload(before, first, before, second)
        for change in (dict(worldSession="a"), dict(instance="different"), dict(build={"version":"other"})):
            with self.assertRaisesRegex(ValueError, "NOT_SAME_INSTALLATION"):
                check_reload(before, first, before, dict(second, **change))
        after = deepcopy(before)
        after["machine"]["output"]["count"] += 1
        with self.assertRaisesRegex(ValueError, "STACK_CHANGED"):
            check_reload(before, first, after, second)


if __name__ == "__main__":
    unittest.main()
