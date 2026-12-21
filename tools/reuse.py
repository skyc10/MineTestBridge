"""One bounded GTNH session. Fixed ABBA fixtures followed by a fresh-task handoff check."""
import argparse
import json
from pathlib import Path
import re
import time
import uuid

from instance import PIN, WORLD, instance, safe, settings
from timings import event_spans, number, read
from warm import ERRORS, VOLATILE, check_queue, fingerprint, reason, require
from mtb import Bridge, canonical, loads, scenario, validate


FORMAT = "mtb-gtnh-resident-reuse-v1"
CHUNK_MODE = "resident_no_ticket"
AT = (8, 160, 8)
ORIGIN = [n-1 for n in AT]
PLAN = {"1A": "minecraft:stone", "2B": "minecraft:glass", "3B": "minecraft:glass",
        "4A": "minecraft:stone", "5check": None}
AIR = "minecraft:air"
ACTOR = "alice"
# UUID.nameUUIDFromBytes("MineTestBridge/server_actor/alice") in ActorOps.Member.
ACTOR_UUID = "247cc1c1-d4f8-3930-8728-62a2c650c306"


def request(session, run_id, key):
    """No user-provided coordinates, block, world, steps, operation or cleanup plan."""
    block = PLAN[key]
    steps = []

    def step(name, op, **args):
        steps.append(dict(id=name, op=op, **args))

    def expect(name, field, value):
        step(name, "assert.equal", field=field, expected=value)

    def state(name):
        step(name, "player.state")
        expect(name+"Declared", name+".lifecycle", "declared")
        expect(name+"NoTeam", name+".scoreboard.teamed", False)
        expect(name+"NoBag", name+".inventoryAvailable", False)

    def clear(name):
        step(name, "world.clearance", at=ORIGIN, size=[3, 3, 3])
        expect(name+"Clear", name+".clear", True)
        step(name+"Cell", "world.get", at=list(AT))
        expect(name+"Air", name+"Cell.block", AIR)
        expect(name+"Zero", name+"Cell.meta", 0)

    state("enter")
    step("incoming", "world.chunk", at=list(AT))
    expect("resident", "incoming.loaded", True)
    clear("before")
    if block:
        step("place", "world.set", at=list(AT), block=block, meta=0)
        step("settle", "wait.ticks", ticks=5)
        step("proof", "world.get", at=list(AT))
        expect("visible", "proof.block", block)
        expect("metadata", "proof.meta", 0)
        step("remove", "world.break", at=list(AT), block=block, meta=0)
        step("drain", "wait.ticks", ticks=5)
        clear("after")
    step("outgoing", "world.chunk", at=list(AT))
    expect("stillResident", "outgoing.loaded", True)
    state("exit")
    return scenario(session, run_id, key, steps, actor_id=ACTOR,
                    requires=sorted({s["op"] for s in steps}),
                    limits=dict(ticks=300, seconds=20, maxBlocks=64, maxChunks=1))


def check_environment(env):
    require(env["side"] == "dedicated_server" and env["serverOnly"] is True and env["world"] == WORLD
            and env["dimension"] == 0 and env["profile"] == "gtnh" and env["packSha256"] == PIN
            and env["mods"]["gregtech"] == "5.09.54.279" and env["minecraft"] == "1.7.10"
            and env["forge"] == "10.13.4.1614" and env["mode"] == "real_ticks"
            and env["writes"] is True and "time.window" not in env["capabilities"]
            and re.fullmatch("[0-9a-f]{64}", env["jarSha256"])
            and {"minecraft:stone", "minecraft:glass"} <= set(env["writable"]), "UNSAFE_ENVIRONMENT")
    roles = [a for a in env["actors"] if a["id"] == ACTOR]
    require(len(roles) == 1 and roles[0]["write"] is True and "server_actor" in roles[0]["kinds"],
            "ROLE_MISMATCH")


def ready(bridge, root, run_id, prior=None, task=None, ended=0):
    deadline = time.monotonic() + 4
    while True:
        status = bridge.status()
        require(status["ready"] and -1000 <= status["heartbeatAgeMs"] <= 3000, "STALE_SERVER")
        if status["state"] == "READY" and status.get("currentTask") is None and number(status["tick"]) >= ended:
            break
        require(task and status.get("currentTask") in (None, task) and time.monotonic() < deadline, "BUSY")
        time.sleep(.05)
    env = {k: v for k, v in status.items() if k not in VOLATILE}
    check_environment(env)
    _, policy = instance(root)
    props = settings(root, policy)
    require(props.get("online-mode") == "true" and all(
        loads(safe(root / name).read_bytes()) == [] for name in ("whitelist.json", "ops.json")),
        "EXCLUSIVE_SERVER_REQUIRED")
    require("snapshot" not in policy and "coldSeal" not in policy
            and sorted(policy["writable"]) == env["writable"]
            and all(canonical(policy[k]) == canonical(env[k]) for k in
                    ("instance", "profile", "port", "actors", "limits", "bounds", "packSha256", "writes")),
            "POLICY_CHANGED")
    control = safe(root / "supervisor")
    process = read(control / "process.json")
    require(process["instance"] == env["instance"] and process["startMs"] <= status["heartbeatMs"]
            and process["timeControl"] is False and process["blueprintThroughput"] is False
            and safe(control / "owner.lock").read_text("ascii") == str(process["supervisorPid"])
            and safe(control / "reuse.claim").read_text("ascii") == run_id
            and not (control / "stop").exists(), "WRONG_SUPERVISOR")
    current = (env, process)
    require(prior is None or all(canonical(a) == canonical(b) for a, b in zip(prior, current)),
            "ENVIRONMENT_CHANGED")
    return current


def verify_results(results, block, start, end):
    actor = results["enter"]
    require(canonical(actor) == canonical(results["exit"]) and actor["actor"] == ACTOR
            and actor["kind"] == "server_actor" and actor["lifecycle"] == "declared"
            and actor["connected"] is actor["networked"] is actor["inventoryAvailable"] is False
            and actor["allowed"] is True and actor["scoreboard"]["source"] == "vanilla_scoreboard"
            and actor["scoreboard"]["teamed"] is actor["scoreboard"]["owned"] is False
            and actor["uuid"] == ACTOR_UUID and actor["profile"] == "MTB_" + uuid.UUID(ACTOR_UUID).hex[:12],
            "ACTOR_CHANGED")
    for key in ("incoming", "outgoing"):
        row = results[key]
        require(row["loaded"] is True and row["xyz"] == list(AT)
                and start <= number(row["tick"]) <= end, "CHUNK_HANDOFF_FAILED")
    require(results["incoming"]["tick"] < results["outgoing"]["tick"], "BAD_CHUNK_ORDER")

    def cell(data, expected):
        require(data["xyz"] == list(AT) and data["block"] == expected and number(data["meta"]) == 0
                and data["loaded"] is True and data["tile"] is False
                and results["incoming"]["tick"] <= number(data["tick"]) < results["outgoing"]["tick"],
                "CELL_CHANGED")

    for name in (("before", "after") if block else ("before",)):
        scan = results[name]
        require(scan["origin"] == ORIGIN and scan["size"] == [3, 3, 3] and scan["volume"] == 27
                and scan["source"] == "server_world" and scan["complete"] is scan["clear"] is True
                and scan["unloaded"] == scan["total"] == scan["obstacles"] == 0 and scan["cells"] == []
                and scan.get("firstDifference") is None
                and results["incoming"]["tick"] <= scan["firstTick"] <= scan["lastTick"]
                <= results[name+"Cell"]["tick"], "DIRTY_VOLUME")
        cell(results[name+"Cell"], AIR)
    if block:
        placed, removed = results["place"], results["remove"]
        require(placed["method"] == removed["method"] == "native_fixture", "UNEXPECTED_MUTATION")
        cell(placed["before"], AIR)
        cell(placed, block)
        cell(results["proof"], block)
        cell(removed["before"], block)
        cell(removed, AIR)
        require(results["beforeCell"]["tick"] <= placed["before"]["tick"] == placed["tick"]
                and placed["tick"] + 5 <= results["proof"]["tick"] <= removed["before"]["tick"]
                == removed["tick"] and removed["tick"] + 5 <= results["after"]["firstTick"],
                "BAD_FIXTURE_ORDER")
    return fingerprint(actor)


def verify(bridge, env, scene):
    expected = validate(scene, env, strict_capabilities=True)
    task = expected["taskId"]
    summary = bridge.report(task)
    require(summary["state"] == "FINISHED" and summary["verdict"] == "PASS"
            and summary["mode"] == "real_ticks" and summary["actor"] == ACTOR
            and summary["actorKind"] == "server_actor" and summary["sha256"] == expected["sha256"]
            and canonical(bridge.export(task)) == canonical(scene)
            and canonical(bridge.report(task, "environment.json")) == canonical(env), "UNSETTLED_OR_MIXED_TASK")
    steps = {step["id"]: step for step in scene["steps"]}
    block = PLAN[scene["requestId"]]
    require(canonical(summary["usage"]) == canonical(dict(chunks=1, blocks=59 if block else 28)),
            "UNEXPECTED_USAGE")
    start, end = number(summary["startedTick"]), number(summary["endedTick"])

    def events():
        for row in bridge.events(task):
            require(start <= number(row["tick"]) <= end and (row["type"] == "RECEIVED" or
                    (row["actor"], row["actorKind"]) == (ACTOR, "server_actor")), "WRONG_EVENT")
            if row["type"] == "INTENT":
                step = steps[row["step"]]
                mode = "fixture" if step["id"] in ("place", "remove") else (
                    "control" if step["op"] in ("assert.equal", "wait.ticks") else "observe")
                require(row["data"]["mode"] == mode and row["data"].get("at") == step.get("at"),
                        "WRONG_INTENT")
            yield row

    event_spans(task, summary, scene, events())
    results = summary["results"]
    actor_hash = verify_results(results, block, start, end)
    assertions = [s for s in steps.values() if s["op"] == "assert.equal"]
    require(number(summary["assertions"]) == len(assertions), "MISSING_ASSERTIONS")
    for step in assertions:
        value = results
        for key in step["field"].split("."):
            value = value[key]
        proof = results[step["id"]]
        require(proof["passed"] is True and proof["field"] == step["field"]
                and canonical(step["expected"]) == canonical(proof["expected"]) ==
                canonical(proof["actual"]) == canonical(value), "ASSERTION_CONFLICT")
    return dict(taskId=task, state="FINISHED", verdict="PASS", sha256=expected["sha256"],
                assertions=len(assertions), actorHash=actor_hash, block=block, startedTick=start,
                endedTick=end, elapsedMs=summary["elapsedMs"])


def audit(path, report):
    """Reconstruct the five tasks independently of READY and later jobs. Never submit."""
    bridge = Bridge(Path(path) / "mtb")
    run_id = report["runId"]
    require(report["format"] == FORMAT and report["status"] == "MATCH"
            and not {"failure", "reason", "unresolved"}.intersection(report)
            and re.fullmatch(r"reuse-[a-f0-9]{32}", run_id) and len(report["tasks"]) == len(PLAN)
            and report["chunkMode"] == CHUNK_MODE and report["at"] == list(AT), "INVALID_RECEIPT")
    env = bridge.report(run_id+".1A", "environment.json")
    check_environment(env)
    require(report["environmentHash"] == fingerprint(env), "ENVIRONMENT_CHANGED")
    previous = 0
    for key, row in zip(PLAN, report["tasks"]):
        scene = request(env["worldSession"], run_id, key)
        actual = verify(bridge, env, scene)
        require(canonical(row) == canonical(actual) and row["startedTick"] >= previous
                and row["actorHash"] == report["tasks"][0]["actorHash"], "HANDOFF_CHANGED")
        previous = row["endedTick"]
    return True


def handoff_queue(exchange, tasks):
    check_queue(exchange, [row["taskId"] for row in tasks])
    for row in tasks:
        original = read(exchange / "requests" / (row["taskId"] + ".json"))
        require(fingerprint(original) == row["sha256"], "REQUEST_CHANGED")


def run(path):
    run_id = "reuse-" + uuid.uuid4().hex
    report = dict(format=FORMAT, runId=run_id, status="QUARANTINE", chunkMode=CHUNK_MODE, at=list(AT), tasks=[])
    try:
        root, _ = instance(path)
        exchange = root / "mtb"
        bridge = Bridge(exchange)
        with (safe(root / "supervisor") / "reuse.claim").open("x", encoding="ascii") as marker:
            marker.write(run_id)
        prior = ready(bridge, root, run_id)
        env = prior[0]
        report["environmentHash"] = fingerprint(env)
        jobs = [request(env["worldSession"], run_id, key) for key in PLAN]
        for scene in jobs:
            validate(scene, env, strict_capabilities=True)
        deadline = time.monotonic() + 75
        for key, scene in zip(PLAN, jobs):
            require(time.monotonic() < deadline - 25, "LEASE_ENDING")
            ready(bridge, root, run_id, prior)
            handoff_queue(exchange, report["tasks"])
            require(canonical(scene) == canonical(request(env["worldSession"], run_id, key)), "UNSAFE_SCENARIO")
            expected = validate(scene, env, strict_capabilities=True)
            task = report["unresolved"] = expected["taskId"]
            receipt = bridge.run(scene, strict_capabilities=True)
            require(receipt["duplicate"] is False and receipt["taskId"] == task
                    and receipt["sha256"] == expected["sha256"], "DUPLICATE_OR_MIXED_TASK")
            summary = bridge.wait(task, timeout=25)
            if summary["verdict"] != "PASS":
                diff = summary.get("firstDifference") or {}
                failure = report["failure"] = dict(taskId=task, state=summary["state"], verdict=summary["verdict"])
                if diff.get("step") in {s["id"] for s in scene["steps"]}:
                    failure["step"] = diff["step"]
                if isinstance(diff.get("code"), str) and re.fullmatch("[A-Z0-9_]{1,64}", diff["code"]):
                    failure["code"] = diff["code"]
                xyz = diff.get("xyz")
                if isinstance(xyz, list) and len(xyz) == 3 and all(type(x) is int for x in xyz):
                    failure["xyz"] = xyz
                require(False, "TASK_NOT_PASS")
            row = verify(bridge, env, scene)
            require(not report["tasks"] or (row["startedTick"] >= report["tasks"][-1]["endedTick"]
                                 and row["actorHash"] == report["tasks"][0]["actorHash"]), "HANDOFF_CHANGED")
            report["tasks"].append(row)
            ready(bridge, root, run_id, prior, task, row["endedTick"])
            handoff_queue(exchange, report["tasks"])
            del report["unresolved"]
        audit(root, dict(report, status="MATCH"))
        report["status"] = "MATCH"
    except ERRORS as error:
        report["reason"] = "ALREADY_CLAIMED" if isinstance(error, FileExistsError) else reason(error)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("instance", type=Path)
    parser.add_argument("--audit", type=Path, help="Recheck a saved receipt offline instead of submitting")
    args = parser.parse_args()
    if args.audit:
        try:
            audit(args.instance, read(args.audit.absolute()))
            report = {"status": "MATCH", "scope": FORMAT}
        except ERRORS as error:
            report = {"status": "REVIEW", "reason": reason(error)}
    else:
        report = run(args.instance)
    print(json.dumps(report))
    return 0 if report["status"] == "MATCH" else 2


if __name__ == "__main__":
    raise SystemExit(main())
