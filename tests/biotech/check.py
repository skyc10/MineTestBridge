"""Offline guards for a separately installed, side-isolated manual adapter."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import BridgeError, loads, validate


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def packaged(path):
    digest = sha256()
    for src in sorted((ROOT / "adapters/biotech/src/main/java").rglob("*.java")):
        digest.update(src.relative_to(ROOT).as_posix().encode() + b"\0" + src.read_bytes())
    with zipfile.ZipFile(path) as jar:
        require(not jar.testzip() and len(set(jar.namelist())) == len(jar.namelist()), "Broken JAR")
        metadata = loads(jar.read("mcmod.info"))[0]
        require((metadata["modid"], metadata["version"], metadata["mcversion"]) ==
                ("mtb_biotech", "0.5.0", "1.7.10"), "Wrong identity")
        require(loads(jar.read("mtb/biotech/build.json"))["sourceSha256"] == digest.hexdigest(), "Stale build")
        for name in jar.namelist():
            if not name.endswith(".class"):
                continue
            body = jar.read(name)
            require(name.startswith("mtb/biotech/") and body[:8] == bytes.fromhex("cafebabe00000034"),
                    "Unexpected class " + name)
            banned = [b"java/lang/reflect/", b"java/io/File", b"java/net/", b"java/awt/", b"org/lwjgl/",
                      b"callSyncedAction", b"setStringValue", b"executeCommand", b"func_71556_a", b"openGui",
                      b"windowClick", b"func_78753_a", b"setInventorySlotContents", b"func_70299_a"]
            if "/visual/" not in name:
                banned += [b"net/minecraft/client/", b"mtb/biotech/visual/"]
            if "/server/" not in name:
                banned += [b"mtb/forge/", b"mtb/core/", b"mtb/client/server/", b"mtb/biotech/server/"]
            require(not any(item in body for item in banned), "Unsafe dependency " + name)
        client = jar.read("mtb/biotech/visual/ManualAction.class")
        server = jar.read("mtb/biotech/server/ManualAdapter.class")
        require(all(p in client for p in (b"/biobook", b"func_71165_d", b"func_82879_c", b"func_71053_j",
                                          b"onMousePressed")), "Missing manual client controls or mapping")
        require(all(p in server for p in (b"func_71187_D", b"func_71555_a", b"func_71519_b", b"ClientRelay")),
                "Missing manual command guards or mapping")
    print(path.name, sha256(path.read_bytes()).hexdigest(), "source, isolation and SRG checks OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path)
    args = parser.parse_args()
    if args.jar:
        packaged(args.jar)
    for name in ("manual", "tour"):
        scene = loads((ROOT / f"scenarios/biotech/{name}.json").read_bytes())
        require(validate(scene)["taskId"] == "bioread." + name, "Wrong task")
        step = next(s for s in scene["steps"] if s["op"] == "biotech.open")
        step["command"] = "/other"
        try:
            validate(scene)
        except BridgeError:
            pass
        else:
            raise ValueError("Unexpected free-form command input")
    tests = Path(__file__).resolve().parent
    work = tests / "build"
    work.mkdir(exist_ok=True)
    deps = [ROOT / ".local/deps/*", ROOT / ".local/gt/deps/ModularUI2-2.3.99-1.7.10-dev.jar"]
    sources = [p for module in ("core", "platform/forge1710", "client/forge1710", "adapters/biotech")
               for p in (ROOT / module / "src/main/java").rglob("*.java")]
    with tempfile.TemporaryDirectory(dir=work) as target:
        cp = os.pathsep.join(map(str, deps))
        subprocess.run(["javac", "-J-Dfile.encoding=UTF-8", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                        "-sourcepath", target, "-cp", cp, "-d", target, *map(str,sources), str(tests/"ManualChecks.java")],
                       cwd=target, timeout=120, check=True)
        subprocess.run(["java", "-cp", target + os.pathsep + cp, "mtb.biotech.ManualChecks"],
                       cwd=target, timeout=60, check=True)


if __name__ == "__main__":
    main()
