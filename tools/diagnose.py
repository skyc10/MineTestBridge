"""Summarize one archived MTB task without submitting, replaying or editing it."""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

from instance import BASE, require, safe
from timings import event_spans, number
from mtb import Bridge, BridgeError
from mtb.protocol import check_task_id
from mtb.store import Store

sys.path.insert(0, str(BASE / "tests/client"))
import evidence
import frame_sync
import chest_timeline

USERS = ("viewer", "viewer2")

CHECKS = {
    "CONDITION_TIMEOUT": "核对条件、连续命中要求和漏采 tick。超时本身无法证明机器故障。",
    "SERVER_STOP": "先核对停服前的持久化状态和未决动作的副作用。禁止盲目重发。",
    "CLIENT_DESYNC": "对照服务端库存和各客户端同一槽位的读数。差异无法单独证明网络故障。",
    "NO_FRAME_OVERLAP": "检查两个客户端的采样窗口和就绪时间。本轮无法证明两端渲染采样有重叠。",
    "CLIENT_TIMEOUT": "核对最后完成的阶段与两端窗口或位置回执。缺少回执时无法判定是哪一端滞后。",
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


def frame_facts(step, record, failed):
    if failed:
        if record["code"] != "NO_FRAME_OVERLAP" or "frameSync" not in record:
            return {"coverage": "NO_PAIRED_RECEIPTS"}
        sample = frame_sync.verify(step, record["frameSync"])["frames"]
        rows = [sample[user] for user in USERS]
        replies = [c["replyTick"] for c in rows]
    else:
        evidence.verify_dual(step, record)
        sample = record["stages"]["frames"]
        rows = [sample[user]["client"] for user in USERS]
        replies = [sample[user]["server"]["tick"] for user in USERS]
    start = min(number(c["startedMs"]) for c in rows)
    overlap = min(number(c["endedMs"]) for c in rows) - max(c["startedMs"] for c in rows)
    actors = {}
    for user, c, reply in zip(USERS, rows, replies):
        require(c["startedMs"] <= c["endedMs"], "Reversed frame window")
        actors[user] = {"startOffsetMs": c["startedMs"] - start, "endOffsetMs": c["endedMs"] - start,
                        "frames": number(c["frames"]), "clientTick": number(c["clientTick"]),
                        "serverReplyTick": number(reply)}
        if "frameSync" in record:
            actors[user]["startLagMs"] = record["frameSync"]["frames"][user]["startLagMs"]
    return {"coverage": "FRAME_BARRIER" if "frameSync" in record else "LEGACY_FRAMES",
            "signedOverlapMs": overlap, "actors": actors}


def chest_facts(step, record, failed):
    race = step.get("race", False)
    if failed:
        if record["code"] == "STACK_MISMATCH" and "timeline" in record:
            require(record["phase"] == "inspect" and record["xyz"] == step["at"]
                    and not {"inspect", "click", "sync", "close"}.intersection(record), "Unexpected click")
            trace = chest_timeline.verify(step, record, failure="STACK_MISMATCH")
            return {"coverage": "EMPTY_BEFORE_CLICK", "xyz": step["at"], "actual": vector(record["actual"], 3),
                    "serverEndTick": trace["lastServerTick"]}
        if record["code"] != "CLIENT_DESYNC" or not {"inspect", "click", "sync"}.intersection(record):
            return {"coverage": "NO_PAIRED_RECEIPTS"}
        require(race and record["phase"] == "sync" and record["xyz"] == step["at"], "Unrelated race")
        stages, server = record, record
        trace = chest_timeline.verify(step, record, failure="CLIENT_DESYNC")
    else:
        trace = evidence.verify_dual(step, record).get("timeline")
        stages, server = record["stages"], record["server"]
    before = vector(server["before"], 3)
    after = vector(server["serverCounts" if failed else "after"], 3)
    delta = [a - b for a, b in zip(after, before)]
    require(before[2] == 1 and (delta in ([1, 0, -1], [0, 1, -1]) if race else not any(delta)),
            "Unexpected authoritative inventory change")
    facts = {"coverage": "TICK_TRACE" if trace else "STAGES", "xyz": step["at"], "race": race,
             "before": before, "after": after, "delta": delta, "recipient": USERS[delta.index(1)] if race else None,
             "phases": [], "mismatches": []}
    previous, windows, diagnostics = -1, {}, []
    for phase in ("inspect", "click", "sync") if race else ("inspect",):
        stage = stages[phase]
        sent, end = number(stage["dispatchedTick"]), number(stage["completedTick"])
        require(previous < sent < end, "Invalid phase order")
        previous = end
        actors = {}
        for i, user in enumerate(USERS):
            row = stage[user]
            client = row["client"]
            reply = number(row["server"]["tick"])
            window = number(client["windowId"])
            require(row["source"] == "network_client" and sent < reply <= end and number(client["slot"]) == 0
                    and 0 < window == number(row["server"]["windowId"]) == windows.setdefault(user, window),
                    "Unrelated client receipt")
            elapsed = number(client["elapsedClientTicks"]) if "elapsedClientTicks" in client else None
            require(elapsed is None or 1 <= elapsed <= 200, "Invalid wait")
            item = actors[user] = {"serverReplyTick": reply, "clientTick": number(client["clientTick"]),
                                   "elapsedClientTicks": elapsed, "windowId": window}
            if phase == "click":
                present = evidence.verify_click(client, shared=True, strict=bool(trace))
                diagnostics.append(present)
                for key in ("before", "sourceAlreadyEmpty", "predictedCounts", "slotCanTake",
                            "clickReturnedStack", "immediateCounts"):
                    item[key] = client.get(key)
                if trace:
                    item["clickTick"] = number(trace["actors"][user]["exchanges"]["click"]["client"]["clickTick"])
                continue
            counts = before if phase == "inspect" else after
            item["actual"] = vector(client["counts"], 2)
            item["expected"] = [counts[i], counts[2]]
            if item["actual"] != item["expected"]:
                require(failed and phase == "sync" and item["elapsedClientTicks"] == 200, "Bad disagreement")
                facts["mismatches"].append(user)
            elif phase == "inspect":
                require(client["item"] == "minecraft:stone", "Wrong stack")
        require(max(a["serverReplyTick"] for a in actors.values()) == end, "Unconfirmed phase")
        facts["phases"].append({"phase": phase, "serverSentTick": sent, "serverEndTick": end, "actors": actors})
    if race:
        require(diagnostics[0] == diagnostics[1], "Different click schemas")
        facts["clickDiagnostics"] = diagnostics[0]
    if failed:
        user = record["participant"]
        require(facts["mismatches"] and user == facts["mismatches"][0]
                and all(vector(record[k], 2) == actors[user][k] for k in ("actual", "expected")),
                "Unconfirmed first difference")
    if trace:
        facts["lastAgreement"] = trace["lastAgreement"]
        facts["serverTrace"] = {u: {k: number(trace["actors"][u]["server"][k])
                                    for k in ("samples", "omittedTicks", "unavailableTicks")} for u in USERS}
    return facts


def paired_reports(scene, summary):
    rows = []
    failure = summary.get("firstDifference") or {}
    for step in scene["steps"]:
        op = step["op"]
        if op not in ("client.parallel", "client.parallelChest"):
            continue
        failed = step["id"] == failure.get("step")
        if not failed and step["id"] not in summary["results"]:
            continue
        record = failure if failed else summary["results"][step["id"]]
        facts = frame_facts if op == "client.parallel" else chest_facts
        rows.append({"step": step["id"], "op": op, "confirmed": not failed, **facts(step, record, failed)})
    return rows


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
            "paired": paired_reports(scene, summary),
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
    for pair in report["paired"]:
        lines += ["", f"## 双端证据 `{pair['step']}` · {pair['coverage']}", ""]
        if "signedOverlapMs" in pair:
            lines += [f"采样窗口有符号重叠 {pair['signedOverlapMs']} ms。起止时间相对最早开始采样的一端。", "",
                      "|端|开始 ms|结束 ms|帧数|本地 tick|服务端收到 tick|", "|---|---|---|---|---|---|"]
            for user, a in pair["actors"].items():
                lines.append(f"|{user}|{a['startOffsetMs']}|{a['endOffsetMs']}|{a['frames']}|"
                             f"{a['clientTick']}|{a['serverReplyTick']}|")
        elif "phases" in pair:
            lines += [f"服务端库存（viewer、viewer2、箱子） {pair['before']} → {pair['after']}。"
                      f"同步差异端 {'、'.join(pair['mismatches']) or '无'}。", "",
                      "|阶段|端|服务端发出 → 收到|本地 tick|等待 tick|预期 → 实测（玩家、箱子）或点击证据|",
                      "|---|---|---|---|---|---|"]
            for stage in pair["phases"]:
                for user, a in stage["actors"].items():
                    detail = (f"{a['expected']} → {a['actual']}" if "actual" in a else
                              json.dumps({k: a[k] for k in ("before", "slotCanTake", "clickReturnedStack",
                                                            "immediateCounts", "predictedCounts")}))
                    lines.append(f"|{stage['phase']}|{user}|{stage['serverSentTick']} → {a['serverReplyTick']}|"
                                 f"{a['clientTick']}|{a['elapsedClientTicks']}|`{detail}`|")
        elif pair["coverage"] == "EMPTY_BEFORE_CLICK":
            lines.append(f"检查阶段的服务端库存 {pair['actual']}。箱子为空，未进入点击阶段。")
        else:
            lines.append("缺少可核对的双端阶段回执，无法确定分歧发生在哪一端。")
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
    except (OSError, BridgeError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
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
