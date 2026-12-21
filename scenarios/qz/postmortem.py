"""Inspect a stopped or unconfirmed Qz build on a retained test copy. Never resubmit the build."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import Bridge, Placement, ROOT, fixture, validate, validate_plan
from evidence import check, parsed, raw, regular
from progress import inspect_build
from mtb.protocol import canonical, check_task_id, loads, valid_id


def inspection(folder, fixtures, session, run_id, *, actor="alice"):
    """Read only fixed evidence filenames. No JSON step from the failed task is executed."""
    check_task_id(folder.name)
    check(regular(folder.parent, directory=True) and regular(folder, directory=True), "Missing task directory")
    recorded = raw(folder / "scenario.json")
    summary = parsed(folder / "summary.json", 64 * 1024**2)
    check(recorded and summary, "Preserve and reconcile an unfinished task before reinspection")
    old = loads(recorded)
    if (folder.name != summary["taskId"] or old["runId"] + "." + old["requestId"] != folder.name
            or summary["worldSession"] != old["worldSession"] or summary["worldSession"] == session
            or hashlib.sha256(recorded).hexdigest() != summary["sha256"]):
        raise ValueError("Expected intact original evidence in a different session")
    rows = {step["id"]: step for step in old["steps"]}
    if (rows["png"]["op"] != "qz.read" or rows["project"]["op"] != "qz.project"
            or rows["job"]["op"] != "qz.construct"):
        raise ValueError("Expected an original Qz build scenario")
    code = rows["png"]["card"]
    check(valid_id(code) and old["requestId"] == code + "-build", "Expected an original build task")
    plan = fixture(fixtures, code)
    if plan["sourceSha256"] != rows["png"]["sha256"]:
        raise ValueError("Original PNG differs from current model")
    stats = validate_plan(plan)
    if summary["verdict"] == "PASS":
        snapshot, phases = inspect_build(folder, fixtures, model=plan)
        check((snapshot["nextAction"] == "VERIFY_RETAINED_WORLD_ONLY" or snapshot.get("stoppedPhase") == "after")
              and phases["build"].digest == summary["sha256"] and phases["build"].summary == summary,
              "Only a missing or failed clearance scan allows reinspection of a completed build")
    else:
        check(summary["verdict"] in ("BLOCKED", "FAIL", "UNSUPPORTED"), "Expected interrupted construction")
    site = rows["project"]
    p = Placement(plan["size"], site["at"], rotation=site.get("rotation", 0), mirror=site.get("mirror", "none"),
                  anchor=site.get("anchor"))
    steps = [{"op": "blueprint.verify", "id": "scan", "load": True, **p.fields(), "plan": plan}]
    if "before" not in rows and "marker" not in rows:
        # A retained split site has no marker. Observe every cell including expected air.
        steps[0]["clearance"] = True
    if "marker" in rows:
        at = rows["marker"]["at"]
        if len(at) != 3 or not all(a <= b <= c for a, b, c in zip(p.origin, at, p.end)):
            raise ValueError("Recorded marker outside the verified site")
        steps.append({"id": "marker", "op": "world.get", "at": at})
    task = {"protocol": "1.0", "runId": run_id, "requestId": code + "-inspect", "worldSession": session,
            "actor": {"kind": "server_actor", "id": actor},
            "limits": {"ticks": 12000, "seconds": 720, "maxBlocks": stats["volume"] + len(steps) - 1,
                       "maxChunks": p.chunks},
            "requires": sorted({row["op"] for row in steps}), "steps": steps}
    validate(task)
    return task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Original failed task directory")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root", type=Path, help="MTB exchange of the restored incident copy")
    mode.add_argument("--export", type=Path, help="New file to inspect offline before submission")
    parser.add_argument("--session", default="export-only", help="Session for offline export")
    parser.add_argument("--run-id", help="Stable task prefix within the incident copy")
    parser.add_argument("--actor", default="alice")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    args = parser.parse_args()
    bridge = Bridge(args.root) if args.root else None
    session = args.session if bridge is None else bridge.status()["worldSession"]
    run_id = args.run_id or "inspect-" + session[:30]
    data = inspection(args.folder, args.fixtures, session, run_id, actor=args.actor)
    if args.export:
        with args.export.open("xb") as stream:
            stream.write(canonical(data))
        print(json.dumps(validate(data)))
        return
    receipt = bridge.run(data, strict_capabilities=True)
    print(json.dumps(receipt), file=sys.stderr, flush=True)
    result = bridge.wait(receipt["taskId"], timeout=735)
    values = result.get("results", {})
    scan = values.get("scan", {})
    print(json.dumps({"original": args.folder.name, "taskId": result["taskId"], "verdict": result["verdict"],
                      "problem": result.get("firstDifference"), "marker": values.get("marker"),
                      "scan": {key: scan.get(key) for key in ("solid", "matched", "missing", "wrong", "total",
                                                               "unloaded", "ignoredPreserve", "firstDifference")},
                      "inventoryVerified": False, "preserveBaselineVerified": False}))
    if result["verdict"] != "OBSERVED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
