"""Verify a trusted local commit in a new, retained detached Git worktree."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MODULES = {"main": "MineTestBridge", "time": "mtb_time", "sample": "mtb_sample", "gt": "mtb_gt",
           "client": "mtb_client", "gtclient": "mtb_gtclient", "qz": "mtb_qz", "biotech": "mtb_biotech"}
HANDOFF = "private/MTB-v1/"
INDEX = HANDOFF + "fixtures/hashes.json"
PINNED = {
    INDEX: "ac0347cd7c46375db3f79b653846f4678016ab143bbf3a7098295a2636142496",
    HANDOFF + "check_inputs.py": "7ce443d5b44f8808c241ac9f2423b2c203e413a9dece9604b41c5b79ccebf752",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "MTB_"))
           and k not in ("PYTHONPATH", "PYTHONHOME", "CLASSPATH")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0",
               GIT_NO_REPLACE_OBJECTS="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    return env


def git(root, *args):
    cmd = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull, *args]
    return subprocess.check_output(cmd, cwd=root, env=environment(), timeout=120).strip()


def resolve(root, sha):
    require(re.fullmatch(r"[a-fA-F0-9]{12,40}", sha), "Expected a 12-40 digit commit SHA")
    matches = git(root, "rev-parse", "--disambiguate=" + sha.lower()).decode("ascii").splitlines()
    require(len(matches) == 1 and git(root, "cat-file", "-t", matches[0]) == b"commit",
            "Missing, ambiguous or non-commit SHA")
    return matches[0]


def clean(tree, commit):
    require(git(tree, "rev-parse", "HEAD").decode("ascii") == commit and
            git(tree, "rev-parse", "--abbrev-ref", "HEAD") == b"HEAD" and
            not git(tree, "status", "--porcelain", "--untracked-files=all"),
            "Expected an unchanged detached checkout of the requested commit")


def direct(root, name, *, directory=False, create=False):
    path = root
    parts = name.split("/")
    for i, part in enumerate(parts):
        require(re.fullmatch(r"[A-Za-z0-9+_.-]+", part) and part not in (".", ".."),
                "Unsafe input component")
        path /= part
        folder = directory or i < len(parts) - 1
        if create and folder:
            path.mkdir(exist_ok=True)
        if create and not folder:
            break  # Caller exclusively creates the leaf.
        info = path.lstat()
        require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT and
                (stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
                "Indirect or special path: " + name)
    return path


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(tree, fixtures, *, cache=None):
    """Read the selected commit's locks without importing adapter code."""
    entries = {}

    def add(prefix, name, digest):
        require(re.fullmatch(r"(?:uilib/)?[+a-zA-Z0-9_.-]+\.(?:jar|srg|zip)", name) and
                re.fullmatch(r"[0-9a-f]{64}", digest), "Invalid dependency lock")
        entries[".local/" + prefix + "/" + name] = digest

    for name, digest in json.loads(direct(tree, "tools/deps.lock.json").read_bytes()).items():
        add("deps", name, digest)
    assignments = ast.parse(direct(tree, "adapters/gt/deps.py").read_bytes()).body
    lock, = [ast.literal_eval(node.value) for node in assignments if isinstance(node, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "LOCK" for t in node.targets)]
    for _, _, _, name, digest in lock:
        add("gt/deps", name, digest)
    qz = json.loads(direct(tree, "adapters/qz/deps.lock.json").read_bytes())
    for name, digest in qz["base"].items():
        if not name.startswith("+"):
            add("qz", name, digest)
    if fixtures:
        for name, digest in qz["historicalReader"].items():
            add("qz", name, digest)
        # tests/qz/test_deps.py exercises the original archive only with a complete cache.
        optional = {name: digest for group in ("base", "archives", "lwjgl3", "extensions")
                    for name, digest in qz.get(group, {}).items() if ".local/qz/" + name not in entries}
        if cache and optional:
            for name, digest in optional.items():
                add("qz", name, digest)
            try:
                for name in optional:
                    direct(cache, ".local/qz/" + name)
            except FileNotFoundError:
                for name in optional:
                    del entries[".local/qz/" + name]
        entries.update(PINNED)
    return entries


def copy_inputs(root, tree, fixtures):
    entries = manifest(tree, fixtures, cache=root)

    def copy(name, digest):
        origin = direct(root, name)
        target = direct(tree, name, create=True)
        with origin.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        require(sha(target) == digest, "Changed input: " + name)

    for name, digest in entries.items():
        copy(name, digest)
    if fixtures:
        # Expand only the byte-pinned, already copied handoff manifest.
        for rel, digest in json.loads((tree / INDEX).read_text("utf-8-sig")).items():
            name = HANDOFF + "fixtures/" + rel
            copy(name, digest)
            entries[name] = digest
    return entries


def verify_jars(tree, report, commit):
    artifacts = report["artifacts"]
    require(len(artifacts) == len(MODULES), "Missing or unexpected frozen artifacts")
    paths = {p.name for p in direct(tree, "dist", directory=True).glob("*.jar")}
    require(paths == set(artifacts), "Unexpected JAR inventory")
    result = {}
    versions = set()
    for module, prefix in MODULES.items():
        name, = [entry for entry in paths if entry.startswith(prefix + "-")]
        jar = direct(tree, "dist/" + name)
        with zipfile.ZipFile(jar) as archive:
            key = "mtb/build.json" if module == "main" else f"mtb/{module}/build.json"
            require(archive.namelist().count(key) == 1, "Missing or duplicate build metadata")
            meta = json.loads(archive.read(key))
        require(meta["sourceCommit"] == commit and meta["sourceDirty"] is False
                and re.fullmatch("[0-9a-f]{64}", meta["sourceSha256"])
                and name == prefix + "-" + meta["version"] + ".jar", "Wrong JAR origin: " + name)
        versions.add(meta["version"])
        result[name] = sha(jar)
        require(artifacts[name] == {**meta, "sha256": result[name]}, "JAR/report mismatch: " + name)
    require(len(versions) == 1, "Mixed JAR versions")
    return result


def freeze(root, args):
    require((root / ".git").exists(), "Expected a Git checkout root")
    commit = resolve(root, args.commit)
    base = resolve(root, args.since) if args.since is not None else None
    if args.mcp_python is not None:
        require(args.mcp_python.is_absolute() and args.mcp_python.is_file(),
                "Expected absolute path to the MCP Python interpreter")
    build = direct(root, "build", directory=True, create=True)
    tree = Path(tempfile.mkdtemp(prefix="verify-" + commit[:12] + "-", dir=build))
    print("Frozen worktree:", tree.relative_to(root), flush=True)
    git(root, "worktree", "add", "--detach", str(tree), commit)
    records = direct(tree, "build", directory=True, create=True)
    audit = {"commit": commit, "baseCommit": base, "verdict": "FAIL", "liveVerification": "NOT_RUN",
             "startedMs": int(time.time() * 1000), "jobs": args.jobs,
             "fixtures": args.with_fixtures, "mcp": bool(args.mcp_python)}
    with (records / "freeze.json").open("x", encoding="utf-8") as output:
        try:
            audit["stage"] = "inputs"
            clean(tree, commit)
            direct(tree, "tools/check.py")
            sources = copy_inputs(root, tree, args.with_fixtures)
            audit["inputs"] = sources
            clean(tree, commit)
            cmd = [sys.executable, "-B", "tools/check.py", "--out", "build/check.json", "--jobs", str(args.jobs)]
            if base:
                cmd.extend(["--since", base])
            if args.with_fixtures:
                cmd.append("--with-fixtures")
            if args.mcp_python:
                cmd.extend(["--mcp-python", str(args.mcp_python)])
            audit["stage"] = "check"
            subprocess.run(cmd, check=True, cwd=tree, env=environment())
            audit["stage"] = "provenance"
            clean(tree, commit)
            for name, expected in sources.items():
                require(sha(direct(tree, name)) == expected, "Input changed during checks: " + name)
            report = direct(tree, "build/check.json")
            result = json.loads(report.read_bytes())
            require(result["verdict"] == "PASS", "Offline checks failed")
            if base:
                require(result["selection"]["baseCommit"] == base and result["selection"]["headCommit"] == commit,
                        "Unexpected incremental base or head")
            audit.update(checkSha256=sha(report), artifacts=verify_jars(tree, result, commit),
                         scope=result.get("scope", "offline-all"), selection=result.get("selection"),
                         skips=result["skips"], verdict="PASS", stage="complete")
        finally:
            audit["endedMs"] = int(time.time() * 1000)
            json.dump(audit, output, indent=2, sort_keys=True)
    print("Frozen offline checks PASS", commit, audit["scope"], "skips", audit["skips"])
    return tree


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--commit", required=True, help="Trusted local commit SHA (12-40 hex digits)")
    parser.add_argument("--since", help="Local base commit SHA for incremental offline checks")
    parser.add_argument("--jobs", type=int, default=4, choices=range(1, 5))
    parser.add_argument("--with-fixtures", action="store_true")
    parser.add_argument("--mcp-python", type=Path)
    freeze(ROOT, parser.parse_args())


if __name__ == "__main__":
    main()
