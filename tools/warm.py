"""Run fixed registry queries on a dedicated read-only instance, or compare offline receipts."""
import argparse
import json
from pathlib import Path
import re
import time
import uuid

from instance import WORLD, instance, safe, settings
from timings import event_spans, number, read
from mtb import Bridge, BridgeError, canonical, scenario, validate
from mtb.protocol import digest


PLANS = {"warm": "ABBAAB", "cold-A": "A", "cold-B": "B"}
QUERIES = {"A": ("mods", ""), "B": ("fields", "world")}
ACTOR = {"id": "observer", "kind": "server_actor"}
VOLATILE = {"tick", "heartbeatMs", "lastTickMs", "state", "currentTask", "ready", "heartbeatAgeMs"}
FORMAT = "mtb-registry-order-v1"


class Guard(ValueError):
    """Only locally defined reason codes may leave the instance."""


def require(condition, code):
    if not condition:
        raise Guard(code)


def fingerprint(value):
    return digest(canonical(value))


def query(session, run, index, key):
    kind, namespace = QUERIES[key]
    step = dict(id="page", op="discover", kind=kind, offset=0, limit=8)
    if namespace:
        step["namespace"] = namespace
    return scenario(session, run, f"{index}{key}", [step], actor_id=ACTOR["id"], requires=["discover"],
                    limits=dict(ticks=200, seconds=15, maxBlocks=1, maxChunks=1))


def check_queue(root, done):
    expected = {"requests": {task + ".json" for task in done}, "runs": set(done), "cancel": set(), "inbox": set()}
    for folder, names in expected.items():
        require({p.name for p in safe(root / folder).iterdir()} == names, "QUEUE_NOT_EXCLUSIVE")


def ready(bridge, root, previous=None, task=None, end_tick=0):
    deadline = time.monotonic() + 4
    while True:
        status = bridge.status()
        require(status["ready"] and -1000 <= status["heartbeatAgeMs"] <= 3000, "STALE_SERVER")
        env = {k: v for k, v in status.items() if k not in VOLATILE}
        require(previous is None or canonical(env) == canonical(previous), "ENVIRONMENT_CHANGED")
        if status["state"] == "READY" and status.get("currentTask") is None and number(status["tick"]) >= end_tick:
            break
        require(task and status.get("currentTask") in (None, task) and time.monotonic() < deadline, "BUSY")
        time.sleep(.05)
    _, policy = instance(root)
    settings(root, policy)
    control = safe(root / "supervisor")
    meta = read(control / "process.json")
    require(safe(control / "owner.lock").is_file() and not (control / "stop").exists()
            and meta["instance"] == policy["instance"] and meta["startMs"] <= status["heartbeatMs"],
            "WRONG_SUPERVISOR")
    require(env["side"] == "dedicated_server" and env["serverOnly"] is True and env["world"] == WORLD
            and env["mode"] == "real_ticks" and env["writes"] is policy["writes"] is False
            and all(canonical(env[k]) == canonical(policy[k]) for k in
                    ("instance", "profile", "port", "actors", "limits", "bounds", "packSha256"))
            and env.get("coldSeal") == policy.get("coldSeal")
            and sorted(policy["writable"]) == env["writable"] and "discover" in env["capabilities"]
            and re.fullmatch("[0-9a-f]{64}", env["jarSha256"]), "UNSAFE_ENVIRONMENT")
    roles = [a for a in env["actors"] if a["id"] == ACTOR["id"]]
    require(len(roles) == 1 and roles[0]["write"] is False and ACTOR["kind"] in roles[0]["kinds"],
            "OBSERVER_REQUIRED")
    return env


def result_hash(key, page):
    kind, namespace = QUERIES[key]
    rows = page["items"]
    total = number(page["total"])
    require(page["source"] == "server_registry" and (page["kind"], page["namespace"]) == (kind, namespace)
            and number(page["offset"]) == 0 and number(page["limit"]) == 8 and number(page["unavailable"]) == 0
            and number(page["inspected"]) >= total > 0 and isinstance(rows, list) and len(rows) == min(total, 8)
            and page.get("nextOffset") == (8 if total > 8 else None), "INVALID_PAGE")
    require(len({row["key"] for row in rows}) == len(rows) and all(
        isinstance(row["key"], str) and (row["key"].startswith("world.") if key == "B"
                                        else isinstance(row["version"], str)) for row in rows), "WRONG_PAGE")
    return fingerprint({k: v for k, v in page.items() if k != "tick"})


def submit(bridge, env, run, index, key, scene):
    # Check the whole request again at the boundary, including every optional field.
    require(canonical(scene) == canonical(query(env["worldSession"], run, index, key)), "UNSAFE_SCENARIO")
    expected = validate(scene, env, strict_capabilities=True)
    task = expected["taskId"]
    receipt = bridge.run(scene, strict_capabilities=True)
    require(receipt["duplicate"] is False and receipt["taskId"] == task and receipt["sha256"] == expected["sha256"],
            "DUPLICATE_OR_MIXED_TASK")
    summary = bridge.wait(task, timeout=25)
    require(summary["state"] == "FINISHED" and summary["verdict"] == "OBSERVED"
            and summary["mode"] == "real_ticks" and summary["taskId"] == task
            and summary["actor"] == ACTOR["id"] and summary["actorKind"] == ACTOR["kind"]
            and summary["sha256"] == expected["sha256"] and number(summary["assertions"]) == 0
            and number(summary["completed"]) == 1 and canonical(summary["usage"]) == canonical(dict(blocks=0, chunks=0))
            and canonical(bridge.export(task)) == canonical(scene)
            and canonical(bridge.report(task, "environment.json")) == canonical(env), "UNSETTLED_OR_MIXED_TASK")
    start, end = number(summary["startedTick"]), number(summary["endedTick"])
    page = summary["results"]["page"]
    require(start <= number(page["tick"]) <= end, "WRONG_SAMPLE_TICK")

    def events():
        for row in bridge.events(task):
            require(start <= number(row["tick"]) <= end and (row["type"] == "RECEIVED" or
                    (row["actor"], row["actorKind"]) == (ACTOR["id"], ACTOR["kind"])), "WRONG_EVENT")
            if row["type"] == "INTENT":
                require(row["data"]["mode"] == "observe", "WRONG_INTENT")
            if row["type"] == "CONFIRMED":
                require(row["tick"] == page["tick"], "WRONG_SAMPLE_TICK")
            yield row

    event_spans(task, summary, scene, events())
    return dict(taskId=task, query=key, verdict="OBSERVED", usage=summary["usage"], resultSha256=result_hash(key, page),
                requestSha256=expected["sha256"], startedTick=start, endedTick=end, elapsedMs=summary["elapsedMs"])


def run(path, plan):
    root, _ = instance(path)
    exchange = root / "mtb"
    bridge = Bridge(exchange)
    run_id = "warm-" + uuid.uuid4().hex
    report = dict(format=FORMAT, plan=plan, status="QUARANTINE", rows=[], runId=run_id, actor=ACTOR, writes=False)
    # A persistent single-use claim survives timeouts and interrupted operators.
    with (safe(root / "supervisor") / "warm.claim").open("x", encoding="ascii") as marker:
        marker.write(run_id)
    try:
        env = ready(bridge, root)
        report.update(instanceHash=fingerprint(env["instance"]), sessionHash=fingerprint(env["worldSession"]),
                      environmentHash=fingerprint({k: v for k, v in env.items()
                                                   if k not in ("port", "instance", "worldSession")}))
        done, seen = [], {}
        for index, key in enumerate(PLANS[plan], 1):
            scene = query(env["worldSession"], run_id, index, key)
            task = run_id + "." + scene["requestId"]
            check_queue(exchange, done)
            report["unresolved"] = task
            row = submit(bridge, env, run_id, index, key, scene)
            require(not done or row["startedTick"] >= report["rows"][-1]["endedTick"], "BAD_ORDER")
            done.append(task)
            report["rows"].append(row)
            ready(bridge, root, env, task, row["endedTick"])
            check_queue(exchange, done)
            del report["unresolved"]
            require(seen.setdefault(key, row["resultSha256"]) == row["resultSha256"], "RESULT_CHANGED")
        report["status"] = "OBSERVED"
        report["seal"] = fingerprint(report)
    except ERRORS as error:
        report["reason"] = reason(error)
    return report


def compare(reports):
    require(len(reports) == 3, "MISSING_CONTROL")
    for name in ("instanceHash", "sessionHash", "runId"):
        require(len({r[name] for r in reports}) == 3, "REUSED_CONTROL")
    require(len({r["environmentHash"] for r in reports}) == 1, "ENVIRONMENT_CHANGED")
    values, requests = {}, set()
    for plan, report in zip(PLANS, reports):
        require(report["format"] == FORMAT and report["status"] == "OBSERVED" and report["plan"] == plan
                and report["actor"] == ACTOR and report["writes"] is False
                and all(re.fullmatch("[a-f0-9]{64}", report[k]) for k in ("instanceHash", "sessionHash", "environmentHash"))
                and "unresolved" not in report and len(report["rows"]) == len(PLANS[plan])
                and re.fullmatch("warm-[a-f0-9]{32}", report["runId"])
                and report["seal"] == fingerprint({k: v for k, v in report.items() if k != "seal"}), "BAD_RECEIPT")
        previous = 0
        for index, (key, row) in enumerate(zip(PLANS[plan], report["rows"]), 1):
            require(row["taskId"] == f"{report['runId']}.{index}{key}" and row["query"] == key
                    and row["verdict"] == "OBSERVED" and re.fullmatch("[a-f0-9]{64}", row["resultSha256"])
                    and canonical(row["usage"]) == canonical(dict(blocks=0, chunks=0))
                    and re.fullmatch("[a-f0-9]{64}", row["requestSha256"]) and row["requestSha256"] not in requests
                    and previous <= number(row["startedTick"]) <= number(row["endedTick"]), "BAD_ORDER")
            requests.add(row["requestSha256"])
            previous = row["endedTick"]
            values.setdefault(key, set()).add(row["resultSha256"])
    changed = [key for key, hashes in values.items() if len(hashes) != 1]
    return {"status": "DIFFERENT" if changed else "MATCH", "scope": FORMAT, "changedQueries": changed}


ERRORS = (OSError, BridgeError, ValueError, TypeError, KeyError, AttributeError, RecursionError)


def reason(error):
    if isinstance(error, BridgeError) and error.code in ("OFFLINE", "WAIT_TIMEOUT", "STALE_SESSION", "UNSUPPORTED"):
        return error.code
    return str(error) if isinstance(error, Guard) else "UNVERIFIED"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("run")
    live.add_argument("instance", type=Path)
    live.add_argument("--plan", choices=PLANS, default="warm")
    commands.add_parser("compare").add_argument("receipts", nargs=3, type=Path)
    args = parser.parse_args()
    try:
        report = (run(args.instance, args.plan) if args.command == "run"
                  else compare([read(p.absolute()) for p in args.receipts]))
    except ERRORS as error:
        report = {"status": "UNVERIFIED", "reason": reason(error)}
    print(json.dumps(report))
    return 0 if report["status"] in ("OBSERVED", "MATCH") else 2


if __name__ == "__main__":
    raise SystemExit(main())
