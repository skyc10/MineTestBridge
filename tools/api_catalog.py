"""Refresh just the API table from the same fragments used by both runtimes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
HEADER = "| 操作 | 模式 | 必填参数与类型 | 选填参数与类型 |"


def render(text, actions):
    head, sep, body = text.partition(HEADER)
    if not sep or "\n\n" not in body:
        raise ValueError("Missing or incomplete API index")
    head, count = re.subn(r"下表共 [0-9]+ 项", f"下表共 {len(actions)} 项", head)
    if count != 1:
        raise ValueError("Missing operation count")
    rows = [HEADER, "| --- | --- | --- | --- |"]
    for op, spec in actions.items():
        def cell(which):
            return "、".join(f"`{key}` {kind}" for key,kind in spec[which].items()) or "—"
        rows.append(f"| `{op}` | {spec['mode']} | {cell('required')} | {cell('optional')} |")
    return head + "\n".join(rows) + "\n\n" + body.split("\n\n",1)[1]


def generate(check=False):
    target = ROOT / "docs/API.md"
    actions = json.loads((ROOT / "protocol/actions.json").read_bytes())
    original = target.read_text(encoding="utf-8")
    refreshed = render(original,actions)
    if refreshed != original:
        if check:
            raise SystemExit("Stale API documentation. Run python tools/api_catalog.py")
        target.write_text(refreshed,encoding="utf-8",newline="\n")
    print(f"API catalog: {len(actions)} operations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    generate(parser.parse_args().check)
