"""Import exact build inputs from an existing, licensed RFG environment. No Gradle task or network."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile

ROOT=Path(__file__).resolve().parents[1]
DEPS=ROOT/".local/deps"
COORDS={
    "authlib":("com.mojang","1.5.21"),
    "commons-lang3":("org.apache.commons","3.3.2"),
    "gson":("com.google.code.gson","2.2.4"),
    "guava":("com.google.guava","17.0"),
    "launchwrapper":("net.minecraft","1.12"),
    "log4j-api":("org.apache.logging.log4j","2.0-beta9-fixed"),
    "lwjgl":("org.lwjgl.lwjgl","2.9.4-nightly-20150209"),
    "netty-all":("io.netty","4.0.10.Final"),
    **{artifact:("org.ow2.asm","9.10.1") for artifact in ("asm","asm-commons","asm-tree")},
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def sources(args):
    cache=args.gradle_home/"caches" if args.gradle_home else None
    if args.rfg:
        yield "forge-dev.jar", args.rfg/"recompiled_minecraft-1.7.10.jar"
    if cache:
        yield "mcp-srg.srg",cache/"minecraft/net/minecraftforge/forge/1.7.10-10.13.4.1614-1.7.10/unpacked/srgs/mcp-srg.srg"
        for name,(group,version) in COORDS.items():
            jar=f"{name}-{version}.jar"
            for p in (cache/"modules-2/files-2.1"/group/name/version).glob("*/"+jar):
                yield jar,p


def stage(args):
    lock=json.loads((ROOT/"tools/deps.lock.json").read_bytes())
    choices={k:[] for k in lock}
    for name,p in sources(args):
        choices[name].append(p)
    for folder in args.from_directory:
        for name,targets in choices.items():
            targets.append(folder/name)
    if args.output.absolute()!=args.output.resolve() or not args.output.resolve().is_relative_to(ROOT):
        raise ValueError("Use an unlinked output under the MTB project")
    args.output.mkdir(mode=0o700,parents=True,exist_ok=True)
    missing=[]
    with tempfile.TemporaryDirectory(dir=args.output) as tmp:
        for name,expected in lock.items():
            target=args.output/name
            if target.is_symlink() or target.exists() and digest(target)!=expected:
                raise ValueError(f"{name} already exists with a different digest or unsafe file type")
            if not target.is_file():
                for path in choices[name]:
                    if not path.is_file() or path.is_symlink() or digest(path)!=expected:
                        continue
                    candidate=Path(tmp)/name
                    candidate.write_bytes(path.read_bytes())
                    if digest(candidate)!=expected:
                        raise ValueError("Input changed during copy")
                    target.hardlink_to(candidate)
                    break
            if not target.is_file():
                missing.append(name)
            else:
                print(expected,name)
    if missing:
        raise SystemExit("Missing exact build inputs: "+", ".join(missing))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rfg",type=Path,help="Existing build/rfg output directory")
    p.add_argument("--gradle-home",type=Path,help="Gradle user home with the RFG and Maven caches")
    p.add_argument("--from-directory",type=Path,action="append",default=[],help="Optional additional flat input directory")
    p.add_argument("--output",type=Path,default=DEPS)
    stage(p.parse_args())
