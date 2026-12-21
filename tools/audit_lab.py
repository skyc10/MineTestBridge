"""Index closed lab runs against a release or a frozen local build. No job control or network."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import uuid

from build import MODS, ROOT, VERSION
from instance import require, safe
from lab import verify_pairing
from launch_checks import PORT_EXITS, REFERENCE_MCP
from timings import durations

sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads
from mtb.bridge import TERMINAL, VERDICTS
from mtb.protocol import ASSERTIONS, check_task_id, digest, valid_id
from mtb.store import Store

GT = {"discover":("discovery",), "fixtures":("fixtures","occupied","forbidden"),
      "reload":("reload",), "ports":("ports","ports-missing")}
ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, BridgeError)
HASH = re.compile("[0-9a-f]{64}")
MCP_BLOCKS = {"MCP_CLIENT_UNAVAILABLE", "MCP_CLIENT_TIMEOUT", "MCP_SERVER_UNAVAILABLE",
              "MCP_SERVER_TIMEOUT", "MCP_SERVER_VERSION"}
JAR_BLOCKS = {"MTB_JAR_SET", "MTB_RELEASE_INVALID", "MTB_JAR_MISMATCH"}
BLOCKS = {*PORT_EXITS, *MCP_BLOCKS, *JAR_BLOCKS, "LAUNCHER_FAILED", "MEMORY_UNKNOWN", "MEMORY_SHORTFALL"}
LAUNCH_FIELDS = {"launchId", "launcherStarted", "launcherExit", "portCheck", "portRecheck", "mcpPreflight",
                 "jarPreflight"}
AFTER_START = {"worldSession", "serverReadyMs", "build", "jarSha256", "adapters", "session", "reconnect",
               "serverExit", "clean", "clientExit", "peerExit", "clientForced", "clientLogin", "loginMs",
               "renderers", "gl", "frames", "suite", "mcp", "gt", "gtRuns"}
PACKAGE = re.compile(r"[0-9][a-zA-Z0-9.+_-]{0,63}")


def read(path):
    require(safe(path).stat().st_size <= 16 * 1024 * 1024, "Oversized manifest")
    data = loads(path.read_bytes())
    require(isinstance(data, dict), "Expected an object")
    return data


def release_info(path):
    meta = read(path.absolute())
    require(meta.get("project") == "MineTestBridge" and meta.get("version") == VERSION
            and meta["protocol"] == "1.0" and re.fullmatch("[0-9a-f]{40}", meta["sourceCommit"]),
            "Unexpected MTB release")
    names = [f"{name}-{VERSION}.jar" for name, _ in MODS.values()]
    require(all("dist/"+name in meta["artifacts"] for name in names), "Incomplete module set")
    jars = {name:meta["artifacts"]["dist/" + name] for name in names}
    require(all(HASH.fullmatch(value) for value in jars.values()), "Missing release digest")
    return {"commit":meta["sourceCommit"], "jars":jars}


def frozen_info(tree):
    """Recheck the retained check report and all JARs. A local build is not a release."""
    import freeze
    tree = safe(tree.absolute())
    pin = read(freeze.direct(tree, "build/freeze.json"))
    report_path = freeze.direct(tree, "build/check.json")
    report = read(report_path)
    commit = pin["commit"]
    require(pin["stage"] == "complete" and pin["verdict"] == report["verdict"] == "PASS"
            and pin["scope"] == report["scope"] and pin["scope"] in ("offline-all", "offline-since")
            and re.fullmatch("[0-9a-f]{40}", commit) and pin["checkSha256"] == freeze.sha(report_path),
            "Incomplete frozen build or changed report")
    jars = freeze.verify_jars(tree, report, commit)
    require(jars == pin["artifacts"] and set(jars) == {f"{name}-{VERSION}.jar" for name,_ in MODS.values()},
            "Unexpected frozen JAR set")
    return {"commit":commit, "jars":jars, "frozenScope":pin["scope"]}


def check_port(port, blocked):
    busy = blocked in PORT_EXITS
    require(port["host"] == "127.0.0.1" and type(port["port"]) is int and 1024 <= port["port"] <= 65535
            and type(port["waitSeconds"]) is int and 0 <= port["waitSeconds"] <= 120
            and type(port["attempts"]) is int and 1 <= port["attempts"] <= 1 + port["waitSeconds"]
            and type(port["waitMs"]) is int and port["waitMs"] >= 0
            and port["status"] == ("BLOCKED" if busy else "AVAILABLE")
            and port.get("code") == (blocked if busy else None), "Invalid port check")


def check_preflight(data, blocked):
    failed = blocked in MCP_BLOCKS
    fields = ("bridgeVersion","packageVersion","serverVersion")
    require(type(data["installed"]) is bool and data["expectedVersion"] == VERSION
            and data["status"] == ("BLOCKED" if failed else "READY")
            and data.get("code") == (blocked if failed else None), "Invalid MCP preflight")
    if failed and blocked.startswith("MCP_CLIENT_"):
        require(not {"sdkVersion","warning","referenceVersion",*fields}.intersection(data),
                "Client check failed before version detection")
        return
    require(PACKAGE.fullmatch(data["sdkVersion"]), "No official SDK version")
    if data["sdkVersion"] != REFERENCE_MCP:
        require(data["warning"] == "MCP_SDK_NOT_REFERENCE" and data["referenceVersion"] == REFERENCE_MCP,
                "Missing compatibility note")
    if not failed or blocked == "MCP_SERVER_VERSION":
        versions = [data[k] for k in fields]
        require(all(PACKAGE.fullmatch(v) for v in versions) and any(v != VERSION for v in versions) == failed,
                "MCP preflight version conflict")
    else:
        require(not set(fields).intersection(data), "Server probe failed before version detection")


def check_launch(folder, lab):
    """Only explicit, uncontradicted pre-launch stops can be indexed as NOT_STARTED."""
    started = lab["serverStarted"]
    blocked = lab.get("blocked")
    checks = lab["checks"]
    require(type(started) is bool and type(checks["mcp"]) is bool and type(checks["suite"]) is bool
            and isinstance(checks["gt"], list) and all(phase in GT for phase in checks["gt"])
            and len(set(checks["gt"])) == len(checks["gt"]), "Invalid launch plan")
    if not started:
        require(lab["matched"] is False and lab["tasks"] == [] and not AFTER_START.intersection(lab)
                and not lab.get("memory", {}).get("maxRss")
                and not any((folder / name).exists() for name in ("suite.json","mcp.json")),
                "Conflicting server activity")
    else:
        require("blocked" not in lab, "Started after a refusal")
    if blocked in ("MEMORY_UNKNOWN", "MEMORY_SHORTFALL") and "memoryPlan" in lab:
        require(lab["memoryPlan"]["enforced"] is True and blocked == "MEMORY_" + lab["memoryPlan"]["decision"],
                "Conflicting memory refusal")
    if not LAUNCH_FIELDS.intersection(lab):
        require(blocked in (None, "MEMORY_UNKNOWN", "MEMORY_SHORTFALL"), "Missing launch evidence")
        return  # Pre-launcher records did not distinguish the supervisor from its child.
    launcher = lab["launcherStarted"]
    require(type(launcher) is bool and str(uuid.UUID(lab["launchId"])) == lab["launchId"]
            and (blocked is None or blocked in BLOCKS), "Invalid launcher receipt")
    if launcher:
        require(type(lab.get("launcherExit")) is int and "portCheck" in lab,
                "Missing launcher exit or binding receipt")
        if not started:
            require(blocked in PORT_EXITS or blocked == "LAUNCHER_FAILED" and lab["launcherExit"] != 0,
                    "No cause for absent JVM")
    else:
        require(not started and "launcherExit" not in lab and (blocked != "LAUNCHER_FAILED" or "portCheck" in lab),
                "Launcher was never created")
    if "portCheck" in lab:
        check_port(lab["portCheck"], None if launcher else blocked)
    if launcher and blocked in PORT_EXITS:
        require(lab["launcherExit"] == PORT_EXITS[blocked] and lab["portRecheck"]["status"] == "BLOCKED"
                and lab["portRecheck"]["code"] == blocked and type(lab["portRecheck"]["waitSeconds"]) is int
                and lab["portRecheck"]["waitSeconds"] == 0, "Invalid child port recheck")
    else:
        require("portRecheck" not in lab and (blocked not in PORT_EXITS or "portCheck" in lab)
                and (started or lab.get("launcherExit") not in PORT_EXITS.values()), "Conflicting port result")
    if "jarPreflight" in lab or blocked in JAR_BLOCKS:
        jar = lab["jarPreflight"]
        failed = blocked in JAR_BLOCKS
        require(jar["expectedVersion"] == VERSION and type(jar["release"]) is bool
                and jar["status"] == ("BLOCKED" if failed else "READY")
                and jar.get("code") == (blocked if failed else None), "Invalid JAR preflight")
        if failed:
            require(not launcher and not {"portCheck","mcpPreflight"}.intersection(lab)
                    and (jar["release"] or blocked == "MTB_JAR_SET"), "JAR refusal must precede launch")
        if jar["release"] and blocked not in {"MTB_JAR_SET", "MTB_RELEASE_INVALID"}:
            require(re.fullmatch("[0-9a-f]{40}", jar["sourceCommit"]), "Missing release pin")
    if "mcpPreflight" in lab:
        require(checks["mcp"], "Unplanned preflight")
        check_preflight(lab["mcpPreflight"], blocked)
    require(blocked not in MCP_BLOCKS or "mcpPreflight" in lab and "portCheck" not in lab,
            "MCP refusal must precede the port check")
    require(not checks["mcp"] or "portCheck" not in lab or "mcpPreflight" in lab, "Skipped MCP preflight")


def mcp_batch_records(root, batches, session):
    """The live acceptance script runs one positive and one intentional stop."""
    require(isinstance(batches, list) and len(batches)==2, "Expected two MCP batch probes")
    records = []
    for i, batch in enumerate(batches):
        run = batch["runId"]
        require(valid_id(run) and batch["worldSession"]==session
                and batch["status"]==("STOPPED" if i else "MATCHED")
                and batch["matched"] is (i==0) and batch["quarantined"] is (i==1)
                and isinstance(batch["tasks"],list) and len(batch["tasks"])==2, "Other batch")
        base = safe(root/"batches")
        body = safe(base/(run.lower()+".json")).read_bytes()
        plan = loads(body)
        require(digest(body)==batch["sha256"] and isinstance(plan,list) and len(plan)==2
                and canonical(batch)==canonical(read(base/(run.lower()+".result.json"))), "Batch mismatch")
        for j,(case,task) in enumerate(zip(plan,batch["tasks"])):
            scene = case["scenario"]
            key = check_task_id(task["taskId"])
            require(scene["runId"]==run and scene["worldSession"]==session and key==run+"."+scene["requestId"]
                    and task["expected"]==case["expected"] and task["sha256"]==digest(canonical(scene)),
                    "Other case")
            if i and j:
                require(task["submitted"] is False and task["state"]=="NOT_RUN" and "verdict" not in task
                        and not (root/"requests"/(key+".json")).exists() and not (root/"runs"/key).exists(),
                        "Unexpected submission")
            else:
                require(task["submitted"] is True and task["matched"] is (i==0)
                        and task["state"]=="FINISHED" and task["verdict"]==("PASS" if j else "OBSERVED"),
                        "Unexpected acceptance probe")
                records.append(task)
    require(len({t["taskId"] for t in records})==3,"Repeated batch receipt")
    return records


def linked_records(folder, lab, row):
    """Keep independently linked, completed prefixes even when a later check failed."""
    checks = lab.get("checks", {})
    rows = list(lab["tasks"])
    if not isinstance(checks, dict):
        row["issues"].append("MISSING_AUXILIARY_CHECK")
        return rows

    def incomplete(name):
        if "MISSING_AUXILIARY_CHECK" not in row["issues"]:
            row["issues"].append("MISSING_AUXILIARY_CHECK")
        if name not in row["missingChecks"]:
            row["missingChecks"].append(name)

    def add(name, records, *, calls=False):
        if not isinstance(records, list):
            incomplete(name)
            return
        for ref in records:
            try:
                # Status, denied calls, and many paged reads do not submit new tasks.
                if calls and ref.get("taskId") is None:
                    continue
                task = check_task_id(ref["taskId"])
                if calls:
                    ref = {"taskId": task, **({"verdict": ref["verdict"]} if ref.get("verdict") else {})}
                rows.append(ref)
            except ERRORS:
                incomplete(name)

    if checks.get("reuse") is True:
        import reuse
        try:
            receipt = read(folder/"reuse.json")
            add("reuse",receipt["tasks"])
            require(lab["reuse"]=="MATCH" and reuse.audit(folder.parent.parent,receipt), "Incomplete reset")
        except reuse.ERRORS:
            incomplete("reuse")
    elif "reuse" in lab or (folder/"reuse.json").exists():
        row["issues"].append("UNPLANNED_REUSE")

    if checks.get("suite") is True:
        try:
            suite = read(folder / "suite.json")
            require(all(suite[k] == lab[k] for k in ("worldSession","jarSha256","adapters")), "Other suite")
            for group in ("cases","guards","rejected"):
                add("suite", suite.get(group, []))
            if "replayed" in suite:
                add("suite", [suite["replayed"]])
            require(lab["suite"] is True and suite["matched"] is True and suite["cases"], "Incomplete suite")
        except ERRORS:
            incomplete("suite")
    elif "suite" in lab or (folder / "suite.json").exists():
        row["issues"].append("UNPLANNED_SUITE")

    if checks.get("mcp") is True:
        try:
            audit = read(folder / "mcp.json")
            require(all(audit["environment"][k] == lab[k] for k in ("worldSession","jarSha256")), "Other MCP run")
            if "scenario" in audit:
                add("mcp", [audit["scenario"]])
            add("mcp", audit.get("calls"), calls=True)
            if "batches" in audit or checks.get("batches") is True:
                add("mcp", mcp_batch_records(folder.parent.parent/"mtb",audit["batches"],lab["worldSession"]))
            require(lab["mcp"] == audit["verdict"] == "PASS" and "scenario" in audit
                    and audit["bridgeVersion"] == VERSION, "Incomplete MCP check")
            if "mcpPreflight" in lab:
                preflight = lab["mcpPreflight"]
                require(preflight["sdkVersion"] == audit["sdkVersion"]
                        and preflight["installed"] is audit["installed"], "Different MCP installation")
        except ERRORS:
            incomplete("mcp")
    elif "mcp" in lab or (folder / "mcp.json").exists():
        row["issues"].append("UNPLANNED_MCP")

    # lab.py records a GT group only after that phase returns. Never infer a missing --gt-id.
    planned, completed, groups = checks.get("gt", []), lab.get("gt", []), lab.get("gtRuns", {})
    if not isinstance(planned, list) or not all(isinstance(p, str) and p in GT for p in planned):
        row["issues"].append("GT_PHASE_MISMATCH")
        return rows
    if not isinstance(completed, list) or not isinstance(groups, dict):
        completed, groups = [], {}
        row["issues"].append("GT_PHASE_MISMATCH")
    elif completed != planned[:len(completed)] or set(groups) != set(completed):
        row["issues"].append("GT_PHASE_MISMATCH")
    for phase in planned:
        if phase not in completed or not valid_id(groups.get(phase)):
            incomplete("gt:" + phase)
            continue
        rows.extend({"taskId": groups[phase] + "." + request} for request in GT[phase])
    return rows


def task_summary(root, task, lab):
    """Keep the original verdict even for a deliberately broken or rejected input."""
    task = check_task_id(task)
    bridge = Bridge(root)
    summary = bridge.report(task)
    env = bridge.report(task, "environment.json")
    raw = Store(root).recording(task)
    require(summary["state"] in TERMINAL and summary["verdict"] in VERDICTS, "Unknown task outcome")
    require(raw is not None and digest(raw) == summary["sha256"]
            and task == summary["taskId"] == summary["runId"] + "." + summary["requestId"],
            "Mismatched recording")
    require(env["worldSession"] == summary["worldSession"] == lab["worldSession"]
            and env["world"] == "MTB_Test" and env["side"] == "dedicated_server"
            and env["mode"] == "real_ticks" and env.get("coldSeal")==lab.get("coldSeal")
            and all(env[k] == lab[k] for k in ("instance","profile","build","jarSha256","adapters")),
            "Different game or build")
    # A rejected negative vector may intentionally contain a stale session or invalid action.
    require(summary["mode"] in ("real_ticks","controlled_ticks"), "Unknown task mode")
    if summary["state"] != "REJECTED":
        scenario = bridge.export(task)
        controlled = any(s.get("op") == "time.window" for s in scenario["steps"])
        require(summary["mode"] == ("controlled_ticks" if controlled else "real_ticks"), "Wrong task mode")
        if controlled and summary["verdict"] in ("PASS", "OBSERVED"):
            gt_time = env["profile"] == "gtnh"
            require(lab.get("gtTimeExperiment",False) is gt_time
                    and (not gt_time or f"mtb_gt-{VERSION}.jar" in lab["artifacts"]
                         and env["adapters"].get("gt")==VERSION and not lab["clientArtifacts"])
                    and lab.get("timeControl") is True and env["profile"] in ("forge","gtnh")
                    and env["adapters"].get("time") == VERSION
                    and f"mtb_time-{VERSION}.jar" in lab["artifacts"], "Missing scheduler provenance")
            for step in scenario["steps"]:
                if step["op"] != "time.window":
                    continue
                row = summary["results"][step["id"]]
                require(not gt_time or row["scheduler"]=="gtnh-2.9.3-experimental" and 1 <= step["rate"] <= 3,
                        "Other GT time profile")
                require(row["mode"] == "controlled_ticks" and row["resumed"] is True
                        and 0 < row["ticks"] == row["grants"] == row["worldDelta"] <= step["ticks"]
                        and row["endTick"] - row["startTick"] == row["ticks"]
                        and row["resumeTick"] == row["endTick"] + 1
                        and (("at" not in step or row["xyz"] == step["at"])
                             and (row["stopReason"] == "LIMIT" and row["ticks"] == step["ticks"]
                                  and ("at" not in step or row["block"] != step["untilBlock"])
                                  or row["stopReason"] == "BLOCK" and "at" in step
                                  and row["block"] == step["untilBlock"]))
                        and row["requestedRate"] == step["rate"] and row["holdMs"] == step.get("holdMs",0)
                        and row["elapsedNs"] >= row["firstIntervalNs"] >= row["holdMs"] * 1000000,
                        "Inconsistent tick window")
        if summary["verdict"] in ("PASS", "OBSERVED"):
            steps = scenario["steps"]
            assertions = [s["id"] for s in steps if s["op"] in ASSERTIONS]
            require(summary["state"] == "FINISHED" and summary["firstDifference"] is None
                    and (summary["verdict"] == "PASS") == bool(assertions)
                    and type(summary["assertions"]) is int and len(assertions) == summary["assertions"]
                    and summary["completed"] == len(steps) and set(summary["results"]) == {s["id"] for s in steps}
                    and all(summary["results"][key].get("passed") is True for key in assertions),
                    "Incomplete success receipts")
    diff = summary.get("firstDifference") or {}
    result = {k:summary.get(k) for k in ("taskId","state","verdict","sha256","assertions","elapsedMs")}
    if summary["mode"] != "real_ticks":
        result["mode"] = summary["mode"]
    result.update(code=diff.get("code"), step=diff.get("step"), xyz=diff.get("xyz"))
    return result


def same_receipt(ref, item):
    keys = ("state", "verdict", "sha256", "assertions", "elapsedMs", "code", "step", "xyz")
    if any(k in ref and canonical(ref[k]) != canonical(item.get(k)) for k in keys):
        return False
    if "firstDifference" in ref:
        diff = {} if ref["firstDifference"] is None else ref["firstDifference"]
        return isinstance(diff, dict) and all(canonical(diff.get(k)) == canonical(item.get(k))
                                              for k in ("step", "code", "xyz"))
    return True


def inspect(folder, target):
    tag = folder.name.removeprefix("lab-")
    row = {"runId":tag if valid_id(tag) else "invalid", "state":"REVIEW", "tasks":[], "issues":[],
           "missing":[], "missingChecks":[], "notReached":[]}
    issue = row["issues"].append
    try:
        require(valid_id(tag), "Unknown run ID")
        lab = read(safe(folder) / "lab.json")
        require(lab["runId"] == tag, "Lab name mismatch")
        row.update({k:lab.get(k) for k in ("profile","worldSession","matched","clean","serverExit","clientExit",
                                         "peerExit","serverStarted","memoryPlan","blocked","artifacts","clientArtifacts",
                                         "blueprintThroughput","timeControl","gtTimeExperiment","coldSeal")})
        row.update({k:lab[k] for k in sorted(LAUNCH_FIELDS) if k in lab})
        if "phaseMs" in lab:
            try:
                row["phaseMs"] = durations([lab])[0]["phaseMs"]
            except ERRORS:
                issue("TIMING_EVIDENCE")
        planned = {check_task_id(r["taskId"]):r for r in lab["planned"]}
        require(len(planned) == len(lab["planned"]), "Duplicate planned case")
        actual = [check_task_id(r["taskId"]) for r in lab["tasks"]]
        submitted = set(actual)
        row["missing"] = [name for name in planned if name not in submitted]
        try:
            check_launch(folder, lab)
        except ERRORS:
            issue("LAUNCH_EVIDENCE")
        if lab["serverStarted"] is not True:
            if not row["issues"]:
                row["state"] = "NOT_STARTED"
                issue("SERVER_NOT_STARTED")
                return row
            if not valid_id(lab.get("worldSession")):
                return row
        require(valid_id(lab.get("worldSession")), "Missing session")
        if (list(planned) != actual or not all(r.get("matched") is True and r.get("worldSession") == lab["worldSession"]
                                                and r["taskId"].startswith(tag + ".") for r in lab["tasks"])):
            issue("CASE_MISSING_OR_UNEXPECTED")
        if lab["matched"] is not True or lab.get("clean") is not True or lab.get("clientForced") or "error" in lab:
            issue("BATCH_INCOMPLETE")
        clients = lab["clientArtifacts"]
        exits = ["serverExit"] + [{"viewer":"clientExit","viewer2":"peerExit"}[actor] for actor in clients]
        if LAUNCH_FIELDS.intersection(lab):
            exits.append("launcherExit")
        if set(clients) != set(lab.get("clientLogin", {})) or any(
                type(lab.get(key)) is not int or lab[key] != 0 for key in exits):
            issue("PROCESS_EVIDENCE")
        server = lab["artifacts"]
        main = f"MineTestBridge-{VERSION}.jar"
        build = lab["build"]
        if (lab.get("jarPreflight", {}).get("sourceCommit", target["commit"]) != target["commit"]
                or lab["jarSha256"] != target["jars"][main] or server.get(main) != lab["jarSha256"]
                or build.get("version") != VERSION or build.get("sourceCommit") != target["commit"]
                or build.get("sourceDirty") is not False
                or any(name not in target["jars"] or target["jars"][name] != value for name,value in server.items())):
            issue("RELEASE_MISMATCH")
        try:
            verify_pairing(server, clients)
        except ValueError:
            issue("CLIENT_JAR_MISMATCH")
        records = linked_records(folder, lab, row)
        tasks, unexpected, mismatches = {}, set(), set()
        root = folder.parent.parent / "mtb"
        for ref in records:
            name = check_task_id(ref["taskId"])
            if name not in tasks:
                try:
                    item = task_summary(root, name, lab)
                except ERRORS:
                    item = {"taskId":name, "state":"UNVERIFIED", "verdict":None}
                    issue("TASK_EVIDENCE:" + name)
                row["tasks"].append(item)
                tasks[name] = item
            item = tasks[name]
            if name not in mismatches and not same_receipt(ref, item):
                mismatches.add(name)
                issue("RECEIPT_MISMATCH:" + name)
            if name in planned and name not in unexpected:
                plan = planned[name]
                if (item.get("state") != "FINISHED" or item["verdict"] != plan["expected"]
                        or plan["code"] and plan["code"] != item.get("code")):
                    unexpected.add(name)
                    issue("UNEXPECTED_RESULT:" + name)
        # Only the direct case list carries a unique operator expectation.
        for ref in lab["tasks"]:
            name = ref["taskId"]
            item = tasks[name]
            expected = planned.get(name, {}).get("expected")
            if (expected not in VERDICTS or actual.count(name) != 1 or not name.startswith(tag + ".")
                    or item["state"] == "UNVERIFIED" or ref.get("worldSession") != lab["worldSession"]):
                continue
            if ref.get("expected", expected) != expected:
                issue("EXPECTATION_MISMATCH:" + name)
                continue
            if all(key in ref for key in ("state", "verdict", "sha256", "assertions")):
                item.update(expected=expected, matched=ref.get("matched") is True
                            and name not in mismatches and name not in unexpected)
        # A failed, verified direct case stops lab.py before the next submission. Missing
        # evidence alone (e.g. a transport timeout) never establishes that a case did not run.
        if (row["missing"] and actual and list(planned)[:len(actual)] == actual
                and lab["matched"] is False and lab["tasks"][-1].get("matched") is False
                and all(ref.get("matched") is True for ref in lab["tasks"][:-1])
                and all(ref.get("worldSession") == lab["worldSession"] for ref in lab["tasks"])
                and lab["serverStarted"] is True and "LAUNCH_EVIDENCE" not in row["issues"]
                and unexpected == {actual[-1]} and submitted.isdisjoint(mismatches)
                and tasks[actual[-1]]["state"] == "FINISHED" and not set(row["missing"]).intersection(tasks)):
            row["notReached"] = row["missing"].copy()
        if not tasks:
            issue("NO_TASK_RECEIPTS")
        if not row["issues"]:
            row["state"] = "CONSISTENT"
    except ERRORS:
        issue("INVALID_OR_INCOMPLETE_LAB")
    return row


def collect(work, target, expected):
    work = safe(work.absolute())
    require(len(set(expected)) == len(expected) and all(valid_id(tag) for tag in expected), "Invalid expected batches")
    # Only the runbook's direct servers and its one-level native groups are in scope.
    paths = sorted(path for pattern in ("*/supervisor/lab-*", "*/*/supervisor/lab-*")
                   for path in work.glob(pattern))
    labs = [inspect(path, target) for path in paths]
    counts = Counter(lab["runId"] for lab in labs)
    sessions = Counter(lab["worldSession"] for lab in labs if isinstance(lab.get("worldSession"), str))
    for lab in labs:
        key = lab.get("worldSession")
        if counts[lab["runId"]] > 1 or (isinstance(key, str) and sessions[key] > 1):
            lab["issues"].append("DUPLICATE_BATCH_OR_SESSION")
            lab["state"] = "REVIEW"
    for tag in expected:
        if tag not in counts:
            labs.append({"runId":tag,"state":"NOT_RUN","issues":["MISSING_LAB"],"tasks":[]})
    totals = Counter(item.get("verdict") or "UNVERIFIED" for lab in labs for item in lab["tasks"])
    ok = bool(labs) and all(lab["state"] == "CONSISTENT" for lab in labs)
    return {"scope":"lab_receipts_only","sourceCommit":target["commit"],"status":"CONSISTENT" if ok else "REVIEW",
            "expected":expected,"counts":dict(totals),"labs":labs}


def check_cell(row, key):
    """Only specific status codes and bounded numeric fields belong in Markdown."""
    data = row.get(key)
    if not isinstance(data, dict):
        return "—"
    parts = []
    if data.get("status") in ("READY", "AVAILABLE", "BLOCKED"):
        parts.append(data["status"])
    if isinstance(data.get("code"), str) and data["code"] in BLOCKS:
        parts.append(data["code"])
    if key == "mcpPreflight":
        if type(data.get("installed")) is bool:
            parts.append("wheel" if data["installed"] else "源码")
        for field in ("sdkVersion", "bridgeVersion", "packageVersion", "serverVersion"):
            version = data.get(field)
            if isinstance(version, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version) and len(version) <= 32:
                parts.append(f"{field}={version}")
        if data.get("warning") == "MCP_SDK_NOT_REFERENCE":
            parts.append("MCP_SDK_NOT_REFERENCE")
    else:
        for field in ("port", "attempts", "waitMs", "waitSeconds", "errno"):
            if type(data.get(field)) is int and 0 <= data[field] < 2**31:
                parts.append(f"{field}={data[field]}")
    return " ".join(parts) or "—"


def yes_no(value):
    return "是" if value is True else "否" if value is False else "—"


def process_cell(row, role):
    value = yes_no(row.get(role+"Started"))
    code = row.get(role+"Exit")
    return value + (f" / {code}" if type(code) is int and -(2**31) <= code < 2**32 else "")


def markdown(data):
    lines = ["# MTB 批次核对", "", f"提交 `{data['sourceCommit']}`，回执核对结果 `{data['status']}`。",
             "仅核对已列出批次的来源和回执。业务结论、故障预期、截图和独立审计另查。", "",
             "| 运行号 | 核对 | 任务数 | 启动器 / 退出码 | JVM / 退出码 | 正常停服 | 启动阻塞 | 待查 |",
             "| --- | --- | ---: | --- | --- | --- | --- | --- |"]
    if "frozenScope" in data:
        lines.insert(2, f"本地冻结开发构建（{data['frozenScope']}），未做发行包验收。")
    # Run IDs, issues and missing task IDs below were validated or generated by collect().
    for row in data["labs"]:
        notes = "、".join(row["issues"]) or "—"
        blocked = row.get("blocked")
        if not isinstance(blocked, str) or blocked not in BLOCKS:
            blocked = "—"
        lines.append(f"| {row['runId']} | {row['state']} | {len(row['tasks'])} | {process_cell(row,'launcher')} "
                     f"| {process_cell(row,'server')} | {yes_no(row.get('clean'))} | {blocked} | {notes} |")
    checks = ("portCheck", "portRecheck", "mcpPreflight")
    with_checks = [row for row in data["labs"] if any(key in row for key in checks)]
    if with_checks:
        lines += ["", "| 运行号 | portCheck | portRecheck | mcpPreflight |", "| --- | --- | --- | --- |"]
        for row in with_checks:
            lines.append(f"| {row['runId']} | " + " | ".join(check_cell(row, k) for k in checks) + " |")
    gaps = [row for row in data["labs"] if row.get("missing") or row.get("missingChecks")]
    if gaps:
        lines += ["", "| 运行号 | 缺少直接回执 missing | 确认未进入 notReached | 未完成检查 missingChecks |",
                  "| --- | --- | --- | --- |"]
        for row in gaps:
            cells = ["、".join(row[k]) or "—" for k in ("missing","notReached","missingChecks")]
            lines.append(f"| {row['runId']} | " + " | ".join(cells) + " |")
    lines += ["", "| 任务 | 终态 | 原结论 | 断言 | 首错步骤 | 偏差码 | 坐标 | 调度 |",
              "| --- | --- | --- | ---: | --- | --- | --- | --- |"]
    for row in data["labs"]:
        for task in row["tasks"]:
            assertions, step, code, xyz = (task.get(k) for k in ("assertions","step","code","xyz"))
            fields = [task["taskId"], task["state"], task["verdict"] or "—",
                      str(assertions) if type(assertions) is int and 0 <= assertions < 2**31 else "—",
                      step if valid_id(step) else "—",
                      code if isinstance(code, str) and re.fullmatch("[A-Z][A-Z0-9_]{0,63}", code) else "—",
                      str(xyz) if isinstance(xyz, list) and len(xyz) == 3 and
                      all(type(v) is int and -(2**31) <= v < 2**31 for v in xyz) else "—",
                      "—" if task.get("state")=="UNVERIFIED" else ("受控" if task.get("mode")=="controlled_ticks" else "原速")]
            lines.append("| " + " | ".join(fields) + " |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--work", type=Path, required=True, help="Closed private runbook work directory")
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument("--release", type=Path, default=ROOT / "RELEASE.json", help="Previously verified RELEASE.json")
    origin.add_argument("--frozen", type=Path, help="Local worktree retained by tools/freeze.py")
    parser.add_argument("--expect", nargs="+", required=True, help="Required lab run IDs, without the lab- prefix")
    parser.add_argument("--out", type=Path, required=True, help="New directory for index.json and index.md")
    args = parser.parse_args()
    target = frozen_info(args.frozen) if args.frozen else release_info(args.release)
    data = collect(args.work, target, args.expect)
    if args.frozen:
        data["frozenScope"] = target["frozenScope"]
    args.out.mkdir(mode=0o700, exist_ok=False)
    with (args.out / "index.json").open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
    with (args.out / "index.md").open("x", encoding="utf-8") as file:
        file.write(markdown(data))
    print(json.dumps({key:data[key] for key in ("status","counts","sourceCommit")}))
    return 0 if data["status"] == "CONSISTENT" else 1


if __name__ == "__main__":
    sys.exit(main())
