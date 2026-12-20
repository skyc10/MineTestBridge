"""Cross-check a completed Qz scenario on disk. This tool is read-only and never contacts the game."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_run(folder, actor_kind="real_client"):
    scenario_bytes = (folder / "scenario.json").read_bytes()
    scenario = json.loads(scenario_bytes)
    summary = json.loads((folder / "summary.json").read_bytes())
    env = json.loads((folder / "environment.json").read_bytes())
    check(summary["state"] == "FINISHED" and summary["verdict"] == "PASS"
          and summary["assertions"] > 0 and summary["mode"] == env["mode"] == "real_ticks",
          "Expected a successful, asserted real-tick run")
    check(summary["worldSession"] == scenario["worldSession"] == env["worldSession"], "Session mismatch")
    check(summary["actorKind"] == scenario["actor"]["kind"] == actor_kind, "Wrong execution actor")
    check(hashlib.sha256(scenario_bytes).hexdigest() == summary["sha256"], "Scenario SHA-256 mismatch")
    check(env["mods"]["qz_architect"] == "0.1.0-beta3" and "qz" in env["adapters"], "Unexpected Qz host")
    results = summary["results"]
    steps = iter(scenario["steps"])
    last = None
    with (folder / "events.jsonl").open(encoding="utf-8") as events:
        for index, line in enumerate(events, 1):
            last = json.loads(line)
            check(index == last["seq"] and all(scenario[k] == last[k] == summary[k]
                  for k in ("requestId", "runId")), "Event sequence or task mismatch")
            if last["type"] == "CONFIRMED":
                step = next(steps, None)
                check(step and step["id"] == last["step"] and step["op"] == last["op"]
                      and results[step["id"]] == last["data"], f"Missing or different receipt {last['step']}")
    check(last and last["type"] == "FINISHED" and last["data"]["verdict"] == "PASS"
          and next(steps, None) is None, "Incomplete timeline")
    return summary


def audit_read(folder, fixtures):
    """Compare the dedicated server's reader with the independent local model, never another world."""
    from run import fixture, validate_plan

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
    supplied = [0] * len(expected)
    batches = sum(key.startswith("stock") for key in results)
    check(batches > 0 and batches == sum(key.startswith("supply") for key in results), "Missing batch")
    for batch in range(1, batches + 1):
        suffix = str(batch) if batch < batches else ""
        stock = results["stock" + suffix]["server"]["fixture"]
        supply = results["supply" + suffix]
        server = supply["server"]
        check(stock["issued"] == supply["client"]["actualMoved"] == server["moved"] == sum(stock["counts"])
              and stock["counts"] == server["before"] and not any(server["after"]) and not any(stock["before"])
              and supply["client"]["code"] in ("OK", "PARTIAL"), "Inventory reconciliation failed")
        supplied = [a + b for a, b in zip(supplied, stock["counts"], strict=True)]
        if supply["client"].get("method") == "fillMaterial":
            deposits = supply["client"]["deposits"]
            check(stock["issuedSlots"] == deposits and len({row["slot"] for row in deposits}) == len(deposits)
                  and sum(row["count"] for row in deposits) == stock["issued"]
                  and all(0 <= row["slot"] < 36 and 1 <= row["count"] <= 64 for row in deposits)
                  and supply["client"]["code"] == "OK", "Unverified Qz slot transfers")
            totals = Counter()
            for row in deposits:
                totals[f"{row['item']}@{row['meta']}"] += row["count"]
            check(totals == Counter(dict(zip(expected, stock["counts"], strict=True))), "Deposit material mismatch")
        if batches > 1 or "batch" in server:
            check(batch == stock["batch"] == server["batch"] and server["reconciled"]
                  and sum(supplied) == stock["totalIssued"] == server["totalMoved"]
                  and stock["remaining"] == server["remaining"] == count - sum(supplied), "Batch totals differ")
            check(results["stock" + suffix]["instance"] == supply["instance"] == results["job"]["instance"],
                  "Batch for another projection")
    auto = supply["client"].get("method") != "fillMaterial"
    check(supplied == list(needed.values()) and supply["client"]["code"] == ("PARTIAL" if deficit and auto else "OK"),
          "Inventory does not match expected material demand")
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


def audit(folder, built=None):
    summary = read_run(folder)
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
    if mode == "build" and "scan" not in results:
        # A detached construction summary never establishes a whole-site verdict.
        first = read_run(folder.with_name(folder.name + "-before"))
        last = read_run(folder.with_name(folder.name + "-after"))
        for task, suffix in ((first, "-before"), (last, "-after")):
            check(task["taskId"] == summary["taskId"] + suffix and task["worldSession"] == summary["worldSession"]
                  and task["results"]["scan"]["origin"] == p["server"]["min"]
                  and task["results"]["scan"]["sourceSha256"] == png["sha256"]
                  and task["results"]["scan"]["scanned"] == volume, "Wrong companion task")
        scan = last["results"]["scan"]
        check(first["endedTick"] <= summary["startedTick"] <= summary["endedTick"] <= last["startedTick"]
              and first["results"]["scan"]["nonAir"] == 0 and scan["comparison"] == "clearance"
              and scan["matched"] == volume and scan["total"] == 0 and results["job"]["instance"] == p["instance"],
              "Incorrect before/after scan")
        materials({**results, "scan": scan}, 0, marker=0)
        return {"taskId": summary["taskId"], "assertions": sum(r["assertions"] for r in (first, summary, last)),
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
            audit(built)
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
        result = audit_read(args.folder, args.fixtures) if args.folder.name.endswith("-read") else audit(args.folder, args.built)
        print(json.dumps(result))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, json.dumps({"audit": "BLOCKED", "reason": str(exc)}) + "\n")
