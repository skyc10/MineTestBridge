"""Build installable Java 8 Forge jars without sharing any Gradle daemon with a subject project."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import runpy
from pathlib import Path
import subprocess
import tempfile
import zipfile

from contract import generate

ROOT = Path(__file__).resolve().parents[1]
DEPS = ROOT / ".local/deps"
DIST = ROOT / "dist"
VERSION = "1.0.0"
MODS = {
    "main": ("MineTestBridge", ("core", "platform/forge1710")),
    "time": ("mtb_time", ("adapters/time",)),
    "sample": ("mtb_sample", ("adapters/sample",)),
    "client": ("mtb_client", ("client/forge1710",)),
    "gt": ("mtb_gt", ("adapters/gt",)),
    "gtclient": ("mtb_gtclient", ("adapters/gt-client",)),
    "biotech": ("mtb_biotech", ("adapters/biotech",)),
    "qz": ("mtb_qz", ("adapters/qz",)),
}


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def provenance():
    """Do not label uncommitted sources or an enclosing repository as a clean release."""
    if (ROOT / ".git").exists():
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8").strip()
        return {"sourceCommit": git("rev-parse","HEAD"),
                "sourceDirty": bool(git("status","--porcelain","--untracked-files=normal"))}
    # The source delivered in a release may be rebuilt without any git metadata.
    # Only give it the original commit identity if every source byte still matches.
    manifest = ROOT / "RELEASE.json"
    if not manifest.is_file():
        return {"sourceCommit":"unknown","sourceDirty":True}
    data = json.loads(manifest.read_bytes())
    tracked = data["sources"]
    if not tracked or not re.fullmatch(r"[a-f0-9]{40}", data["sourceCommit"]):
        raise ValueError("Invalid source release")
    for name,digest in tracked.items():
        p = ROOT / name
        if (p.resolve() != p or not p.is_relative_to(ROOT) or not p.is_file() or sha(p) != digest):
            return {"sourceCommit":data["sourceCommit"],"sourceDirty":True}
    actual = {f.relative_to(ROOT).as_posix() for _, folders in MODS.values()
              for folder in folders for f in (ROOT / folder / "src/main").rglob("*") if f.is_file()}
    return {"sourceCommit":data["sourceCommit"],"sourceDirty":bool(actual - set(tracked))}


def checked(cmd):
    subprocess.run(list(map(str, cmd)), cwd=ROOT, check=True)


def classpath(paths):
    return os.pathsep.join(map(str, paths))


def add(z, name, data):
    if name in z.namelist():
        raise ValueError(f"duplicate entry {name}")
    if not isinstance(data, bytes):
        data = (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))+"\n").encode()
    z.writestr(zipfile.ZipInfo(name, (2026, 12, 20, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)


def compile_java(files, dependencies, out):
    if not files:
        raise ValueError(f"Missing sources for {out.name}")
    out.mkdir(parents=True, exist_ok=True)
    empty = out.parent / "empty"
    empty.mkdir(exist_ok=True)
    args = ["--release", "8", "-encoding", "UTF-8", "-proc:none", "-g:source,lines",
            "-sourcepath", empty, "-cp", classpath(dependencies), "-d", out, *files]
    argfile = out.with_suffix(".args")
    argfile.write_text("\n".join('"' + str(p).replace("\\", "/") + '"' for p in args), encoding="utf-8")
    checked(["javac", "-J-Dfile.encoding=UTF-8", "-J-Duser.language=en", "@"+str(argfile)])


def build(selected, work):
    generate()
    lock = json.loads((ROOT / "tools/deps.lock.json").read_bytes())
    for name, digest in lock.items():
        path = DEPS / name
        if not path.is_file() or sha(path) != digest:
            raise ValueError(f"Missing or changed build input {name}. See docs/Build.md")
    libraries = [DEPS / name for name in lock if name.endswith(".jar") and not name.startswith("asm-")]
    asm = sorted(DEPS / name for name in lock if name.startswith("asm-"))
    compile_java([ROOT / "tools/Reobfuscate.java"], asm, work/"tools")
    origin = provenance()
    for module, (filename, folders) in MODS.items():
        if module not in selected:
            continue
        sources = sorted(f for folder in folders for f in (ROOT / folder / "src/main/java").rglob("*.java"))
        resources = [ROOT / folder / "src/main/resources" for folder in folders]
        paths = libraries.copy()
        if module != "main":
            paths.append(work/"main")
        if module == "time":
            paths.extend(asm)
        if module == "gtclient":
            paths.extend([work/"client", work/"gt"])
        if module in {"gt", "gtclient"}:
            paths.extend(runpy.run_path(str(ROOT / "adapters/gt/deps.py"))["prepare"]())
        if module == "biotech":
            paths.append(work/"client")
            paths.extend(p for p in runpy.run_path(str(ROOT/"adapters/gt/deps.py"))["prepare"]()
                         if p.name.startswith("ModularUI2-"))
        if module == "qz":
            paths.append(work/"client")
            paths.extend(runpy.run_path(str(ROOT/"adapters/qz/check_deps.py"))["compile_paths"]())
        classes = work / module
        output = work / (module + "-srg")
        compile_java(sources, paths, classes)
        checked(["java", "-cp", classpath([work/"tools", *asm, classes, *paths]), "Reobfuscate",
                 DEPS/"mcp-srg.srg", classes, output])
        jar = work / f"{filename}-{VERSION}.jar"
        with zipfile.ZipFile(jar,"w") as z:
            # GTNH JarJar 0.4.1 accesses a private FML field when ModSide is present.
            # The transformer is opt-in and the mod checks physical server side at init.
            plugin = ("FMLCorePlugin: mtb.time.hook.Plugin\r\nFMLCorePluginContainsFMLMod: true\r\n"
                      if module == "time" else "")
            add(z,"META-INF/MANIFEST.MF", f"Manifest-Version: 1.0\r\nImplementation-Version: {VERSION}\r\n{plugin}\r\n".encode("ascii"))
            for base in [output, *resources]:
                for f in sorted(base.rglob("*")):
                    if f.is_file():
                        add(z,f.relative_to(base).as_posix(),f.read_bytes())
            source_hash = hashlib.sha256()
            for f in sources:
                source_hash.update(f.relative_to(ROOT).as_posix().encode() + b"\0" + f.read_bytes())
            build_info = {"version":VERSION, **origin, "sourceSha256":source_hash.hexdigest(),
                          "mappings":"stable_12","target":"1.7.10-10.13.4.1614"}
            add(z,"mtb/build.json" if module == "main" else f"mtb/{module}/build.json",build_info)
            if module == "main":
                add(z,"mtb/actions.json",(ROOT/"protocol/actions.json").read_bytes())
                native = {}
                for part in ["base", "actors", "blueprint"]:
                    native.update(json.loads((ROOT/f"protocol/{part}.json").read_bytes()))
                add(z,"mtb/native.json",native)
        with zipfile.ZipFile(jar) as z:
            if z.testzip():
                raise ValueError("Invalid JAR")
            if module == "main":
                if b"func_147359_a" not in z.read("mtb/forge/ActorConnection.class"):
                    raise ValueError("Failed to map inherited server connection override")
                for name in z.namelist():
                    if name.endswith(".class") and b"net/minecraft/client/" in z.read(name):
                        raise ValueError(f"Client reference in dedicated server: {name}")
        DIST.mkdir(exist_ok=True)
        dst = DIST / jar.name
        jar.replace(dst)
        print(f"{sha(dst)}  {dst.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with",dest="optional",nargs="*",choices=["all",*list(MODS)[1:]],default=[])
    args = parser.parse_args()
    selected = set(MODS) if "all" in args.optional else {"main",*args.optional}
    if "gtclient" in selected:
        selected.update({"client", "gt"})
    if selected & {"biotech","qz"}:
        selected.add("client")
    (ROOT/"build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/"build") as tmp:
        build(selected,Path(tmp))


if __name__ == "__main__":
    main()
