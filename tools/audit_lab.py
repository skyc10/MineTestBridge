"""Index closed lab runs against this release. No job control, world access, or network activity."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

from build import MODS, ROOT, VERSION
from instance import require, safe
from lab import verify_pairing

sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads
from mtb.protocol import ASSERTIONS, check_task_id, digest, valid_id
from mtb.store import Store

GT = {"discover":("discovery",), "fixtures":("fixtures","occupied","forbidden"),
      "reload":("reload",), "ports":("ports","ports-missing")}
ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, BridgeError)
HASH = re.compile("[0-9a-f]{64}")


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
    jars = {name:meta["artifacts"]["dist/" + name] for name in names}
    require(all(HASH.fullmatch(value) for value in jars.values()), "Missing release digest")
    return {"commit":meta["sourceCommit"], "jars":jars}


def linked_records(folder, lab):
    """Include auxiliary suite, installed MCP and GT tasks, not just direct --case arguments."""
    checks = lab["checks"]
    rows = list(lab["tasks"])
    if checks["suite"]:
        suite = read(folder / "suite.json")
        require(lab["suite"] is True and suite["matched"] is True and suite["cases"]
                and all(suite[k] == lab[k] for k in ("worldSession","jarSha256","adapters")),
                "Incomplete suite")
        for group in ("cases","guards","rejected"):
            rows.extend(suite.get(group, []))
        if "replayed" in suite:
            rows.append(suite["replayed"])
    if checks["mcp"]:
        audit = read(folder / "mcp.json")
        require(lab["mcp"] == audit["verdict"] == "PASS" and audit["bridgeVersion"] == VERSION
                and all(audit["environment"][key] == lab[key] for key in ("worldSession","jarSha256")),
                "Incomplete MCP check")
        rows.append(audit["scenario"])
        for call in audit["calls"]:
            if call.get("taskId"):
                ref = {"taskId":call["taskId"]}
                if call.get("verdict"):
                    ref["verdict"] = call["verdict"]
                rows.append(ref)
    require(checks["gt"] == lab.get("gt", []), "Missing GT phase")
    for phase in checks["gt"]:
        for request in GT[phase]:
            rows.append({"taskId":lab["gtRuns"][phase] + "." + request})
    return rows


def task_summary(root, task, lab):
    """Keep the original verdict even for a deliberately broken or rejected input."""
    task = check_task_id(task)
    bridge = Bridge(root)
    summary = bridge.report(task)
    env = bridge.report(task, "environment.json")
    raw = Store(root).recording(task)
    require(raw is not None and digest(raw) == summary["sha256"]
            and task == summary["taskId"] == summary["runId"] + "." + summary["requestId"],
            "Mismatched recording")
    require(env["worldSession"] == summary["worldSession"] == lab["worldSession"]
            and env["world"] == "MTB_Test" and env["side"] == "dedicated_server"
            and summary["mode"] == env["mode"] == "real_ticks"
            and all(env[k] == lab[k] for k in ("instance","profile","build","jarSha256","adapters")),
            "Different game or build")
    # A rejected negative vector may intentionally contain a stale session or invalid action.
    if summary["state"] != "REJECTED":
        scenario = bridge.export(task)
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
    result.update(code=diff.get("code"), step=diff.get("step"), xyz=diff.get("xyz"))
    return result


def inspect(folder, target):
    tag = folder.name.removeprefix("lab-")
    row = {"runId":tag if valid_id(tag) else "invalid", "state":"REVIEW", "tasks":[], "issues":[]}
    issue = row["issues"].append
    try:
        require(valid_id(tag), "Unknown run ID")
        lab = read(safe(folder) / "lab.json")
        require(lab["runId"] == tag, "Lab name mismatch")
        row.update({k:lab.get(k) for k in ("profile","worldSession","matched","clean","serverExit","clientExit",
                                         "peerExit","serverStarted","memoryPlan","blocked","artifacts","clientArtifacts")})
        planned = {check_task_id(r["taskId"]):r for r in lab["planned"]}
        require(len(planned) == len(lab["planned"]), "Duplicate planned case")
        actual = [r["taskId"] for r in lab["tasks"]]
        row["missing"] = sorted(set(planned) - set(actual))
        if lab["serverStarted"] is not True:
            row["state"] = "NOT_STARTED"
            issue("SERVER_NOT_STARTED")
            return row
        require(valid_id(lab.get("worldSession")), "Missing session")
        if (list(planned) != actual or not all(r.get("matched") is True and r.get("worldSession") == lab["worldSession"]
                                                and r["taskId"].startswith(tag + ".") for r in lab["tasks"])):
            issue("CASE_MISSING_OR_UNEXPECTED")
        if lab["matched"] is not True or lab.get("clean") is not True or lab.get("clientForced") or "error" in lab:
            issue("BATCH_INCOMPLETE")
        clients = lab["clientArtifacts"]
        exits = ["serverExit"] + [{"viewer":"clientExit","viewer2":"peerExit"}[actor] for actor in clients]
        if set(clients) != set(lab.get("clientLogin", {})) or any(
                type(lab.get(key)) is not int or lab[key] != 0 for key in exits):
            issue("PROCESS_EVIDENCE")
        server = lab["artifacts"]
        main = f"MineTestBridge-{VERSION}.jar"
        build = lab["build"]
        if (lab["jarSha256"] != target["jars"][main] or server.get(main) != lab["jarSha256"]
                or build.get("version") != VERSION or build.get("sourceCommit") != target["commit"]
                or build.get("sourceDirty") is not False
                or any(name not in target["jars"] or target["jars"][name] != value for name,value in server.items())):
            issue("RELEASE_MISMATCH")
        try:
            verify_pairing(server, clients)
        except ValueError:
            issue("CLIENT_JAR_MISMATCH")
        try:
            records = linked_records(folder, lab)
        except ERRORS:
            issue("MISSING_AUXILIARY_CHECK")
            records = lab["tasks"]
        tasks = {}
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
            mismatch = any(k in ref and canonical(ref[k]) != canonical(item.get(k))
                           for k in ("state","verdict","sha256","assertions","elapsedMs","code","xyz"))
            if "firstDifference" in ref:
                diff = ref["firstDifference"] or {}
                mismatch |= any(canonical(diff.get(k)) != canonical(item.get(k)) for k in ("step","code","xyz"))
            if mismatch:
                issue("RECEIPT_MISMATCH:" + name)
            if name in planned:
                plan = planned[name]
                if (item.get("state") != "FINISHED" or item["verdict"] != plan["expected"]
                        or plan["code"] and plan["code"] != item.get("code")):
                    issue("UNEXPECTED_RESULT:" + name)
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


def markdown(data):
    lines = ["# MTB 批次核对", "", f"提交 `{data['sourceCommit']}`，回执核对结果 `{data['status']}`。",
             "仅核对已列出批次的来源和回执。业务结论、故障预期、截图和独立审计另查。", "",
             "| 运行号 | 核对 | 任务数 | 正常停服 | 待查 |", "| --- | --- | ---: | --- | --- |"]
    for row in data["labs"]:
        notes = "、".join(row["issues"]) or "—"
        clean = "是" if row.get("clean") is True else "否" if row.get("clean") is False else "—"
        lines.append(f"| {row['runId']} | {row['state']} | {len(row['tasks'])} | {clean} | {notes} |")
    lines += ["", "| 任务 | 终态 | 原结论 | 断言 | 偏差码 | 坐标 |", "| --- | --- | --- | ---: | --- | --- |"]
    for row in data["labs"]:
        for task in row["tasks"]:
            def cell(key):
                text = str(task.get(key))
                return text if re.fullmatch(r"[a-zA-Z0-9_.\[\] ,\-]{1,140}", text) and text != "None" else "—"
            lines.append("| " + " | ".join(cell(k) for k in ("taskId","state","verdict","assertions","code","xyz")) + " |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--work", type=Path, required=True, help="Closed private runbook work directory")
    parser.add_argument("--release", type=Path, default=ROOT / "RELEASE.json", help="Previously verified RELEASE.json")
    parser.add_argument("--expect", nargs="+", required=True, help="Required lab run IDs, without the lab- prefix")
    parser.add_argument("--out", type=Path, required=True, help="New directory for index.json and index.md")
    args = parser.parse_args()
    data = collect(args.work, release_info(args.release), args.expect)
    args.out.mkdir(mode=0o700, exist_ok=False)
    with (args.out / "index.json").open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
    with (args.out / "index.md").open("x", encoding="utf-8") as file:
        file.write(markdown(data))
    print(json.dumps({key:data[key] for key in ("status","counts","sourceCommit")}))
    return 0 if data["status"] == "CONSISTENT" else 1


if __name__ == "__main__":
    sys.exit(main())
