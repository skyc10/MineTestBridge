"""Cross-check a completed Qz scenario on disk. This tool is read-only and never contacts the game."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence import ERRORS, check, read_phase
from ledger import batch_totals
from run import ROOT, fixture, validate_plan, split_required
from qz_site import account, check_chain, check_identity, require_pass


def read_run(folder, actor_kind="real_client"):
    phase = read_phase(folder, actor_kind)
    check(phase and phase.summary and phase.summary["verdict"] == "PASS", "Expected a completed, verified task")
    return phase.summary


def audit_read(folder, fixtures):
    """Compare the dedicated server's reader with the independent local model, never another world."""
    summary = read_run(folder, actor_kind="server_actor")
    png = summary["results"]["png"]
    code = png["card"]
    model = fixture(fixtures, code)
    stats = validate_plan(model)
    reference = json.loads((fixtures / code / "verification.json").read_bytes())
    items = {f"{m['block']}@{m['meta']}": m["count"] for m in png["materials"]}
    check(summary["requestId"] == code + "-read" and png["sha256"] == model["sourceSha256"]
          and png["sizeXYZ"] == model["size"] and png["solid"] == stats["solid"]
          and png["preserve"] == stats["preserve"] and items == stats["materials"]
          and len(items) == png["kinds"] == len(png["materials"])
          and all(png[k] == reference[k] for k in ("identity", "pages", "records")), "Card reference mismatch")
    return {"taskId": summary["taskId"], "assertions": summary["assertions"],
            "cells": stats["volume"], "comparison": "dedicated_and_model", "audit": "PASS"}


def materials(results, deficit, *, marker=None):
    """Match the independent model palette, issued inventory, Qz consumption and surviving blocks."""
    png, scan, job = results["png"], results["scan"], results["job"]["client"]
    expected = {f"{m['block']}@{m['meta']}": m["count"] for m in png["materials"]}
    check(expected == scan["materials"] and len(expected) == png["kinds"], "Model and PNG palette differ")
    needed = Counter(expected)
    if deficit:
        diff = scan["firstDifference"]
        check(scan["missing"] == 1 and diff["kind"] == "missing" and len(job["issues"]) == 1,
              "Expected exactly one missing block")
        issue = job["issues"][0]
        check(issue["count"] == 1 and issue["status"] == "NEEDED"
              and issue["xyz"] == diff["xyz"] and issue["local"] == diff["local"]
              and issue["item"] == diff["expected"].split("@")[0], "Host and world shortage locations differ")
        needed[diff["expected"]] -= 1
    count = png["solid"] - deficit
    batch_totals(results, needed, deficit)
    used = Counter()
    for row in job["materialUsage"]:
        check(row["uncertain"] == row["returned"] == 0, "Unsettled materials")
        used[f"{row['item']}@{row['meta']}"] += row["used"]
    check(job["mode"] == "SURVIVAL" and job["state"] == ("COMPLETE_WITH_ERRORS" if deficit else "COMPLETE")
          and job["usageComplete"] and job["itemsUsed"] == job["placed"] == count
          and job["missing"] == deficit and job["already"] == png["preserve"] and used == needed,
          "Qz consumption and required material mix differ")
    # Where possible, the experiment placed one stone marker in a preserve cell before projection.
    if marker is None:
        marker = int(png["preserve"] > 0)
    needed["minecraft:stone@0"] += marker
    needed["minecraft:air@0"] += png["preserve"] - marker + deficit
    check(needed == Counter(scan["observedMaterials"]), "Observed material mix differs")


def audit(folder, built=None, *, fixtures=ROOT / "private/MTB-v1/fixtures", phases=None, model=None):
    main = phases["build"] if phases else read_phase(folder)
    require_pass(main)
    summary = main.summary
    results = summary["results"]
    p, png = results["project"], results["png"]
    mode = summary["requestId"].rsplit("-", 1)[-1]
    check(mode in ("reload", "build", "shortage", "damage", "project"), "Expected a generated Qz site experiment")
    volume = png["solid"] + png["preserve"]
    deficit = int(mode == "shortage")
    check(p["client"]["identity"] == png["identity"] and p["client"]["sampled"]
          and p["client"]["projectionActive"] and not p["client"]["previewFailed"], "Projection mismatch")
    if mode == "project":
        released = results["release"]
        check(built is None and released["instance"] == p["instance"] and released["client"]["removed"]
              and not {"stock", "supply", "job"}.intersection(results), "Unexpected projection changes")
        if "postProjection" in results:
            final = results["postProjection"]
            check(final["nonAir"] == 0 and final["volume"] == volume and final["sourceSha256"] == png["sha256"],
                  "Expected an empty final volume")
            comparison = "final_empty"
        else:
            check(results["before"]["nonAir"] == 0 and results["still"]["comparison"] == "unchanged"
                  and results["still"]["sourceSha256"] == png["sha256"] and results["still"]["matched"] == volume,
                  "Projection changed the world")
            comparison = "full_baseline"
        return {"taskId": summary["taskId"], "assertions": summary["assertions"], "cells": volume,
                "comparison": comparison, "audit": "PASS"}
    if mode == "build":
        code = summary["requestId"][:-6]
        model = model if model is not None else fixture(fixtures, code)
        stats = validate_plan(model)
        split = split_required(stats) or "scan" not in results
        if phases is None:
            phases = {"build": main}
            if split:
                for name in ("before", "after"):
                    phases[name] = read_phase(folder.with_name(folder.name + "-" + name))
        check_identity(fixtures, code, png)
        check_chain(phases, model, code)
        account(main, stats)
        if split:
            for name in ("before", "after"):
                require_pass(phases[name])
            check("scan" not in results and "before" not in results, "Unexpected embedded scan")
            scan = phases["after"].results["scan"]
            materials({**results, "scan": scan}, 0, marker=0)
            return {"taskId": summary["taskId"], "assertions": sum(r.summary["assertions"] for r in phases.values()),
                    "cells": volume, "matched": scan["matched"], "comparison": "separate_empty_and_clearance",
                    "audit": "PASS"}
    scan = results["scan"]
    check(p["instance"] == results["review"]["instance"], "Review for another projection")
    check(results["still"]["comparison"] == "unchanged" and results["still"]["matched"] == volume
          and scan["comparison"] == "plan_and_baseline" and scan["sourceSha256"] == png["sha256"]
          and scan["scanned"] == volume and scan["matched"] == volume - deficit and scan["total"] == deficit
          and scan["preservedChanged"] == 0, "Independent world check failed")
    check(results["review"]["client"]["processed"] == volume
          and results["review"]["client"]["matching"] == png["solid"] - deficit, "Qz review disagrees")
    if mode == "reload":
        check(built is not None, "Pass the prior --built run to verify a reload")
        prior = read_run(built)
        previous = prior["results"]
        old_scan = previous.get("scan")
        if old_scan is None:
            audit(built, fixtures=fixtures)
            old_scan = read_run(built.with_name(built.name + "-after"))["results"]["scan"]
        check(prior["worldSession"] != summary["worldSession"] and prior["requestId"].endswith("-build")
              and all(previous["project"]["client"][field] == p["client"][field]
                      for field in ("instance", "identity", "basis", "worldAnchor"))
              and old_scan["observedMaterials"] == scan["observedMaterials"]
              and not {"stock", "supply", "job"}.intersection(results), "Reload evidence mismatch")
    else:
        check(built is None and all(results[k]["instance"] == p["instance"] for k in ("stock", "supply", "job")),
              "Wrong projection or prior run")
        materials(results, deficit)
    if mode == "damage":
        removed = results["removeOne"]
        missing = results["damaged"]
        check(missing["total"] == missing["missing"] == 1 and missing["matched"] == volume - 1
              and missing["firstDifference"]["xyz"] == removed["xyz"]
              and missing["firstDifference"]["actual"] == "minecraft:air@0"
              and missing["firstDifference"]["expected"] ==
              f"{removed['before']['block']}@{removed['before']['meta']}", "Damage coordinate or block mismatch")
    if png["card"] == "T02" and not deficit:
        clear = results["clearance"]
        check(clear["total"] == clear["extra"] == 1 and clear["firstDifference"]["xyz"]
              == results["checkMarker"]["xyz"], "Obstacle location mismatch")
    return {"taskId": summary["taskId"], "assertions": summary["assertions"], "cells": volume,
            "matched": scan["matched"], "observedDeficit": deficit, "audit": "PASS"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Task directory with summary, environment, scenario and events")
    parser.add_argument("--built", type=Path, help="Original build directory, required for reload")
    parser.add_argument("--fixtures", type=Path, default=Path(__file__).resolve().parents[2] / "private/MTB-v1/fixtures",
                        help="Independent handoff model for a read-only experiment")
    args = parser.parse_args()
    try:
        result = audit_read(args.folder, args.fixtures) if args.folder.name.endswith("-read") else audit(args.folder, args.built, fixtures=args.fixtures)
        print(json.dumps(result))
    except ERRORS as exc:
        parser.exit(1, json.dumps({"audit": "BLOCKED", "reason": str(exc)}) + "\n")
