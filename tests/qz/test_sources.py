"""Compile the same slot selector as production against the pinned Qz release, without a game."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
QZ = ROOT / ".local/qz/qz_architect-0.1.0-beta3.jar"
GSON = ROOT / ".local/deps/gson-2.2.4.jar"
FIXTURES = ROOT / "private/MTB-v1/fixtures"


class SourceTest(unittest.TestCase):
    @unittest.skipUnless(QZ.is_file() and GSON.is_file() and shutil.which("javac") and shutil.which("java"),
                         "optional Qz host or Java toolchain absent")
    def test_upstream_slot_contract(self):
        for jar, expected in ((QZ, json.loads((ROOT / "adapters/qz/deps.lock.json").read_bytes())["base"]),
                              (GSON, json.loads((ROOT / "tools/deps.lock.json").read_bytes()))):
            self.assertEqual(hashlib.sha256(jar.read_bytes()).hexdigest(), expected[jar.name])
        with tempfile.TemporaryDirectory() as output:
            cp = os.pathsep.join(map(str, (QZ, GSON)))
            subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none", "-cp", cp, "-d", output,
                            ROOT / "adapters/qz/src/main/java/mtb/qz/SourceSlots.java",
                            ROOT / "adapters/qz/src/main/java/mtb/qz/CardData.java",
                            ROOT / "tests/qz/CheckSourceSlots.java"], check=True, timeout=60)
            args = []
            if (FIXTURES / "index.json").is_file():
                cards = {r["id"]: r["sha256"] for r in json.loads((FIXTURES / "index.json").read_bytes())}
                for code in ("T01", "T02"):
                    args.extend([FIXTURES / code / "original.png", cards[code]])
            result = subprocess.run(["java", "-cp", output + os.pathsep + cp, "mtb.qz.CheckSourceSlots", *args],
                                    check=True, stdout=subprocess.PIPE, timeout=30)
            self.assertIn(b"Qz Source and Page checks passed", result.stdout)
            if args:
                self.assertIn(b"37 slots, 19 stacks, 36..18 rejected, 35..17 accepted", result.stdout)
                self.assertIn(b"979 items in 19 stacks", result.stdout)
                self.assertIn(b"53 items in 9 stacks", result.stdout)


if __name__ == "__main__":
    unittest.main()
