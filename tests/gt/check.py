"""Offline checks for the optional adapter against the pinned GT development artifacts."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "adapters/gt"))
sys.path.insert(0, str(ROOT / "sdk-python"))

from deps import prepare
from mtb import loads, validate


def check_jar(jar, sources):
    with zipfile.ZipFile(jar) as archive:
        if archive.testzip() is not None:
            raise ValueError(f"{jar.name}: corrupt archive")
        metadata = json.loads(archive.read("mcmod.info"))[0]
        if (metadata["modid"], metadata["version"], metadata["mcversion"]) != ("mtb_gt", "0.5.0", "1.7.10"):
            raise ValueError(f"{jar.name}: unexpected mod id or version")
        digest = sha256()
        for src in sorted(sources):
            digest.update(src.relative_to(ROOT).as_posix().encode() + b"\0" + src.read_bytes())
        if json.loads(archive.read("mtb/gt/build.json"))["sourceSha256"] != digest.hexdigest():
            raise ValueError(f"{jar.name}: source digest does not match the current adapter")
        for entry in archive.namelist():
            if entry.endswith(".class"):
                body = archive.read(entry)
                if (not entry.startswith("mtb/gt/") or body[:8] != bytes.fromhex("cafebabe00000034")
                        or b"net/minecraft/client/" in body or b"org/lwjgl/" in body):
                    raise ValueError(f"{jar.name}: unexpected class {entry}")
                if b"func_147438_o" in body:
                    raise ValueError(f"{jar.name}: tile access could create a missing entity in {entry}")
                if entry.startswith(("mtb/gt/GtPort", "mtb/gt/GtValues")) or entry == "mtb/gt/GtPower.class":
                    # Check exact method names as UTF-8 constants in deobfuscated and SRG forms.
                    banned = (b"canFill", b"canDrain", b"fill", b"drain", b"allowPutStack", b"allowPullStack",
                              b"canInsertItem", b"canExtractItem", b"func_102007_a", b"func_102008_b",
                              b"func_70299_a", b"func_70298_a", b"func_70296_d", b"injectEnergyUnits",
                              b"drainEnergyUnits", b"increaseStoredEnergyUnits", b"decreaseStoredEnergyUnits",
                              b"setFrontFacing", b"setActive", b"getTileEntity", b"markDirty")
                    for method in banned:
                        if b"\x01" + len(method).to_bytes(2, "big") + method in body:
                            raise ValueError(f"{jar.name}: unexpected transfer or mutation API in {entry}: {method!r}")
                if entry.startswith("mtb/gt/GtPower"):
                    for method in (b"injectEnergyUnits", b"setEUVar", b"setStoredEU", b"setActive", b"setFrontFacing",
                                   b"increaseStoredEnergyUnits", b"decreaseStoredEnergyUnits", b"onPostTick",
                                   b"onPreTick", b"checkRecipe", b"func_145845_h"):
                        if b"\x01" + len(method).to_bytes(2, "big") + method in body:
                            raise ValueError(f"{jar.name}: illegal power or tick override in {entry}: {method!r}")
        for name, members in {"GtAdapter": (b"field_150816_i",),
                              "GtFixture": (b"func_147439_a", b"placeBlockAt"),
                              "GtPower": (b"getStoredEnergy", b"getEUVar", b"getOutputSlot", b"func_70301_a"),
                              "GtPowerSetup": (b"placeBlockAt", b"getWithCharge", b"getInputSlot",
                                               b"func_102007_a", b"func_70299_a", b"onWrenchRightClick"),
                              "GtPorts": (b"func_94128_d", b"func_70302_i_", b"inputEnergyFrom", b"outputsEnergyTo",
                                          b"isLiquidInput"),
                              "GtPortRules": (b"mTier", b"mMainFacing", b"getCircuitSlot"),
                              "GtValues": (b"func_70302_i_", b"func_70301_a")}.items():
            bytecode = archive.read(f"mtb/gt/{name}.class")
            if any(member not in bytecode for member in members):
                raise ValueError(f"{jar.name}: missing SRG or Forge methods in {name}")
    print(jar.name, sha256(jar.read_bytes()).hexdigest(), "packaging, source and SRG checks OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, help="check the corresponding packaged adapter")
    args = parser.parse_args()
    cp = os.pathsep.join([str(ROOT / ".local/deps/*"), *map(str, prepare())])
    forge = ROOT / "platform/forge1710/src/main/java/mtb/forge"
    adapter = ROOT / "adapters/gt/src/main/java"
    if args.jar:
        check_jar(args.jar, adapter.rglob("*.java"))
    subprocess.run([sys.executable, "-B", str(ROOT / "tests/gt/test_ports.py")], cwd=ROOT, timeout=30, check=True)
    subprocess.run([sys.executable, "-B", str(ROOT / "tests/gt/test_power.py")], cwd=ROOT, timeout=30, check=True)
    subprocess.run([sys.executable, "-B", str(ROOT / "tests/gt/test_faults.py")], cwd=ROOT, timeout=30, check=True)
    units = [
        *(ROOT / "core/src/main/java").rglob("*.java"),
        *forge.rglob("*.java"),
        *adapter.rglob("*.java"),
        *(ROOT / "tests/gt").glob("*.java"),
    ]
    with tempfile.TemporaryDirectory(dir=ROOT / ".local/gt") as target:
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                        "-sourcepath", str(adapter), "-cp", cp, "-d", target, *map(str, units)],
                       cwd=ROOT, timeout=120, check=True)
        for enabled in ("false", "true"):
            subprocess.run(["java", f"-Dmtb.gt.fixture={enabled}", "-cp", target + os.pathsep + cp,
                            "mtb.gt.GtChecks", str(ROOT)], cwd=target, timeout=60, check=True)
    for path in sorted((ROOT / "scenarios/gt").glob("*.json")):
        task = validate(loads(path.read_bytes()))["taskId"]
        if task != f"gt-smoke.{path.stem}":
            raise ValueError(f"{path.name}: inconsistent task id")
        print(task, "SDK contract OK")


if __name__ == "__main__":
    main()
