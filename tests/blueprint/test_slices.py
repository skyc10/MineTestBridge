"""Clock policy checks and assertions on the packaged, remapped native fixture."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import __version__


class BlueprintSliceTest(unittest.TestCase):
    def test_synthetic_clock(self):
        src = ROOT / "platform/forge1710/src/main/java/mtb/forge/BlueprintSlice.java"
        with tempfile.TemporaryDirectory() as work:
            subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none", "-d", work, src,
                            Path(__file__).with_name("SliceChecks.java")], check=True, timeout=60)
            text = subprocess.check_output(["java", "-cp", work, "mtb.forge.SliceChecks"], text=True, timeout=30)
        self.assertIn("writes=10148,2540 reads=425,110", text)

    def test_packaged_uses_vanilla_placement_and_real_ticks(self):
        jar = ROOT / f"dist/MineTestBridge-{__version__}.jar"
        if not jar.is_file():
            self.skipTest("build main module to inspect bytecode")
        with zipfile.ZipFile(jar) as archive:
            body = archive.read("mtb/forge/BlueprintOps$Job.class")
            timing = archive.read("mtb/forge/BlueprintOps$Timing.class")
        for token in (b"func_147465_d", b"func_72855_b", b"func_71259_af", b"func_71233_x", b"field_71311_j",
                      b"mtb/forge/BlueprintSlice", b"PERMISSION_DENIED", b"PLACEMENT_FAILED", b"OCCUPIED"):
            self.assertIn(token, body, str(token))
        for token in (b"mtb.blueprint.throughput", b"priorServerTicks", b"widerSlices", b"phases", b"sliceLoad"):
            self.assertIn(token, timing, str(token))


if __name__ == "__main__":
    unittest.main()
