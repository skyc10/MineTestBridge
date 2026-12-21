"""Verify that sharing a game process changes no per-card scenario operations."""
from pathlib import Path
import os
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scenarios/qz"))
import groups
from mtb.protocol import canonical, loads
from suite import schedule

FIXTURES = Path(os.environ.get("MTB_FIXTURES", ROOT / "private/MTB-v1/fixtures"))


class GroupTests(unittest.TestCase):
    def test_bad_selection_rejected_before_io(self):
        for cards in ([], ["T01"], ["T02"], ["T06", "T06"], ["../../T04"]):
            with self.assertRaises(ValueError):
                groups.layout(None, cards)
        for tag in ("", "p/q", "../x", "NUL", "a" * 49):
            with self.assertRaises(ValueError):
                groups.layout(None, prefix=tag)

    @unittest.skipUnless((FIXTURES / "index.json").exists(), "no private Qz cards")
    def test_full_plan_is_equivalent_to_individual_experiments(self):
        plan, payload = groups.layout(FIXTURES)
        self.assertEqual([plan[k] for k in ("launches", "launchesAvoided", "tasks")], [7, 10, 21])
        self.assertEqual(plan["groups"][0]["cards"], list(groups.SMALL))
        self.assertEqual([len(g["tasks"]) for g in plan["groups"]], [11, 1, 1, 1, 1, 3, 3])
        self.assertEqual(len({t["taskId"] for g in plan["groups"] for t in g["tasks"]}), 21)
        for row, scenes in schedule(FIXTURES, "export-only", "original", cards=groups.CARDS, samples=40):
            for original in scenes:
                actual = loads(payload[original["requestId"] + ".json"])
                self.assertEqual(actual["runId"], "grid-" + ("small" if row["card"] in groups.SMALL else row["card"]))
                self.assertEqual(canonical(dict(actual, runId="original")), canonical(original))

    @unittest.skipUnless((FIXTURES / "index.json").exists(), "no private Qz cards")
    def test_fresh_subset_and_corrupt_files(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve() / "export"
            args = (folder, FIXTURES, ["T06", "T03"], "fresh")
            plan = groups.export(*args)
            self.assertEqual(groups.verify(*args), plan)
            self.assertEqual(plan["groups"][0]["runId"], "fresh-small")
            with self.assertRaises(FileExistsError):
                groups.export(*args)
            with self.assertRaises(ValueError):
                groups.verify(folder, FIXTURES, ["T06"], "fresh")
            for name in ("plan.json", "T06-build.json"):
                path = folder / name
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                with self.assertRaises(ValueError):
                    groups.verify(*args)
                path.write_bytes(original)
            (folder / "extra.json").touch()
            with self.assertRaises(ValueError):
                groups.verify(*args)


if __name__ == "__main__":
    unittest.main()
