"""Inspection only regenerates observation steps from trusted model data."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qz_postmortem", ROOT / "scenarios/qz/postmortem.py")
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


class PostmortemTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / "old.demo-build"
        self.folder.mkdir()
        self.plan = {"size": [2, 1, 1], "palette": [{"block": "minecraft:wool", "meta": 3}],
                     "runs": [[0, 0, 0, 1, 0]], "sourceSha256": "1" * 64}
        original = {"runId": "old", "requestId": "demo-build", "worldSession": "old-session",
                    "steps": [{"id": "png", "op": "qz.read", "card": "demo", "sha256": "1" * 64},
                              {"id": "marker", "op": "world.set", "at": [11, 80, 10]},
                              {"id": "project", "op": "qz.project", "at": [10, 80, 10]},
                              {"id": "job", "op": "qz.construct"},
                              {"id": "after", "op": "fault.remove", "at": [10, 80, 10]}]}
        data = json.dumps(original).encode()
        (self.folder / "scenario.json").write_bytes(data)
        summary = {"taskId": "old.demo-build", "worldSession": "old-session",
                   "verdict": "BLOCKED", "sha256": hashlib.sha256(data).hexdigest()}
        (self.folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    def test_never_replay_unconfirmed_writes(self):
        with patch.object(reader, "fixture", return_value=self.plan):
            task = reader.inspection(self.folder, None, "incident-copy", "read")
        self.assertEqual(task["worldSession"], "incident-copy")
        self.assertEqual(task["requires"], ["blueprint.verify", "world.get"])
        self.assertEqual(task["actor"]["kind"], "server_actor")
        self.assertEqual(task["steps"][0]["plan"], self.plan)

    def test_mismatched_hash(self):
        data = self.folder / "scenario.json"
        data.write_bytes(data.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "intact"):
            reader.inspection(self.folder, None, "incident-copy", "read")


if __name__ == "__main__":
    unittest.main()
