"""Bind the dedicated host's receipts to an independent local model and an ordered site experiment."""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

from evidence import check, fingerprint, parsed
from ledger import batch_totals
from run import Placement, build_budget, first_preserve, split_required, validate_plan


def position(step, model):
    return Placement(model["size"], step["at"], rotation=step.get("rotation", 0),
                     mirror=step.get("mirror", "none"), anchor=step.get("anchor"))


def geometry(p):
    # Qz maps world axes to signed local axes using cell boundaries. Reverse axes add one.
    x = -1 if p.mirror == "x" else 1
    z = -3 if p.mirror == "z" else 3
    for _ in range(p.rotation // 90):
        x, z = -z, x
    basis = [x, 2, z]
    center = p.world([v // 2 for v in p.dimensions])
    return basis, [v + int(axis < 0) for v, axis in zip(center, basis)]


def check_projection(p, png, row):
    basis, anchor = geometry(p)
    client, server = row["client"], row["server"]
    check(row["instance"] == client["instance"] and row["xyz"] == server["min"] == p.origin
          and server["max"] == p.end and server["sizeXYZ"] == p.size
          and client["sizeXYZ"] == p.dimensions and client["identity"] == png["identity"]
          and client["basis"] == basis and client["worldAnchor"] == anchor, "PROJECTION_MISMATCH")


def check_scan(scan, model, p, stats):
    check(scan["sourceSha256"] == model["sourceSha256"] and scan["origin"] == p.origin
          and scan["at"] == p.at and scan["size"] == p.size and scan["rotation"] == p.rotation
          and scan["mirror"] == p.mirror and scan.get("anchor") == p.anchor
          and scan["volume"] == scan["scanned"] == stats["volume"]
          and scan["solid"] == stats["solid"] and scan["preserve"] == stats["preserve"]
          and scan["materials"] == stats["materials"] and scan["otherObserved"] >= 0
          and sum(scan["observedMaterials"].values()) + scan["otherObserved"] + scan.get("unloaded", 0)
          == stats["volume"],
          "SCAN_INPUT_MISMATCH")


def verify_clean_scan(scan, comparison, stats):
    check(scan["comparison"] == comparison and scan["total"] == 0 and not scan.get("firstDifference")
          and scan["matched"] == stats["volume"] and scan["ignoredPreserve"] == 0
          and scan["verified"] is True, "SITE_MISMATCH")


def check_baseline(keyed, phase, model, p, stats):
    """Keep normal builds independent from the separate empty-site protocol."""
    ids = list(keyed)
    check(keyed["before"]["op"] == "blueprint.capture" and keyed["before"]["plan"] == model
          and keyed["before"].get("load") is True
          and ids.index("before") < ids.index("project") < ids.index("still") < ids.index("job")
          < ids.index("scan") < ids.index("review"), "INVALID_BASELINE_SEQUENCE")
    for key in ("still", "scan"):
        row = keyed[key]
        check(row["op"] == "blueprint.verify" and row["baseline"] == row["source"] == "before"
              and row.get("unchanged", False) == (key == "still"), "INVALID_BASELINE_SOURCE")
    mark = int(stats["preserve"] > 0)
    check(("marker" in keyed) == ("checkMarker" in keyed) == bool(mark), "INVALID_MARKER")
    results = phase.results
    if mark:
        xyz = p.world(first_preserve(model))
        check(keyed["marker"]["at"] == keyed["checkMarker"]["at"] == xyz
              and ids.index("marker") < ids.index("before") and ids.index("checkMarker") > ids.index("scan"),
              "INVALID_MARKER")
        for key in ("marker", "checkMarker"):
            if key in results:
                check(results[key]["xyz"] == xyz and results[key]["block"] == "minecraft:stone", "MARKER_CHANGED")
    if phase.summary and phase.summary["verdict"] == "PASS":
        empty = {"minecraft:air@0": stats["volume"] - mark}
        if mark:
            empty["minecraft:stone@0"] = 1
        for key in ("before", "still"):
            check(results[key]["nonAir"] == mark and results[key]["observedMaterials"] == empty,
                  "SITE_NOT_EMPTY")
        verify_clean_scan(results["still"], "unchanged", stats)
        verify_clean_scan(results["scan"], "plan_and_baseline", stats)
        check(results["scan"]["nonAir"] == stats["solid"] + mark, "SITE_MISMATCH")


def require_pass(phase):
    check(phase and phase.summary and phase.summary["verdict"] == "PASS", "MISSING_SUCCESSFUL_PHASE")


def check_chain(phases, model, code):
    """Validate identities and each available receipt. A gap never authorizes a subsequent write."""
    stats = validate_plan(model)
    previous = None
    target = None
    for name in ("before", "build", "after"):
        phase = phases.get(name)
        if not phase:
            continue
        scene, results = phase.scenario, phase.results
        suffix = "" if name == "build" else "-" + name
        check(scene["requestId"] == code + "-build" + suffix, "WRONG_CARD_OR_PHASE")
        if previous:
            check(scene["runId"] == previous.scenario["runId"] and scene["actor"] == previous.scenario["actor"]
                  and scene["worldSession"] == previous.scenario["worldSession"]
                  and phase.env["instance"] == previous.env["instance"]
                  and phase.env["world"] == previous.env["world"], "PHASE_SESSION_MISMATCH")
            check(fingerprint(phase.env) == fingerprint(previous.env), "PHASE_BUILD_MISMATCH")
            require_pass(previous)
            if phase.start is not None:
                check(previous.summary["endedTick"] <= phase.start, "PHASE_ORDER_MISMATCH")
        previous = phase
        steps = scene["steps"]
        keyed = {s["id"]: s for s in steps}
        anchor = keyed["project" if name == "build" else "scan"]
        p = position(anchor, model)
        check(target is None or target.fields() == p.fields(), "PHASE_PLACEMENT_MISMATCH")
        target = p
        costs = build_budget(steps, p, stats)
        check(all(scene["limits"][key] >= n for key, n in costs.items()), "QZ_BUDGET_SHORTFALL")
        if phase.summary and phase.summary["verdict"] == "PASS":
            usage = phase.summary["usage"]
            check(usage["blocks"] == costs["maxBlocks"] and usage["chunks"] == costs["maxChunks"],
                  "QZ_BUDGET_RECEIPT_MISMATCH")
        if name != "build":
            before = name == "before"
            check(anchor["op"] == ("blueprint.capture" if before else "blueprint.verify")
                  and anchor["plan"] == model and anchor.get("load") is True
                  and (before or anchor.get("clearance") is True)
                  and all(s["op"] == "assert.equal" for s in steps[1:]) and steps[0] is anchor,
                  "INVALID_SCAN_STAGE")
            assertions = {"scan.nonAir": 0} if before else {
                "scan.total": 0, "scan.matched": stats["volume"], "scan.nonAir": stats["solid"]}
            check(all(any(s["field"] == field and s["expected"] == value for s in steps[1:])
                      for field, value in assertions.items()), "MISSING_SCAN_ASSERTION")
            if "scan" in results:
                scan = results["scan"]
                check_scan(scan, model, p, stats)
                if phase.summary and phase.summary["verdict"] == "PASS":
                    if before:
                        check(scan["nonAir"] == 0 and scan["observedMaterials"] == {"minecraft:air@0": stats["volume"]},
                              "SITE_NOT_EMPTY")
                    else:
                        verify_clean_scan(scan, "clearance", stats)
                        check(scan["nonAir"] == stats["solid"], "SITE_MISMATCH")
            continue
        separate = split_required(stats) or "before" in phases or "after" in phases or "scan" not in keyed
        if separate:
            check(not any(s["op"].startswith("blueprint.") for s in steps)
                  and not {"marker", "review", "checkMarker"}.intersection(keyed), "UNEXPECTED_EMBEDDED_SCAN")
        else:
            check_baseline(keyed, phase, model, p, stats)
        check(keyed["png"]["card"] == code and keyed["png"]["sha256"] == model["sourceSha256"],
              "CARD_DIGEST_MISMATCH")
        for step in steps:
            if "plan" in step:
                check(step["plan"] == model and position(step, model).fields() == p.fields(),
                      "MODEL_MISMATCH")
            op = step["op"]
            if op == "world.set":
                # Only support platforms outside the model and a single explicit preserve marker.
                point = step["at"]
                inside = all(lo <= n <= hi for lo, n, hi in zip(p.origin, point, p.end))
                check(step["block"] == "minecraft:stone"
                      and ((step["id"] in ("cameraFloor", "standbyFloor") and not inside)
                           or (step["id"] == "marker" and inside and "before" in keyed)), "UNEXPECTED_FIXTURE")
            else:
                check(op.startswith("qz.") or op in {"assert.equal", "wait.ticks", "world.load", "world.get",
                      "client.view", "client.capture", "client.frames", "observe.performance",
                      "blueprint.capture", "blueprint.verify"}, "UNEXPECTED_SITE_ACTION")
        if "png" in results:
            png = results["png"]
            palette = {f"{m['block']}@{m['meta']}": m["count"] for m in png["materials"]}
            check(png["card"] == code and png["sha256"] == model["sourceSha256"] and png["sizeXYZ"] == model["size"]
                  and png["solid"] == stats["solid"] and png["preserve"] == stats["preserve"]
                  and palette == stats["materials"] and len(palette) == len(png["materials"]) == png["kinds"],
                  "CARD_REFERENCE_MISMATCH")
            if "project" in results:
                check_projection(p, png, results["project"])
                if phase.summary and phase.summary["verdict"] == "PASS":
                    client = results["project"]["client"]
                    check(client["placed"] is True and client["projectionActive"] is True
                          and client["sampled"] is True and client["previewFailed"] is False,
                          "UNVERIFIED_PROJECTION")
                for step in steps:
                    if step["id"] in results and step["op"].startswith("qz.") and step["id"] != "png":
                        receipt = results[step["id"]]
                        check(receipt["xyz"] == p.origin and receipt["instance"] == results["project"]["instance"],
                              "WRONG_SITE_RECEIPT")
        for key in ("before", "still", "scan"):
            if key in results:
                check_scan(results[key], model, p, stats)
    return target


def check_identity(fixtures, code, png):
    if png:
        ref = parsed(Path(fixtures) / code / "verification.json")
        check(ref and all(png[key] == ref[key] for key in ("sha256", "identity", "pages", "records")),
              "PNG_IDENTITY_MISMATCH")


def account(phase, stats):
    """Inventory transfer is distinct from a confirmed debit by a completed construction."""
    steps = phase.scenario["steps"]
    operations = [(s["id"], s["op"]) for s in steps if s["op"].startswith("qz.")]
    stocks = [s for s in steps if s["op"] == "qz.provision"]
    check(stocks and not any(s.get("deficit") for s in stocks), "INVALID_STOCK_PLAN")
    limit = stocks[0].get("batchItems", stats["solid"])
    batches = math.ceil(stats["solid"] / limit)
    check(1 <= batches <= 200 and len(stocks) == batches
          and all(s.get("batchItems", limit) == limit for s in stocks), "INVALID_BATCH_COUNT")
    expected = [("png", "qz.read"), ("project", "qz.project")]
    for n in range(1, batches + 1):
        suffix = "" if n == batches else str(n)
        expected += [("stock" + suffix, "qz.provision"), ("supply" + suffix, "qz.prepare")]
    expected += [("job", "qz.construct")]
    if any(s["id"] == "review" for s in steps):
        expected.append(("review", "qz.inspect"))
    check(operations == expected, "INVALID_QZ_SEQUENCE")
    results = phase.results
    palette = stats["materials"]
    if "png" in results:
        palette = {f"{m['block']}@{m['meta']}": m["count"] for m in results["png"]["materials"]}
    totals = batch_totals(results, Counter(palette), phase=phase, batches=batches)
    totals.update(itemsUsed=None, itemsReturned=None, itemsUncertain=None, placed=None, usageComplete=False)
    if "job" in results:
        row = results["job"]
        check(row["instance"] == results["project"]["instance"], "JOB_INSTANCE_MISMATCH")
        job = row["client"]
        totals.update({k: job.get(k) for k in ("placed", "state", "attempted", "total", "missing", "errors",
                                                "unsupported", "conflicts", "usageComplete")})
        if job.get("usageComplete") is True:
            for field, column in (("itemsUsed", "used"), ("itemsReturned", "returned"), ("itemsUncertain", "uncertain")):
                check(type(job[field]) is int and job[field] >= 0
                      and all(type(m[column]) is int and m[column] >= 0 for m in job["materialUsage"])
                      and job[field] == sum(m[column] for m in job["materialUsage"]), "USAGE_TOTAL_MISMATCH")
                totals[field] = job[field]
        if phase.summary and phase.summary["verdict"] == "PASS":
            check(job["state"] == "COMPLETE" and job["mode"] == "SURVIVAL" and job["usageComplete"] is True
                  and job["attempted"] == job["total"] == stats["volume"]
                  and job["itemsUsed"] == job["placed"] == totals["confirmedTransferred"] == stats["solid"]
                  and job["already"] == stats["preserve"]
                  and all(job[k] == 0 for k in ("itemsUncertain", "itemsReturned", "errors", "conflicts",
                                                "missing", "unsupported")), "INCOMPLETE_CONSTRUCTION")
            used = Counter()
            for entry in job["materialUsage"]:
                used[f"{entry['item']}@{entry['meta']}"] += entry["used"]
            check(used == Counter(stats["materials"]), "USAGE_MATERIAL_MISMATCH")
    return totals
