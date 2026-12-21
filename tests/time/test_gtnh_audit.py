"""Synthetic negative cases. No server, JAR or saved test world required."""
from copy import deepcopy
import unittest

from gtnh_audit import compare_power, progress


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.window = dict(scheduler="gtnh-2.9.3-experimental", requestedRate=3, mode="controlled_ticks",
                           ticks=100, grants=100, worldDelta=100, startTick=200, endTick=300, resumeTick=301,
                           resumed=True, stopReason="LIMIT", firstIntervalNs=17000000, elapsedNs=1730000000)
        self.log = [dict(type="PROGRESS", step="fast", op="time.window", tick=200+n, timeMs=1000+17*n,
                         data=dict(ticks=100, completed=n)) for n in (10, 25, 40, 55)]

    def test_progress(self):
        summary = progress(self.log, "fast", self.window, 100, 3)
        self.assertEqual(summary, dict(count=4, firstCompleted=10, lastCompleted=55, maxJournalGapMs=255))

    def test_missing_or_unordered(self):
        for log in ([], self.log[:1], self.log[::-1], self.log[:1]*2, self.log[:2]+self.log[:1]):
            with self.assertRaises(ValueError):
                progress(log, "fast", self.window, 100, 3)

    def test_bad_windows(self):
        for key, value in (("requestedRate", 5), ("resumeTick", 302), ("resumed", False), ("grants", 99),
                           ("mode", "real_ticks"), ("ticks", 99), ("worldDelta", 101), ("scheduler", "other")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "WINDOW_MISMATCH"):
                progress(self.log, "fast", {**self.window, key:value}, 100, 3)

    def test_physical_readbacks(self):
        def endpoint(tick, debit):
            return dict(tick=tick, xyz=[104,116,104], totalEU=400000-debit,
                        source=dict(xyz=[105,116,104], tick=tick, totalEU=400000-debit, occupiedSlots=4,
                                    outputVoltage=32, emitsWest=True, facing="WEST", block="gt", metaTileId=171),
                        machine=dict(xyz=[104,116,104], tick=tick, rawEU=0, inputVoltage=32, acceptsEast=True,
                                     facing="NORTH", block="gt", metaTileId=261, input={}, output={}, active=False,
                                     progress=0, duration=0, stuttering=False))
        expected = dict(start=endpoint(100, 0), end=endpoint(400, 752))
        trial = dict(deepcopy(expected), sample=self.window)
        self.assertEqual(compare_power(expected, trial), 752)
        for key in ("totalEU", "source", "machine", "tick"):
            bad = deepcopy(trial)
            if key == "source":
                bad["end"][key]["totalEU"] += 1
            elif key == "machine":
                bad["end"][key]["input"]["count"] = 1
            else:
                bad["end"][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare_power(expected, bad)


if __name__ == "__main__":
    unittest.main()
