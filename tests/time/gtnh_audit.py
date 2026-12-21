"""Audit one closed GTNH clock experiment. Never connects, submits or controls a process."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/gt"))
import power_audit
from power_audit import require
from mtb import Bridge, BridgeError, canonical, loads


def controlled(bridge, run, name, environment):
    task = run + "." + name
    report = bridge.report(task)
    require(report["state"] == "FINISHED" and report["verdict"] == "PASS"
            and report["mode"] == "controlled_ticks" and report["firstDifference"] is None,
            "FAILED_CONTROL")
    env = bridge.report(task, "environment.json")
    scene = loads((ROOT / "scenarios/time" / (name + ".json")).read_bytes())
    scene.update(runId=run, worldSession=environment["worldSession"])
    require(canonical(env) == canonical(environment) and canonical(bridge.export(task)) == canonical(scene),
            "MIXED_SESSION_OR_RECORDING")
    steps, results = scene["steps"], report["results"]
    checks = [s for s in steps if s["op"].startswith("assert.")]
    require(len(checks) == report["assertions"] and all(results[s["id"]]["passed"] is True for s in checks)
            and set(results) == {s["id"] for s in steps}, "INCOMPLETE_CONTROL")
    events = list(bridge.events(task))
    require(all(e["runId"] == run and e["requestId"] == name for e in events)
            and events[0]["data"]["sha256"] == report["sha256"]
            and events[-1]["type"] == "FINISHED" and events[-1]["data"]["verdict"] == "PASS",
            "UNBOUND_EVENTS")
    confirmed = [e for e in events if e["type"] == "CONFIRMED"]
    require(len(confirmed) == len(steps), "MISSING_CONFIRMATIONS")
    for step, event in zip(steps, confirmed):
        require((step["op"], step["id"]) == (event["op"], event["step"])
                and canonical(results[step["id"]]) == canonical(event["data"]), "EVENT_CONFLICT")
    return results, events


def progress(events, step, window, count, rate):
    """The game thread emits immutable progress snapshots. The local IO worker journals a subset."""
    require(window["scheduler"] == "gtnh-2.9.3-experimental" and window["requestedRate"] == rate
            and window["stopReason"] == "LIMIT" and window["resumed"] is True
            and window["resumeTick"] == window["endTick"] + 1 and window["mode"] == "controlled_ticks"
            and window["ticks"] == window["grants"] == window["worldDelta"] == count
            and window["endTick"] - window["startTick"] == count
            and window["elapsedNs"] >= window["firstIntervalNs"] > 0, "WINDOW_MISMATCH")
    rows = [e for e in events if e["type"] == "PROGRESS" and e.get("step") == step]
    previous = -1
    times = []
    for row in rows:
        n = row["data"]["completed"]
        require(type(n) is int and row["op"] == "time.window" and row["data"]["ticks"] == count
                and 0 <= n < count and previous <= n and window["startTick"] + n <= row["tick"]
                and row["tick"] <= window["resumeTick"], "BAD_PROGRESS")
        previous = n
        times.append(row["timeMs"])
    require(len(rows) >= 2 and rows[0]["data"]["completed"] < previous
            and all(b >= a for a, b in zip(times, times[1:])), "NO_ASYNC_PROGRESS_WITNESS")
    return {"count": len(rows), "firstCompleted": rows[0]["data"]["completed"], "lastCompleted": previous,
            "maxJournalGapMs": max(b-a for a, b in zip(times, times[1:]))}


def compare_power(reference, trial):
    # Compare independently prepared lines. Tick IDs, coordinates and scheduling differ.
    for key in ("start", "end"):
        a, b = reference[key], trial[key]
        require(b["xyz"] == b["machine"]["xyz"] == [104, 116, 104]
                and b["source"]["xyz"] == [105, 116, 104]
                and b["tick"] == b["machine"]["tick"] == b["source"]["tick"], "LINE_POSITION")
        for device, fields in (("source", ("totalEU", "emitsWest", "outputVoltage", "occupiedSlots")),
                               ("machine", ("input", "output", "rawEU", "inputVoltage", "acceptsEast",
                                            "active", "progress", "duration", "stuttering"))):
            require(all(canonical(a[device][field]) == canonical(b[device][field])
                        for field in ("metaTileId", "block", "facing", *fields)), "ENDPOINT_MISMATCH")
        require(a["totalEU"] == b["totalEU"] == b["source"]["totalEU"] + b["machine"]["rawEU"],
                "ENERGY_MISMATCH")
    require(trial["start"]["tick"] < trial["sample"]["startTick"]
            < trial["sample"]["resumeTick"] < trial["end"]["tick"], "ORDER_MISMATCH")
    return trial["start"]["totalEU"] - trial["end"]["totalEU"]


def audit(root, run):
    raw, env = power_audit.archive(root, run + ".power", "power")
    require(env["adapters"] == {"gt": env["build"]["version"], "time": env["build"]["version"]}
            and env["java"].split(".")[0] == "21", "WRONG_PROFILE")
    cycle = power_audit.check_cycle(raw)
    bridge = Bridge(root)
    clock, log = controlled(bridge, run, "gtnh", env)
    trial, trace = controlled(bridge, run, "gtnh-power", env)
    normal, after = clock["normal"], clock["after"]
    require(normal["count"] == 101 and after["count"] == 41 and normal["elapsedNs"] > 0
            and normal["discontinuities"] == after["discontinuities"] == 0
            and after["elapsedNs"] >= 1500000000, "NO_REFERENCE_OR_RECOVERY")
    witness = {key: progress(log, key, clock[key], 100, rate) for key, rate in (("paced", 1), ("fast", 3))}
    witness["production"] = progress(trace, "sample", trial["sample"], 200, 3)
    return dict(status="CONSISTENT", natural100Ns=normal["elapsedNs"], paced100Ns=clock["paced"]["elapsedNs"],
                fast100Ns=clock["fast"]["elapsedNs"], resume40Ns=after["elapsedNs"],
                measuredRatio=round(normal["elapsedNs"] / clock["fast"]["elapsedNs"], 3),
                asyncScope="mtb_local_queue", progress=witness, referenceDebitEU=cycle["netDebitEU"],
                controlledDebitEU=compare_power(raw, trial), powerScope="endpoints_only")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Closed server mtb directory")
    parser.add_argument("--run-id", required=True, help="Common run ID for power, gtnh and gtnh-power")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.root, args.run_id)))
        return 0
    except (OSError, BridgeError, ValueError, TypeError, IndexError, KeyError) as error:
        print(json.dumps(dict(status="REVIEW", reason=str(error) if type(error) is ValueError
                              else "INCOMPLETE_ARCHIVE")))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
