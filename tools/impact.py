"""Plan local offline checks against a Git commit. Never builds or starts Minecraft."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess


UNITS = ("core", "python", "ops", "blueprint", "qz", "client", "gt", "actor", "mcp", "fixtures")
RULES = {
    ("tests/python/", "mcp-server/"): ("python", "mcp"),
    ("tests/ops/", "tools/audit_lab.py", "tools/cloud.py", "tools/lab.py", "tools/timings.py",
     "tools/diagnose.py", "tools/dashboard.py", "tools/freeze.py"): ("ops",),
    ("tools/spatial.py",): ("ops", "blueprint"),
    ("scenarios/industry/",): ("python", "actor", "ops"),
    ("scenarios/time/",): ("python", "ops"),
    ("tests/actors/", "scenarios/actors/"): ("actor",),
    ("tests/blueprint/", "adapters/blueprint/", "scenarios/blueprint/"):
        ("blueprint", "ops", "qz", "fixtures"),
    ("adapters/qz/", "tests/qz/", "scenarios/qz/"): ("qz", "fixtures", "client"),
    ("adapters/gt/", "tests/gt/", "scenarios/gt/"): ("gt",),
    ("adapters/gt-client/", "tests/gt-client/", "scenarios/gt-client/"): ("gt", "client", "python"),
    ("client/forge1710/", "tests/client/", "scenarios/client/"):
        ("client", "actor", "python", "ops", "gt", "qz", "fixtures"),
}


def plan(paths: list[str]) -> dict:
    """Conservative path rules. Base checks and the core suite always run."""
    selected = {"core"}
    reasons = {"mandatory"}
    paths = {path.replace("\\", "/") for path in paths}
    for path in paths:
        if any(part in ("", ".", "..") for part in path.split("/")):
            reasons.add("invalid-path")
            selected.update(UNITS)
        elif path in ("README.md", "AGENTS.md", "DEVLOG.md") or (
                path.startswith("docs/") and path.endswith(".md")):
            reasons.add("documentation")
        else:
            for prefixes, units in RULES.items():
                matched = next((p for p in prefixes if path == p or (p.endswith("/") and path.startswith(p))), None)
                if matched:
                    selected.update(units)
                    reasons.add(matched)
                    break
            else:
                selected.update(UNITS)
                reasons.add("shared-or-unknown")
    return {"units": [u for u in UNITS if u in selected],
            "notSelected": [u for u in UNITS if u not in selected],
            "full": len(selected) == len(UNITS), "pathCount": len(paths), "reasons": sorted(reasons)}


def checkout_plan(root: Path, since: str) -> dict:
    if not (root / ".git").exists():
        raise ValueError("Expected a Git checkout root")
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]*(?:[~^][0-9]*)*", since):
        raise ValueError("Expected a local commit, branch or tag")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")

    def git(*args):
        result = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                                cwd=root, env=env, capture_output=True, timeout=60)
        if result.returncode:
            raise ValueError("Cannot read local Git history or changes. Check --since or omit it.")
        return result.stdout

    def resolve(ref):
        return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode("ascii").strip()

    base, head = resolve(since), resolve("HEAD")
    # Keep index and worktree changes separate even if opposite edits cancel.
    diff = ("diff", "-z", "--name-only", "--no-renames", "--no-ext-diff", "--no-textconv")
    sources = [git(*diff, base, head, "--"), git(*diff, "--cached", head, "--"),
               git(*diff, "--"), git("ls-files", "-z", "--others", "--exclude-standard", "--")]
    paths = [os.fsdecode(name) for data in sources for name in data.split(b"\0") if name]
    return {**plan(paths), "baseCommit": base, "headCommit": head}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", required=True, help="Local Git base commit")
    args = parser.parse_args()
    try:
        print(json.dumps(checkout_plan(Path(__file__).resolve().parents[1], args.since), indent=2))
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
