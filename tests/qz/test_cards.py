"""Offline checks with synthetic files. Never stages a private card in a real server."""
import base64
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qz_cards", ROOT / "adapters/qz/cards.py")
cards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cards)


class CardTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.card = {"id": "sample", "filename": "sample-card.png", "sizeXYZ": [2, 1, 2],
                     "sha256": cards.digest(b"sample"), "solid": 2, "preserve": 2}
        self.report = {**self.card, "identity": "example", "pages": 1, "records": 2,
                       "materials": [{"block": "minecraft:wool", "meta": 3, "count": 2}],
                       "grid": base64.b64encode(bytes([1, 0, 0, 1])).decode()}
        src = self.root / "sample"
        src.mkdir()
        (src / "original.png").write_bytes(b"sample")
        self.save("index.json", [self.card])
        self.save("sample/model.json", {"sizeXYZ": [2, 1, 2], "runs": [[0, 0, 0, 1, "a"], [0, 1, 1, 1, "a"]]})
        self.save("sample/mapping.json", {"a": {"block": "minecraft:wool", "meta": 3}})
        self.save("sample/verification.json", self.report)

    def save(self, name, data):
        (self.root / name).write_text(json.dumps(data), encoding="utf-8")
        hashes = {p.relative_to(self.root).as_posix(): cards.digest(p.read_bytes())
                  for p in self.root.rglob("*") if p.is_file() and p.name != "hashes.json"}
        (self.root / "hashes.json").write_text(json.dumps(hashes), encoding="utf-8")

    def isolate(self, folder):
        base = self.root / folder
        base.mkdir()
        (base / ".mtb-isolated").write_text(str(uuid.uuid4()), encoding="ascii")
        return base

    def test_compare_every_cell(self):
        self.assertEqual(cards.compare(self.root, self.card, self.report)["cellsCompared"], 4)
        changed = dict(self.report, grid=base64.b64encode(bytes([1, 0, 1, 0])).decode())
        with self.assertRaisesRegex(ValueError, "first difference .*0, 0, 1"):
            cards.compare(self.root, self.card, changed)

    def test_metadata(self):
        changed = copy.deepcopy(self.report)
        changed["materials"][0]["meta"] = 0
        with self.assertRaisesRegex(ValueError, "missing material"):
            cards.compare(self.root, self.card, changed)

    def test_identity(self):
        with self.assertRaisesRegex(ValueError, "reference identity"):
            cards.compare(self.root, self.card, dict(self.report, identity="another"))

    def test_bad_path(self):
        for name in ("../escape.png", "sub/card.png", "sub\\card.png", "C:card.png", "NUL.png", "a?.png"):
            self.save("index.json", [dict(self.card, filename=name)])
            with self.assertRaises(ValueError):
                cards.selected(self.root, [])

    def test_bad_id(self):
        self.save("index.json", [dict(self.card, id="../sample")])
        with self.assertRaises(ValueError):
            cards.selected(self.root, [])

    def test_no_marker(self):
        with self.assertRaisesRegex(ValueError, "Missing"):
            cards.stage(self.root, [self.card], self.root, None)

    def test_invalid_isolation_marker(self):
        base = self.isolate("server")
        for value in (str(uuid.UUID(int=0)), uuid.uuid4().hex, "garbage"):
            (base / ".mtb-isolated").write_text(value, encoding="ascii")
            with self.assertRaises(ValueError):
                cards.stage(self.root, [self.card], base, None)
            self.assertFalse((base / "mtb-qz").exists())

    def test_separate_instances(self):
        base = self.isolate("server")
        with self.assertRaisesRegex(ValueError, "separate"):
            cards.stage(self.root, [self.card], base, base)

    def test_duplicate_filename(self):
        self.save("index.json", [self.card, dict(self.card, id="other", filename="SAMPLE-CARD.PNG")])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            cards.selected(self.root, None)

    def test_stage_exact_and_exclusive(self):
        client, server = self.isolate("client"), self.isolate("server")
        for _ in range(2):
            cards.stage(self.root, cards.selected(self.root, ["sample"]), server, client)
        file = client / "qz-architect/cards/sample-card.png"
        self.assertEqual(file.read_bytes(), b"sample")
        self.assertEqual((server / "mtb-qz/cards/sample.png").read_bytes(), b"sample")
        file.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            cards.stage(self.root, [self.card], server, client)
        self.assertEqual(file.read_bytes(), b"previous")

    def test_reject_modified(self):
        (self.root / "sample/original.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            cards.selected(self.root, None)

    def test_reject_changed_reference_files(self):
        for name in ("model", "mapping", "verification"):
            path = self.root / ("sample/" + name + ".json")
            before = path.read_bytes()
            path.write_bytes(before + b" ")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                cards.compare(self.root, self.card, self.report)
            path.write_bytes(before)
        (self.root / "index.json").write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            cards.selected(self.root, None)


if __name__ == "__main__":
    unittest.main()
