"""Read the current evidence prefix for a Qz build. Never submit, retry, acknowledge or cancel."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import audit
from evidence import ERRORS, check, fingerprint, parsed, read_phase, regular
from ledger import describe_issue
from mtb.protocol import check_task_id, valid_id
from qz_site import account, check_chain, check_identity
from run import ROOT, build_budget, fixture, split_required, validate_plan


def diagnosis(phase):
    """Report only independently located block differences or host diagnostics, never infer an item debit."""
    result = {}
    if phase.problem:
        result.update({k: phase.problem[k] for k in ("code", "step", "xyz", "pendingIntent", "unconfirmedReceipt",
                                                    "observedBackpack", "issued", "lastConfirmedMoved")
                       if k in phase.problem})
        for key in ("inventorySlots", "sourceLimit", "freeSlots", "sourceSlot", "inventoryDelta"):
            if type(phase.problem.get(key)) is int:
                result[key] = phase.problem[key]
        if phase.problem.get("code") == "QZ_HOST_REJECTED":
            message = phase.problem.get("message", "")
            words = message.split(" ", 2) if isinstance(message, str) else []
            if len(words) >= 2 and words[0] in ("qz.prepare", "qz.remove") and words[1] in (
                    "materials", "replenishMaterials", "fillMaterial", "remove"):
                result["hostStage"] = words[1]
        if phase.pending and phase.pending["op"] == "qz.prepare":
            result["requestedMethod"] = "fillMaterial" if phase.pending.get("bySlot") else "replenishMaterials"
    scan = phase.results.get("scan", {})
    if scan.get("firstDifference"):
        result["worldDifference"] = {k: v for k, v in scan["firstDifference"].items()
                                     if k in ("kind", "xyz", "local", "expected", "actual")}
    job = phase.results.get("job", {}).get("client", {})
    if job.get("issues"):
        result["hostIssue"] = {k: v for k, v in job["issues"][0].items()
                               if k in ("status", "item", "xyz", "local", "count")}
    return result or None


def describe(phase):
    out = {"taskId": phase.task, "requestSha256": phase.digest, "events": phase.seq,
           "lastEvidenceTick": phase.tick, "tornTail": phase.tail, "limits": phase.scenario["limits"],
           "state": "INCOMPLETE", "verdict": None, "pendingIntent": None}
    if phase.pending:
        out["pendingIntent"] = {"id": phase.pending["id"], "op": phase.pending["op"]}
    if phase.progress:
        out["lastProgress"] = {k: v for k, v in phase.progress.items()
                               if k in ("awaiting", "elapsedTicks", "phase", "processed", "total", "placed")}
    if phase.summary:
        out.update({k: phase.summary[k] for k in ("state", "verdict", "assertions", "elapsedMs", "usage")})
    if phase.start is not None:
        out["elapsedTicks"] = phase.tick - phase.start
    for step in reversed(phase.scenario["steps"]):
        if step["op"] == "qz.provision" and step["id"] in phase.results:
            fixture = phase.results[step["id"]].get("server", {}).get("fixture", {})
            snapshot = describe_issue(fixture)
            if snapshot:
                out["lastIssue"] = {"step": step["id"], **snapshot}
            break
    issue = diagnosis(phase)
    if issue:
        out["diagnostic"] = issue
    return out


def heartbeat(root, phase):
    """Optional hint. A fresh game heartbeat never establishes action completion."""
    try:
        check(regular(root, directory=True), "MISSING_ROOT")
        status = parsed(root / "status.json")
        if status is None:
            return {"signal": "UNAVAILABLE"}
        check(type(status["heartbeatMs"]) is int, "INVALID_HEARTBEAT")
        age = int(time.time() * 1000) - status["heartbeatMs"]
        if status.get("worldSession") != phase.env["worldSession"]:
            signal = "OTHER_SESSION"
        elif not -5000 <= age <= 30000:
            signal = "STALE"
        elif status.get("currentTask") == phase.task and status.get("state") == "RUNNING":
            signal = "CURRENT"
        else:
            signal = "NOT_CURRENT"
        return {"signal": signal, "ageMs": age}
    except ERRORS:
        return {"signal": "UNVERIFIED"}


def inspect_build(folder, fixtures, model=None, *, live_status=False):
    """Return a structured snapshot plus already validated phases for the matrix writer."""
    _, request = check_task_id(folder.name).split(".")
    code = request.removesuffix("-build")
    check(request == code + "-build" and valid_id(code), "EXPECTED_BUILD_TASK")
    model = model if model is not None else fixture(fixtures, code)
    stats = validate_plan(model)
    phases = {}
    full = split_required(stats) or any(regular(folder.with_name(folder.name + suffix), directory=True)
                                        for suffix in ("-before", "-after"))
    names = ("before", "build", "after") if full else ("build",)
    result = {"taskId": folder.name, "card": code, "sourceCardSha256": model["sourceSha256"],
              "verdict": "BLOCKED", "automaticRetry": False, "phases": {}, "missingPhases": [],
              "nextAction": "PRESERVE_AND_RECONCILE"}
    for name in names:
        path = folder if name == "build" else folder.with_name(folder.name + "-" + name)
        try:
            phase = read_phase(path)
        except ERRORS as exc:
            result["phases"][name] = {"state": "UNVERIFIED", "reason": reason(exc)}
            continue
        if phase is None:
            result["missingPhases"].append(name)
            result["phases"][name] = {"state": "MISSING"}
        else:
            phases[name] = phase
            result["phases"][name] = describe(phase)
    if not phases:
        result["reason"] = "NO_EVIDENCE" if len(result["missingPhases"]) == len(names) else "AUDIT_FAILED"
        return result, phases
    reference = next(iter(phases.values()))
    result.update(build=fingerprint(reference.env), worldSession=reference.env["worldSession"])
    try:
        p = check_chain(phases, model, code)
        result["site"] = {"min": p.origin, "max": p.end, "size": p.size, **p.fields()}
        for name, phase in phases.items():
            result["phases"][name]["requiredBudget"] = build_budget(phase.scenario["steps"], p, stats)
        main = phases.get("build")
        if main:
            check_identity(fixtures, code, main.results.get("png"))
            result["materials"] = account(main, stats)
            result["projection"] = main.results.get("project", {}).get("instance")
        if any(info["state"] == "UNVERIFIED" for info in result["phases"].values()):
            result["reason"] = "AUDIT_FAILED"
            return result, phases
        for name, info in result["phases"].items():
            if info.get("verdict") not in (None, "PASS"):
                code = (info.get("diagnostic") or {}).get("code")
                if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z_0-9]{0,63}", code):
                    code = info["state"]
                result.update(verdict=info["verdict"], reason=code,
                              stoppedPhase=name)
                return result, phases
        outstanding = next((p for p in phases.values() if not p.summary), None)
        if outstanding:
            result.update(reason="NO_TERMINAL_RECORD", nextAction="OBSERVE_EXISTING_TASK")
            if live_status:
                check(folder.parent.name == "runs", "EXPECTED_RUNS_DIRECTORY")
                result["heartbeat"] = heartbeat(folder.parent.parent, outstanding)
                if result["heartbeat"]["signal"] != "CURRENT":
                    result["nextAction"] = "PRESERVE_AND_RECONCILE"
        elif result["missingPhases"]:
            missing = result["missingPhases"]
            result["reason"] = "MISSING_PHASE"
            if missing == ["after"]:
                result["nextAction"] = "VERIFY_RETAINED_WORLD_ONLY"
        else:
            result["audit"] = audit(folder, fixtures=fixtures, phases=phases, model=model)
            result.update(verdict="PASS", nextAction="NONE")
    except ERRORS as exc:
        result.update(reason=reason(exc), nextAction="PRESERVE_AND_RECONCILE")
    return result, phases


def reason(exc):
    """Never include private filenames, game text or arbitrary malformed JSON in a shared report."""
    if type(exc) is ValueError and re.fullmatch(r"[A-Z][A-Z_0-9]{0,63}", str(exc)):
        return str(exc)
    return "AUDIT_FAILED"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Path to <run>.<card>-build even before it exists")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--live-status", action="store_true", help="Also read local status.json for unfinished work")
    args = parser.parse_args()
    try:
        snapshot, _ = inspect_build(args.folder, args.fixtures, live_status=args.live_status)
        print(json.dumps(snapshot, indent=2))
        if snapshot["verdict"] != "PASS":
            raise SystemExit(1)
    except ERRORS as exc:
        parser.exit(1, json.dumps({"verdict": "BLOCKED", "reason": reason(exc), "automaticRetry": False}) + "\n")
