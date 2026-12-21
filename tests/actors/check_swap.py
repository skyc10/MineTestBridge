"""Run 1.7.10's actual number-key algorithm in a separate JVM with in-memory inventories."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/actors/native"


def classpath(paths):
    return os.pathsep.join(map(str, paths))


def main():
    pinned = json.loads((ROOT / "tools/deps.lock.json").read_bytes())
    jars = []
    for name, digest in pinned.items():
        if not name.endswith(".jar") or name.startswith("asm-"):
            continue
        path = ROOT / ".local/deps" / name
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected dependency: {name}")
        jars.append(path)
    sources = [ROOT / "platform/forge1710/src/main/java", ROOT / "core/src/main/java"]
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="swap-", dir=ROOT / "build") as directory:
        tmp = Path(directory)
        # Keep the no-recipes test double out of every production source tree and class path.
        shim = tmp / "CraftingManager.java"
        shim.write_bytes((FIXTURE / "EmptyRecipes.java.in").read_bytes())
        classes = tmp / "classes"
        classes.mkdir()
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-proc:none",
                        "-cp", classpath(jars), "-sourcepath", classpath(sources), "-d", classes,
                        shim, FIXTURE / "NativeSwapCheck.java"], cwd=tmp, check=True, timeout=100)
        shadowed = [p.relative_to(classes).as_posix() for p in (classes / "net").rglob("*.class")]
        if shadowed != ["net/minecraft/item/crafting/CraftingManager.class"]:
            raise ValueError(f"Unexpected test doubles: {shadowed}")
        subprocess.run(["java", "-cp", classpath([classes, *jars]), "mtb.forge.NativeSwapCheck"],
                       cwd=tmp, check=True, timeout=60)


if __name__ == "__main__":
    main()
