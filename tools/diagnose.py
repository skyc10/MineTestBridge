"""Summarize one archived MTB task without submitting, replaying or editing it."""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

from instance import require, safe
from timings import event_spans, number
from mtb import Bridge, BridgeError
from mtb.protocol import check_task_id
from mtb.store import Store


CHECKS = {
    "CONDITION_TIMEOUT": "核对条件、连续命中要求和漏采 tick。超时本身无法证明机器故障。",
    "SERVER_STOP": "先核对停服前的持久化状态和未决动作的副作用。禁止盲目重发。",
    "CLIENT_DESYNC": "对照服务端库存和各客户端同一槽位的读数。差异无法单独证明网络故障。",
    "NO_FRAME_OVERLAP": "检查两个客户端的采样窗口和就绪时间。本轮无法证明两端渲染采样有重叠。",
}


def vector(value, size, minimum=0):
    require(isinstance(value, list) and len(value) == size and
            all(type(n) is int and minimum <= n < 2**31 for n in value), "Invalid vector")
    return value


def difference(raw, scene):
    if raw is None:
        return None
    code = raw["code"]
    require(re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code), "Invalid code")
    facts = {"code": code}
    if "step" in raw:
        require(raw["step"] in {s["id"] for s in scene["steps"]}, "Unrelated step")
        facts["step"] = raw["step"]
    if "xyz" in raw:
        facts["xyz"] = vector(raw["xyz"], 3, -(2**31))
    if code == "CONDITION_TIMEOUT" and "window" in raw:
        keys = "firstTick lastTick elapsed samples stable required longest missedTicks".split()
        window = {k: number(raw["window"][k]) for k in keys}
        require(window["lastTick"] - window["firstTick"] == window["elapsed"]
                and window["samples"] + window["missedTicks"] == window["elapsed"] + 1
                and window["stable"] <= window["longest"] <= window["samples"]
                and window["required"] > 0 and window["samples"] > 0, "Invalid observation window")
        facts["window"] = window
    if code == "CLIENT_DESYNC":
        for key, size in (("expected", 2), ("actual", 2), ("serverCounts", 3)):
            if key in raw:
                facts[key] = vector(raw[key], size)
        who = raw.get("participant")
        if who in ("viewer", "viewer2"):
            facts["participant"] = who
            client = raw.get("sync", {}).get(who, {}).get("client", {})
            if "elapsedClientTicks" in client:
                facts["elapsedClientTicks"] = number(client["elapsedClientTicks"])
    if code == "NO_FRAME_OVERLAP" and "frameSync" in raw:
        overlap = raw["frameSync"]["frames"]["signedOverlapMs"]
        require(type(overlap) in (int, float) and -(2**63) <= overlap <= 0, "Invalid overlap")
        facts["signedOverlapMs"] = overlap
    return facts


def diagnose(folder):
    folder = safe(folder.absolute())
    require(folder.parent.name == "runs", "Expected runs/<taskId>")
    task = check_task_id(folder.name)
    root = safe(folder.parent.parent)
    bridge, store = Bridge(root), Store(root)
    summary = bridge.wait(task, timeout=0)
    scene = bridge.export(task)
    tail = deque(maxlen=12)

    def events():
        for row, _ in store.journal(task, terminal=True):
            item = {"seq": row["seq"], "tick": number(row["tick"]), "type": row["type"]}
            if row["type"] in ("INTENT", "PROGRESS", "CONFIRMED", "ERROR"):
                item.update(step=row["step"], op=row["op"])
            tail.append(item)
            yield row

    spans = event_spans(task, summary, scene, events())
    last = next((s for s in reversed(spans["steps"]) if s["outcome"] == "CONFIRMED"), None)
    diff = difference(summary.get("firstDifference"), scene)
    repro = {"includedSteps": None, "minimality": "NOT_VERIFIED", "automaticReplay": False}
    if ("repro.json" in summary.get("evidence", []) or "reproSha256" in summary
            or store.reproduction(task) is not None):
        repro["includedSteps"] = bridge.reproduction(task).metadata["includedSteps"]
    complete = tail[-1]["type"] == summary["state"]
    return {"diagnostic": "CONSISTENT" if complete else "UNVERIFIED",
            "taskId": task, "state": summary["state"], "verdict": summary["verdict"],
            "lastConfirmed": last, "pending": spans["pending"], "firstDifference": diff,
            "timeline": list(tail), "terminalEvent": complete, "reproduction": repro,
            "suggestion": CHECKS.get(diff["code"]) if diff else None}


def markdown(report):
    lines = ["# MTB 离线故障摘要", "", f"任务 `{report['taskId']}`，原判定 "
             f"`{report['state']} / {report['verdict']}`，归档核对 `{report['diagnostic']}`。", ""]
    for label, key in (("最后确认", "lastConfirmed"), ("未决操作", "pending"),
                       ("首个差异", "firstDifference"), ("复现边界", "reproduction")):
        lines.append(f"- {label}  `{json.dumps(report[key])}`")
    lines += ["", "## 末尾事件", "", "|序号|tick|事件|步骤|操作|", "|---|---|---|---|---|"]
    for e in report["timeline"]:
        lines.append(f"|{e['seq']}|{e['tick']}|{e['type']}|{e.get('step','')}|{e.get('op','')}|")
    if report["suggestion"]:
        lines += ["", "## 建议核查", "", report["suggestion"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        report = diagnose(args.folder)
    except (OSError, BridgeError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        print('{"diagnostic":"UNVERIFIED","reason":"INVALID_OR_INCOMPLETE_ARCHIVE"}')
        return 2
    if args.out:
        try:
            out = args.out.absolute()
            safe(out.parent)
            require(args.folder.absolute().parent.parent not in out.parents, "Inside exchange")
            out.mkdir(mode=0o700)
            for name, body in (("diagnosis.json", json.dumps(report, ensure_ascii=False, indent=2)),
                               ("diagnosis.md", markdown(report))):
                with (out / name).open("x", encoding="utf-8") as stream:
                    stream.write(body)
        except (OSError, ValueError):
            print("无法新建独立的输出目录", file=sys.stderr)
            return 2
    print(json.dumps(report))
    return 0 if report["diagnostic"] == "CONSISTENT" else 2


if __name__ == "__main__":
    raise SystemExit(main())
