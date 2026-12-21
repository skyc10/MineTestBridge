"""Run client-only offline checks against Java 8 APIs and Gson, no game required."""
import argparse
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "client/forge1710/src/main/java/mtb/client"
TESTS = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gson", type=Path, default=ROOT / ".local/deps/gson-2.2.4.jar")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        sources = [SRC / "Wire.java", SRC / "HotbarPlan.java", *sorted((SRC / "api").glob("*.java")),
                   SRC / "server/ChestSlotPage.java", TESTS / "ChestSlotPageChecks.java",
                   SRC / "server/ParallelChecks.java", SRC / "server/FrameBarrier.java", TESTS / "FrameBarrierChecks.java",
                   SRC / "server/WorldEndHistory.java", TESTS / "WorldEndChecks.java",
                   SRC / "server/DisconnectPlan.java", SRC / "TickHistory.java",
                   SRC / "visual/FrameSeries.java", SRC / "visual/PngWriter.java",
                   SRC / "visual/RendererProbe.java", SRC / "visual/CaptureSession.java", TESTS / "ClientChecks.java"]
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                        "-cp", str(args.gson.resolve()), "-d", work, *map(str, sources)], check=True)
        subprocess.run(["java", "-Djava.awt.headless=true", "-cp", os.pathsep.join([work, str(args.gson.resolve())]),
                        "mtb.client.visual.ClientChecks", work], check=True)
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(TESTS), "-v"], check=True)


if __name__ == "__main__":
    main()
