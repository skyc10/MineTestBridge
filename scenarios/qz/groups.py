"""Export or recheck predeclared P2 Qz batches. No game, queue, process, or shell calls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from suite import ROOT, schedule
from mtb.protocol import canonical, digest, valid_id
from evidence import check, raw, regular

# T01/T02 have dedicated projection/deficit/restart tests in qsmall and qagain.
SMALL = ("T03", "T04", *(f"T05-{i:02}" for i in range(1, 9)), "T06")
SEPARATE = ("T00", "A02", "T07", "C02", "C01", "A09")
CARDS = SMALL + SEPARATE


def layout(fixtures, cards=None, prefix="grid"):
    """Subset selection keeps original grid positions and never resumes from an old receipt."""
    selected = CARDS if cards is None else tuple(cards)
    check(selected and len(set(selected)) == len(selected) and set(selected) <= set(CARDS),
          "Choose distinct P2 cards. T01/T02 stay with qsmall.")
    check(valid_id(prefix) and len(prefix) <= 48, "Invalid launch prefix")
    groups, payload = [], {}
    for name, members in [("small", SMALL), *((code, (code,)) for code in SEPARATE)]:
        requested = [code for code in members if code in selected]
        if not requested:
            continue
        tag = prefix + "-" + name
        group = {"runId": tag, "cards": [], "tasks": []}
        for row, scenes in schedule(fixtures, "export-only", tag, cards=requested, mode="build", samples=40):
            code = row["card"]
            check(code in requested and code not in group["cards"], "Unexpected scheduled card")
            group["cards"].append(code)
            suffixes = ("-before", "", "-after") if code in ("C01", "A09") else ("",)
            check([s["requestId"] for s in scenes] == [code + "-build" + suffix for suffix in suffixes],
                  "Missing or misordered verification phases")
            for scene in scenes:
                filename = scene["requestId"] + ".json"
                check(filename not in payload and scene["runId"] == tag, "Duplicate or mismatched task")
                body = payload[filename] = canonical(scene)
                group["tasks"].append({"file": filename, "card": code, "taskId": tag + "." + scene["requestId"],
                                       "templateSha256": digest(body)})
        check(set(group["cards"]) == set(requested), "Grid is missing a card")
        groups.append(group)
    return {"scope": "P2_QZ_PLAN_ONLY", "samples": 40, "prefix": prefix, "cards": list(selected),
            "tasks": len(payload), "launches": len(groups), "launchesAvoided": len(selected) - len(groups),
            "groups": groups}, payload


def export(folder, fixtures, cards=None, prefix="grid"):
    plan, payload = layout(fixtures, cards, prefix)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, body in payload.items():
        with (folder / name).open("xb") as file:
            file.write(body)
    with (folder / "plan.json").open("xb") as file:
        file.write(canonical(plan))
    return plan


def verify(folder, fixtures, cards=None, prefix="grid"):
    # Regenerate from fixed inputs, never trust filenames or commands taken from the plan.
    plan, payload = layout(fixtures, cards, prefix)
    check(regular(folder, directory=True) and folder.resolve() == folder.absolute(), "Invalid batch root")
    check(raw(folder / "plan.json") == canonical(plan), "Batch plan differs from requested selection")
    check({f.name for f in folder.iterdir()} == set(payload) | {"plan.json"}, "Unexpected or missing batch file")
    for name, body in payload.items():
        check(raw(folder / name) == body, "Template differs from the original schedule: " + name)
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", type=Path, help="New private output directory")
    mode.add_argument("--verify", type=Path, help="Verify exactly this selection and all its template bytes")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--cards", nargs="+", help="Selected unstarted P2 Qz cards only")
    parser.add_argument("--prefix", default="grid")
    args = parser.parse_args()
    action = export if args.export else verify
    plan = action(args.export or args.verify, args.fixtures, args.cards, args.prefix)
    print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        sys.exit(f"Qz group plan failed: {exc}")
