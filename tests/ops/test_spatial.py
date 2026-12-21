"""Synthetic server summaries for the real, public small blueprint scene."""
import base64
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import spatial
from mtb import canonical
from mtb.protocol import digest


class SpatialTest(unittest.TestCase):
    def setUp(self):
        self.scene = json.loads((ROOT / "scenarios/blueprint/small.json").read_bytes())
        self.row = dict(kind="extra", xyz=[736, 80, 737], local=[1, 0, 1],
                        expected="minecraft:air@0", actual="minecraft:stone@0", note="PRIVATE")
        self.raw = canonical(self.scene)
        self.scan = dict(origin=[736, 80, 736], at=[736, 80, 736], size=[2, 2, 3], rotation=90, mirror="x",
                         volume=12, scanned=12, matched=11, preserve=6, explicitAir=1, solid=5, ignoredPreserve=0,
                         extra=1, missing=0, wrong=0, unloaded=0, preservedChanged=0, changed=0, total=1,
                         offset=0, verified=False, truncated=False, differences=[self.row], comparison="clearance",
                         coordinateSystem="world_xyz", private="PRIVATE")
        self.summary = dict(protocol="1.0", worldSession=self.scene["worldSession"], runId="blueprint-small",
                            requestId="rotation", taskId="blueprint-small.rotation", sha256=digest(self.raw),
                            state="FINISHED", verdict="OBSERVED", results={"strict": self.scan})

    def test_transform_and_opt_in_outline(self):
        data = spatial.view(self.scene, self.summary, "strict")
        self.assertIsNone(data["outline"])
        page = spatial.render(data)
        self.assertIn("原任务 OBSERVED", page)
        self.assertIn("[736, 80, 737]", page)
        self.assertIn("多余 1", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("PRIVATE", page)
        self.assertNotIn("minecraft:stained_glass", page)
        outline = spatial.view(self.scene, self.summary, "strict", True)["outline"]
        self.assertEqual(bytes([0,1,0,1,1,1,0,0,0,0,0,1]), base64.b64decode(outline))

    def test_missing_and_unknown(self):
        self.row.update(kind="missing", xyz=[737,80,738], local=[0,0,0],
                        expected="minecraft:stone@0", actual="minecraft:air@0")
        self.scan.update(extra=0, missing=1, unloaded=1, total=2, matched=10)
        self.scan["differences"].append(dict(kind="unloaded", xyz=[737,80,737], local=[1,0,0],
                                             expected="minecraft:stone@0", actual="UNLOADED"))
        page = spatial.render(spatial.view(self.scene, self.summary, "strict"))
        self.assertIn("缺块 1", page)
        self.assertIn("未知 · 未加载 1", page)

    def test_skipped_differences_not_reported_as_match(self):
        next(s for s in self.scene["steps"] if s["id"] == "strict")["offset"] = 1
        self.scan.update(offset=1, differences=[], truncated=True)
        page = spatial.render(spatial.view(self.scene, self.summary, "strict"))
        self.assertIn("其余位置未知", page)
        self.assertIn("多余 1", page)
        self.assertIn("偏移 1 · 0 项", page)

    def test_inconsistent_rows_and_wrong_step(self):
        for record, key, bad in [(self.row, "actual", "</script>"), (self.row, "xyz", [737,80,737]),
                                 (self.row, "local", [3,0,0]), (self.row, "kind", "missing"),
                                 (self.scan,"matched",10), (self.scan,"total",True), (self.scan,"rotation",0),
                                 (self.scan, "truncated",True), (self.scan, "origin", [736,80,737])]:
            original, record[key] = record[key], bad
            with self.assertRaises(ValueError, msg=key):
                spatial.view(self.scene, self.summary, "strict")
            record[key] = original
        with self.assertRaises(ValueError):
            spatial.view(self.scene, self.summary, "build")

    def test_archive_cli_exclusive_and_digest(self):
        with tempfile.TemporaryDirectory() as work, contextlib.redirect_stderr(io.StringIO()):
            root = Path(work).resolve()
            folder = root / "mtb/runs/blueprint-small.rotation"
            folder.mkdir(parents=True)
            out = root / "view.html"
            (folder/"scenario.json").write_bytes(self.raw)
            (folder/"summary.json").write_bytes(canonical(self.summary))
            def cli(destination):
                return spatial.main([str(folder), "--step", "strict", "--out", str(destination)])
            self.assertEqual(0, cli(out))
            self.assertIn("多余 1", out.read_text(encoding="utf-8"))
            self.assertEqual(2, cli(out))
            self.assertEqual(2, cli(folder / "bad.html"))
            (folder/"scenario.json").write_bytes(self.raw + b" ")
            self.assertEqual(2, cli(root / "bad.html"))
            self.assertFalse((root / "bad.html").exists())


if __name__ == "__main__":
    unittest.main()
