"""Package a clean, locally committed MTB candidate with its corresponding source.
No game, network installation, private fixtures, user settings or upstream JARs.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import zipfile

from build import DIST, MODS, ROOT, VERSION, add, provenance, sha
from check import artifacts
from contract import generate
from api_catalog import generate as api_docs

MODULES = {"adapters","client","core","docs","mcp-server","platform","protocol","scenarios",
           "sdk-python","tests","tools"}
TOP = {"README.md","DEVLOG.md","AGENTS.md","COPYING","LICENSE",".gitattributes",".gitignore",
       "tests/actors/native/EmptyRecipes.java.in"}
SOURCE_TYPES = {".md",".java",".py",".json",".toml",".info"}
WHEELS = {f"{package}-{VERSION}-py3-none-any.whl" for package in ("minetestbridge","minetestbridge_mcp")}
JARS = {f"dist/{filename}-{VERSION}.jar" for filename,_ in MODS.values()}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources(commit):
    # Use committed blobs only. No path guesses, ignored caches or stale build trees.
    raw = subprocess.check_output(["git","archive","--format=zip",commit],cwd=ROOT)
    files = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for record in archive.infolist():
            if record.is_dir():
                continue
            path = PurePosixPath(record.filename)
            require(path.name and not path.is_absolute() and ".." not in path.parts
                    and not set(path.parts).intersection({".local","private","runtime","build","dist","__pycache__"})
                    and (str(path) in TOP or path.parts[0] in MODULES and path.suffix in SOURCE_TYPES),
                    f"Review release inputs: {path}")
            require((record.external_attr >> 16) & 0o170000 != 0o120000, "No linked release inputs")
            blob = archive.read(record)
            blob.decode("utf-8")
            files[str(path)] = blob
    require(TOP <= files.keys(), "Missing project or license file")
    return files


def build_wheels(staged, output, files):
    require(version("setuptools") == "81.0.0", "Use the locked setuptools 81.0.0")
    for name, body in files.items():
        if name.startswith(("sdk-python/","mcp-server/","protocol/")):
            path = staged / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
    subprocess.run([sys.executable,"-m","pip","--disable-pip-version-check","wheel",
                    "--no-cache-dir","--no-build-isolation","--no-index","--no-deps",
                    "--wheel-dir",str(output),"./sdk-python","./mcp-server"],cwd=staged,check=True,
                   env={**os.environ,"SOURCE_DATE_EPOCH":"1797724800","PYTHONUTF8":"1"})
    require({p.name for p in output.iterdir()} == WHEELS,"Unexpected wheel set")
    for p in output.iterdir():
        with zipfile.ZipFile(p) as wheel:
            require(not wheel.testzip(), "Broken wheel")
            package, folder = (("mtb_mcp","mcp-server") if "_mcp-" in p.name else ("mtb","sdk-python"))
            expected = {key.split("/",1)[1]:blob for key,blob in files.items()
                        if key.startswith(f"{folder}/{package}/") and key.endswith(".py")}
            if package == "mtb":
                expected["mtb/actions.json"] = files["protocol/actions.json"]
            actual = {name:wheel.read(name) for name in wheel.namelist() if ".dist-info/" not in name}
            require(actual == expected,"Wheel source or action catalog mismatch: "+p.name)


def verify(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        require(len(names)==len(set(names)) and not archive.testzip(),"Damaged or repeated ZIP entry")
        sums = {}
        for row in archive.read("SHA256SUMS").decode().splitlines():
            checksum, name = row.split("  ",1)
            require(name not in sums and digest(archive.read(name))==checksum,"Mismatched file "+name)
            sums[name]=checksum
        require(set(sums)==set(names)-{"SHA256SUMS"},"Incomplete file manifest")
        meta=json.loads(archive.read("RELEASE.json"))
        for key in ("sources","artifacts"):
            require(all(sums[name]==value for name,value in meta[key].items()), "Mismatched "+key)
        require(set(sums)==set(meta["sources"])|set(meta["artifacts"])|{"RELEASE.json"},"Unexpected payload")
        require(set(meta["artifacts"])==JARS|{f"wheels/{w}" for w in WHEELS},
                "Expected seven JARs and two wheels")
        for key,(filename,_) in MODS.items():
            path_in_jar = "mtb/build.json" if key=="main" else f"mtb/{key}/build.json"
            with zipfile.ZipFile(io.BytesIO(archive.read(f"dist/{filename}-{VERSION}.jar"))) as jar:
                details = json.loads(jar.read(path_in_jar))
                require(details["sourceCommit"]==meta["sourceCommit"] and details["sourceDirty"] is False
                        and details["version"]==meta["version"]==VERSION, "Mismatched JAR build "+key)
    return meta


def publish(path, dest):
    if dest.exists():
        require(dest.is_file() and not dest.is_symlink() and sha(path)==sha(dest),
                f"{dest.name} exists with different bytes. Keep earlier builds separate.")
        return
    dest.hardlink_to(path)


def release():
    require((ROOT/".git").exists(), "Package in a Git checkout")
    generate(check=True)
    api_docs(check=True)
    origin=provenance()
    require(not origin["sourceDirty"],"Commit the release tree before packaging")
    commit=origin["sourceCommit"]
    files=sources(commit)
    for path,blob in files.items():
        if path.startswith(("core/","platform/","client/","adapters/","tools/","protocol/")):
            require((ROOT/path).read_bytes()==blob,"Working build input differs from commit: "+path)
    subprocess.run([sys.executable,"-B","tools/build.py","--with","all"],cwd=ROOT,check=True)
    jars=artifacts()
    for name,meta in jars.items():
        require(meta["sourceCommit"]==commit and meta["sourceDirty"] is False and meta["version"]==VERSION,
                "Unexpected JAR provenance: "+name)
    with tempfile.TemporaryDirectory(dir=ROOT/"build") as temp:
        work = Path(temp)
        build_wheels(work, work/"wheels", files)
        payload = {"dist/"+name:(DIST/name).read_bytes() for name in jars}
        payload.update({"wheels/"+name:(work/"wheels"/name).read_bytes() for name in WHEELS})
        require(all(digest(payload["dist/"+name])==row["sha256"] for name,row in jars.items()),"JAR changed")
        meta = {"project":"MineTestBridge","version":VERSION,"protocol":"1.0","stage":"next-preview",
                "liveVerification":"PENDING","sourceCommit":commit,"license":"LGPL-3.0-only",
                "target":{"minecraft":"1.7.10","forge":"10.13.4.1614","gtnh":"2.9.3"},
                "instructions":"docs/tests/0.4.0-修订复测.md","fullSuite":"docs/tests/Gemini-复测任务.md","handoff":"docs/BioTech联调.md",
                "sources":{k:digest(v) for k,v in files.items()},
                "artifacts":{k:digest(v) for k,v in payload.items()}}
        require({meta["instructions"],meta["fullSuite"],meta["handoff"]}<=files.keys(),"Missing handoff")
        files.update(payload)
        files["RELEASE.json"]=(json.dumps(meta,sort_keys=True,indent=2,ensure_ascii=False)+"\n").encode()
        files["SHA256SUMS"]="".join(f"{digest(blob)}  {name}\n" for name,blob in sorted(files.items())).encode()
        output=work/f"MineTestBridge-{VERSION}-next-{commit[:12]}.zip"
        with zipfile.ZipFile(output,"w") as archive:
            for name,body in sorted(files.items()):
                add(archive,name,body)
        require(verify(output)==meta and provenance()==origin,"Source or package changed")
        outer=output.with_suffix(".zip.sha256")
        outer.write_bytes(f"{sha(output)}  {output.name}\n".encode())
        # Keep each candidate immutable, even when the version number has not changed.
        wheel_dir=DIST/"wheels"
        wheel_dir.mkdir(exist_ok=True)
        for name in WHEELS:
            publish(work/"wheels"/name,wheel_dir/name)
        publish(output,DIST/output.name)
        publish(outer,DIST/outer.name)
        print(outer.read_text().strip())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",type=Path,help="Verify an existing candidate only, without building")
    args=parser.parse_args()
    if args.verify:
        info=verify(args.verify)
        print(json.dumps({key:info[key] for key in ("stage","sourceCommit","artifacts")},indent=2))
    else:
        release()
