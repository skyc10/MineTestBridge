"""Read task indexes, sealed lab receipts or one task's journal. No game or job control."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from instance import BASE, require, safe
sys.path.insert(0, str(BASE / "sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads
from mtb.bridge import TERMINAL, VERDICTS
from mtb.protocol import check_task_id, digest, valid_id
from mtb.store import Store

PHASES = ("preflight", "startup", "reuse", "serverSuite", "mcp", "gt", "login", "peerLogin",
          "cases", "reconnect", "interactive", "cleanup")


def number(value):
    require(type(value) is int and 0 <= value < 2**63, "Invalid counter or clock")
    return value


def read(path):
    require(safe(path).stat().st_size <= 16 * 1024 * 1024, "Oversized input")
    result = loads(path.read_bytes())
    require(isinstance(result, dict), "Expected an object")
    return result


def durations(labs):
    """Report only intervals the archive supports. Old login spans may include earlier server work."""
    rows = []
    for lab in labs:
        tag = lab["runId"]
        require(valid_id(tag), "Invalid run identifier")
        row = {"runId": tag, "clean": lab.get("clean") is True if "clean" in lab else None}
        if "phaseMs" in lab:
            parts = lab["phaseMs"]
            require(isinstance(parts, dict) and {"preflight", "cleanup"} <= parts.keys() <= set(PHASES),
                    "Invalid phase timing")
            row["phaseMs"] = {name: number(parts[name]) for name in PHASES if name in parts}
            row["trackedMs"] = sum(row["phaseMs"].values())
        if "startedMs" in lab and "endedMs" in lab:
            start, end = number(lab["startedMs"]), number(lab["endedMs"])
            row["wallMs"] = number(end - start)
            if "serverReadyMs" in lab:
                ready = number(lab["serverReadyMs"])
                require(start <= ready <= end, "READY outside batch")
                row["startToReadyMs"] = ready - start
                if "loginMs" in lab:
                    login = number(lab["loginMs"])
                    require(ready <= login <= end, "Login outside batch")
                    row["startToLoginMs"] = login - start
        rows.append(row)
    return rows


def index_report(doc):
    """Count attempts, including deliberately blocked cases. Two instances may share a task ID."""
    labs = doc.get("labs", [])
    require(isinstance(labs, list), "Invalid batch list")
    flat = "tasks" in doc
    records = doc["tasks"] if flat else [task for lab in labs for task in lab.get("tasks", [])]
    require(isinstance(records, list) and (records or labs), "No receipts")
    counts, ids, by_request = Counter(), Counter(), Counter()
    seen, attempts = set(), []
    for source in records:
        name = check_task_id(source["taskId"])
        if source.get("archive") is not None:
            archive = source["archive"]
            require(isinstance(archive, str) and archive and archive not in seen, "Duplicate archive")
            seen.add(archive)
        verdict = source.get("verdict") or "UNVERIFIED"
        state = source.get("state")
        require((state in TERMINAL and verdict in VERDICTS)
                or (state == verdict == "UNVERIFIED"), "Unknown task outcome")
        ms = source.get("elapsedMs")
        if ms is not None:
            by_request[name.split(".", 1)[1]] += number(ms)
        ids[name] += 1
        counts[verdict] += 1
        attempts.append({"taskId": name, "occurrence": ids[name], "state": state, "verdict": verdict, "elapsedMs": ms})
    if "counts" in doc:
        require(canonical(doc["counts"]) == canonical(dict(counts)), "Outcome totals differ from index")
    return {"scope": "task_durations", "attempts": len(records), "distinctTaskIds": len(ids),
            "withoutElapsed": sum(row["elapsedMs"] is None for row in attempts), "counts": dict(counts),
            "sumTaskMs": sum(by_request.values()), "byRequestMs": dict(by_request.most_common()),
            "tasks": sorted(attempts, key=lambda x: -(x["elapsedMs"] or 0)), "labs": durations(labs)}


def lab_report(work):
    work = safe(work.absolute())
    folders = sorted(folder for pattern in ("*/supervisor/lab-*", "*/*/supervisor/lab-*")
                     for folder in work.glob(pattern))
    require(folders, "No lab receipts")
    labs = []
    for folder in folders:
        lab = read(safe(folder) / "lab.json")
        require("endedMs" in lab and folder.name == "lab-" + lab["runId"], "Unclosed or unrelated batch")
        labs.append(lab)
    return {"scope": "lab_intervals", "labs": durations(labs)}


def event_spans(task, summary, scene, events):
    """Measure INTENT -> CONFIRMED or ERROR. Never count an interrupted intent as complete."""
    steps = [(step["id"], step["op"]) for step in scene["steps"]]
    require(len({step for step, _ in steps}) == len(steps) and steps, "Invalid action plan")
    active = None
    confirmed = set()
    failure = None
    rows = []
    end = last = None
    clock = number(summary["startedMs"])
    deadline = clock + number(summary["elapsedMs"])
    for seq, row in enumerate(events, 1):
        kind = row["type"]
        require(end is None and number(row["seq"]) == seq and row["runId"] + "." + row["requestId"] == task,
                "Invalid event sequence")
        now = number(row["timeMs"])
        require(clock <= now <= deadline, "Wall clock moved backwards or lies outside receipt")
        clock = now
        if seq == 1:
            require(kind == "RECEIVED" and row["data"]["sha256"] == summary["sha256"],
                    "No matching request receipt")
        elif kind in TERMINAL:
            require(kind == summary["state"] and row["data"]["verdict"] == summary["verdict"]
                    and canonical(row["data"].get("firstDifference")) == canonical(summary.get("firstDifference")),
                    "Terminal receipt differs from journal")
            end = kind
        else:
            step, op = row["step"], row["op"]
            require(failure is None and len(rows) < len(steps) and (step, op) == steps[len(rows)],
                    "Unrelated, repeated or out-of-order action")
            if kind == "INTENT":
                require(active is None, "Concurrent intents")
                active = (step, op, now)
            else:
                require(active and (step, op) == active[:2] and kind in ("PROGRESS", "CONFIRMED", "ERROR"),
                        "Missing matching intent")
                if kind != "PROGRESS":
                    if kind == "CONFIRMED":
                        require(canonical(row["data"]) == canonical(summary["results"][step]),
                                "Confirmation differs from final data")
                        confirmed.add(step)
                    else:
                        require(row["data"]["step"] == step, "Error attributed to another step")
                        failure = row["data"]
                    rows.append({"op": op, "step": step, "elapsedMs": now - active[2], "outcome": kind})
                    active = None
        last = row
    require(last and (end or summary["state"] == "INDETERMINATE"), "Missing final event")
    require(confirmed == set(summary["results"]) and
            ("completed" not in summary or number(summary["completed"]) == len(confirmed)),
            "Confirmed action set differs from receipt")
    if summary["state"] == "FINISHED":
        require(not active, "Unsettled action")
        if summary["verdict"] in ("PASS", "OBSERVED"):
            require(failure is None and summary.get("firstDifference") is None and len(confirmed) == len(steps),
                    "Missing confirmations for successful task")
        else:
            require(failure is not None and canonical(failure) == canonical(summary.get("firstDifference")),
                    "No matching failure evidence")
    else:
        require(summary["verdict"] not in ("PASS", "OBSERVED"), "Success without a finished task")
    totals, calls = Counter(), Counter()
    for row in rows:
        totals[row["op"]] += row["elapsedMs"]
        calls[row["op"]] += 1
    pending = None if not active else {"step": active[0], "op": active[1], "observedMs": clock - active[2]}
    return {"scope": "event_intervals", "taskId": task, "state": summary["state"], "verdict": summary["verdict"],
            "elapsedMs": summary["elapsedMs"], "settledMs": sum(totals.values()), "pending": pending,
            "byOp": [{"op": name, "calls": calls[name], "elapsedMs": total} for name, total in totals.most_common()],
            "steps": rows}


def run_report(folder):
    folder = safe(folder.absolute())
    require(folder.parent.name == "runs", "Select one local runs/<taskId> directory")
    task = check_task_id(folder.name)
    root = safe(folder.parent.parent)
    bridge = Bridge(root)
    summary = bridge.wait(task, timeout=0)
    raw = Store(root).recording(task)
    require(raw is not None and digest(raw) == summary["sha256"], "Scenario digest mismatch")
    scene = bridge.export(task)
    require(scene["runId"] + "." + scene["requestId"] == task and scene["worldSession"] == summary["worldSession"],
            "Wrong task or world session")
    return event_spans(task, summary, scene, bridge.events(task))


def markdown(data):
    lines = ["# MTB 用时分析", "", "时间单位均为毫秒。这里只统计已留存的回执，游戏结论保持原样。", ""]
    if data["scope"] == "task_durations":
        lines += [f"{data['attempts']} 条记录，{data['distinctTaskIds']} 个不同任务号。"
                  f"有耗时的任务累计 {data['sumTaskMs']}，缺少耗时 {data['withoutElapsed']} 条。",
                  "不同实例中的同号尝试分别计入。任务累计不含启服、登录或排队，不能当作整轮历时。", "",
                  "| 最长的 20 条任务 | 同号次序 | 终态 | 结论 | 任务耗时 |",
                  "| --- | ---: | --- | --- | ---: |"]
        for row in data["tasks"][:20]:
            ms = row["elapsedMs"] if row["elapsedMs"] is not None else "—"
            lines.append(f"| {row['taskId']} | {row['occurrence']} | {row['state']} | {row['verdict']} | {ms} |")
    if data["scope"] == "event_intervals":
        lines += [f"任务 {data['taskId']}，{data['state']} / {data['verdict']}。"
                  f"任务耗时 {data['elapsedMs']}，已确认或报错的操作累计 {data['settledMs']}。",
                  "从写入意图到确认或错误，包括游戏、传输和等待时间。未决操作单列，不据此重发。", ""]
        if data["pending"]:
            item = data["pending"]
            lines += [f"未决操作 {item['step']}，{item['op']}。已观察 {item['observedMs']}。", ""]
        lines += ["| 操作 | 次数 | 累计 |", "| --- | ---: | ---: |"]
        for row in data["byOp"]:
            lines.append(f"| {row['op']} | {row['calls']} | {row['elapsedMs']} |")
    measured = [row for row in data.get("labs", []) if "wallMs" in row or "trackedMs" in row]
    if measured:
        lines += ["", "## 批次", "", "从运行器内部计时，未计入共享锁排队和准备显示环境。"
                  "到登录的累计时间可能包括登录前的检查。分段仅显示实际记录到的区间。", "",
                  "| 运行号 | 总时长 | 启动至就绪 | 启动至登录 | 实际分段 |", "| --- | ---: | ---: | ---: | --- |"]
        for row in measured:
            stages = "、".join(f"{key} {v}" for key, v in row.get("phaseMs", {}).items()) or "—"
            lines.append(f"| {row['runId']} | {row.get('wallMs',row.get('trackedMs','—'))} | "
                         f"{row.get('startToReadyMs','—')} | {row.get('startToLoginMs','—')} | {stages} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--index", type=Path, help="Closed flat or nested batch index")
    source.add_argument("--work", type=Path, help="Private directory containing stopped lab instances")
    source.add_argument("--run", type=Path, help="One completed or interrupted runs/<taskId> directory")
    parser.add_argument("--out", type=Path, help="New directory for timings.json and timings.md. Default JSON stdout.")
    args = parser.parse_args()
    if args.index:
        data = index_report(read(args.index.absolute()))
    elif args.work:
        data = lab_report(args.work)
    else:
        data = run_report(args.run)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
        with (args.out / "timings.json").open("x", encoding="utf-8") as file:
            file.write(text + "\n")
        with (args.out / "timings.md").open("x", encoding="utf-8") as file:
            file.write(markdown(data))
    else:
        print(text)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, BridgeError) as error:
        sys.exit(f"Timing records unavailable: {error}")
