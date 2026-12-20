"""Compile GT client code, run offline guard tests and optionally check the reobfuscated JAR."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from evidence import ROOT, TEMPLATES, require
from mtb import loads, validate
sys.path.insert(0, str(ROOT / "adapters/gt"))
from deps import prepare

SOURCES = ROOT / "adapters/gt-client/src/main/java"
TESTS = Path(__file__).resolve().parent


def check_class(entry, body):
    require(entry.startswith("mtb/gtclient/") and body[:8] == bytes.fromhex("cafebabe00000034"),
            "Unexpected bundled class or version " + entry)
    forbidden = [b"java/awt/", b"org/lwjgl/", b"java/lang/reflect/", b"java/io/File", b"java/net/",
                 b"windowClick", b"func_78753_a", b"func_147438_o", b"getTileEntity", b"setInventorySlotContents",
                 b"func_70299_a", b"setStoredEU", b"setEUVar", b"setActive", b"setProgress", b"setBlock", b"openGui"]
    if "/visual/" not in entry:
        forbidden += [b"net/minecraft/client/", b"mtb/client/visual/", b"mtb/gtclient/visual/"]
    if "/server/" not in entry:
        forbidden += [b"mtb/forge/", b"mtb/core/", b"mtb/client/server/", b"mtb/gtclient/server/"]
    for token in forbidden:
        require(token not in body, f"Unexpected {token!r} in {entry}")


def check_jar(jar):
    prefix = "mtb/gtclient/"
    with zipfile.ZipFile(jar) as archive:
        require(archive.testzip() is None and len(set(archive.namelist())) == len(archive.namelist()),
                "Corrupt or ambiguous archive")
        metadata = loads(archive.read("mcmod.info"))[0]
        require((metadata["modid"], metadata["version"], metadata["mcversion"]) == ("mtb_gtclient", "0.1.0", "1.7.10"),
                "Unexpected mod identity")
        digest = sha256()
        for src in sorted(SOURCES.rglob("*.java")):
            digest.update(src.relative_to(ROOT).as_posix().encode() + b"\0" + src.read_bytes())
        require(loads(archive.read(prefix + "build.json"))["sourceSha256"] == digest.hexdigest(),
                "Adapter source digest does not match the JAR")
        for entry in archive.namelist():
            if entry.endswith(".class"):
                check_class(entry, archive.read(entry))
        markers = {"server/FurnaceAdapter": (b"func_70301_a", b"func_72933_a", b"ClientRelay"),
                   "visual/FurnaceAction": (b"func_78760_a", b"func_71053_j", b"onPlayerInteract"),
                   "visual/PanelReader": (b"getLocalName", b"getCurrentProgress"),
                   "Furnace": (b"field_150816_i", b"getGuiData")}
        for name, tokens in markers.items():
            body = archive.read(prefix + name + ".class")
            require(all(t in body for t in tokens), "Missing SRG or API markers in " + name)
    print(jar.name, sha256(jar.read_bytes()).hexdigest(), "packaging, source and SRG checks OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, help="check the corresponding packaged adapter")
    args = parser.parse_args()
    if args.jar:
        check_jar(args.jar)
    subprocess.run([sys.executable, "-B", str(TESTS / "test_evidence.py")], cwd=ROOT, timeout=30, check=True)
    for path in sorted(TEMPLATES.glob("*.json")):
        task = validate(loads(path.read_bytes()))["taskId"]
        require(task == "gtview." + path.stem, f"{path.name} has an unexpected task ID")
        print(task, "SDK contract OK")
    modules = ("core", "platform/forge1710", "client/forge1710", "adapters/gt-client")
    units = [p for module in modules for p in (ROOT / module / "src/main/java").rglob("*.java")]
    cp = os.pathsep.join([str(ROOT / ".local/deps/*"), *map(str, prepare())])
    work = TESTS / "build"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as target:
        subprocess.run(["javac", "-J-Dfile.encoding=UTF-8", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                        "-sourcepath", target, "-cp", cp, "-d", target, *map(str, units), str(TESTS / "FurnaceChecks.java")],
                       cwd=target, timeout=120, check=True)
        for src in SOURCES.rglob("*.java"):
            entry = src.relative_to(SOURCES).with_suffix(".class")
            check_class(entry.as_posix(), (Path(target) / entry).read_bytes())
        subprocess.run(["java", "-cp", target + os.pathsep + cp, "mtb.gtclient.server.FurnaceChecks", str(ROOT)],
                       cwd=target, timeout=60, check=True)


if __name__ == "__main__":
    main()
