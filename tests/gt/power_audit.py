"""Verify an archived LV line cycle and optional restart. Never runs a game or submits a request."""
import argparse
import json
from pathlib import Path

from live import ROOT, gt_environment
from mtb import Bridge, BridgeError, canonical, loads
from mtb.protocol import digest, valid_id
from mtb.store import Store


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def archive(root, task, name):
    bridge = Bridge(root)
    report = bridge.report(task)
    env = bridge.report(task, "environment.json")
    scene = loads((ROOT / "scenarios/gt" / (name + ".json")).read_bytes())
    scene.update(runId=report["runId"], worldSession=report["worldSession"])
    require(gt_environment(env) and env["world"] == "MTB_Test" and env["profile"] == "gtnh"
            and valid_id(report["worldSession"]) and env["worldSession"] == report["worldSession"]
            and report["mode"] == "real_ticks", "WRONG_ENVIRONMENT")
    recorded = Store(root).recording(task)
    require(recorded == canonical(scene) and digest(recorded) == report["sha256"]
            and task == report["taskId"] == scene["runId"] + "." + name
            and report["requestId"] == name, "OTHER_SCENARIO")
    require(report["state"] == "FINISHED" and report["verdict"] == "PASS"
            and report["firstDifference"] is None, "ORIGINAL_RUN_DID_NOT_PASS")
    steps = scene["steps"]
    results = report["results"]
    assertions = [s["id"] for s in steps if s["op"].startswith("assert.")]
    require(len(assertions) == report["assertions"] and all(results[k]["passed"] is True for k in assertions)
            and {s["id"] for s in steps} == results.keys(), "INCOMPLETE_RESULTS")
    confirmed = [e for e in bridge.events(task) if e["type"] == "CONFIRMED"]
    require(len(confirmed) == len(steps), "MISSING_CONFIRMATIONS")
    for event, step in zip(confirmed, steps):
        require(event["step"] == step["id"] and event["op"] == step["op"]
                and event["runId"] == scene["runId"] and event["requestId"] == name
                and canonical(event["data"]) == canonical(results[step["id"]]), "EVENT_CONFLICT")
    return results, env


def check_cycle(results):
    start, end = results["start"], results["end"]
    for point in (start, end):
        m, s = point["machine"], point["source"]
        require(point["xyz"] == m["xyz"] == [104, 112, 104] and s["xyz"] == [105, 112, 104]
                and point["tick"] == m["tick"] == s["tick"], "LINE_POSITION")
        require(m["acceptsEast"] is True and s["emitsWest"] is True and s["occupiedSlots"] == 4
                and s["outputVoltage"] == m["inputVoltage"] == 32, "LV_CONNECTION")
        require(all(type(n) is int for n in (s["totalEU"], m["rawEU"], point["totalEU"]))
                and 0 <= m["rawEU"] <= 2080 and 0 <= s["totalEU"] <= 400000
                and point["totalEU"] == m["rawEU"] + s["totalEU"], "ENERGY_ACCOUNTING")
    require(start["totalEU"] == 400000 and start["machine"]["rawEU"] == 0
            and 390000 <= end["totalEU"] <= 399488 and end["machine"]["rawEU"] > 0, "NO_DEBIT")
    before, after = start["machine"], end["machine"]
    require(before["output"]["count"] == after["input"]["count"] == 0, "OCCUPIED")
    for stack, item in ((before["input"], "minecraft:cobblestone"), (after["output"], "minecraft:stone")):
        require(stack["item"] == item and stack["tagged"] is False and type(stack["count"]) is int
                and stack["count"] == 1 and stack["meta"] == 0, "WRONG_STACK")
    timeline = results["sample"]
    samples = timeline["samples"]
    require(timeline["xyz"] == before["xyz"] and timeline["missedTicks"] == 0
            and len(samples) == timeline["count"] == 200 and start["tick"] <= samples[0]["tick"]
            and samples[-1]["tick"] == timeline["tick"] <= end["tick"], "SERIES_BOUNDS")
    active = []
    for i, row in enumerate(samples):
        require(type(row["tick"]) is int and row["tick"] == samples[0]["tick"] + i, "SERIES_GAP")
        require(type(row["energy"]["stored"]) is int and 0 <= row["energy"]["stored"] <= 2048,
                "BAD_CACHE")
        progress = row["progress"]
        require(type(progress["active"]) is bool and type(progress["current"]) is int, "MISSING_PROGRESS")
        if progress["active"] and progress["current"] > 0:
            active.append((row["tick"], progress["current"], progress["max"]))
    require(len(active) >= 2 and any(b[0] == a[0] + 1 and b[1] == a[1] + 1
            and b[2] == a[2] >= b[1] for a, b in zip(active, active[1:])), "NO_PROGRESS_WITNESS")
    # GT5U 5.09.54.279 FurnaceBackend and the tier-1 electric furnace.
    # Require the *whole* 4 EU/t x 128 cycle, not a few increasing samples.
    first = active[0][0] - samples[0]["tick"]
    require(first > 0 and first + 128 < len(samples)
            and [(tick-active[0][0], n, duration) for tick,n,duration in active]
                == [(i-1,i,128) for i in range(1,128)], "INCOMPLETE_LV_CYCLE")
    for i, sample in enumerate(samples):
        progress = sample["progress"]
        paid = first <= i < first+128
        require(progress["active"] is paid and progress["current"] == (i-first+1 if paid and i<first+127 else 0),
                "UNEXPECTED_ACTIVITY")
        if i and paid:
            previous = samples[i-1]["energy"]["stored"]
            current = sample["energy"]["stored"]
            # Stored EU is capped at capacity. Derive packet counts only for uncapped observations.
            if max(previous,current) < 2048:
                require(current - previous + 4 in (0,32,64), "UNEXPLAINED_EU_DELTA")
    source_drop = start["source"]["totalEU"] - end["source"]["totalEU"]
    gain = after["rawEU"] - before["rawEU"]
    work = 128 * 4
    received = work + gain
    require(received % 32 == 0 and source_drop >= received, "LV_PACKET_BALANCE")
    return {"firstActiveProgressTick": active[0][0], "lastActiveProgressTick": active[-1][0],
            "paidTicks":128,"recipeEU":work,"inferredPackets":received//32,
            "inferredInputEU":received,"sourceOverheadEU":source_drop-received,
            "observedDurationTicks": sorted({r[2] for r in active}),
            "sourceDropEU": source_drop, "machineGainEU": gain,
            "netDebitEU": start["totalEU"] - end["totalEU"], "transmissionLoss": "NOT_ISOLATED"}


def check_faults(records, bulk):
    """Check a line that started without batteries, using only physical reads."""
    total = 64 if bulk else 1
    at = [104, 104 if bulk else 108, 104]
    for name in (["start","off","on","full","more","end"] if bulk else ["start","off","on","end"]):
        point = records[name]
        require(point["xyz"] == point["machine"]["xyz"] == at
                and point["source"]["xyz"] == [at[0]+1,*at[1:]]
                and point["machine"]["tick"] == point["tick"] == point["source"]["tick"]
                and point["totalEU"] == point["machine"]["rawEU"] + point["source"]["totalEU"], "LINE_POSITION")
    start, off, on, end = [records[k] for k in ("start","off","on","end")]
    require(start["totalEU"] == off["totalEU"] == 0 and off["tick"]-start["tick"] >= 120
            and off["source"]["occupiedSlots"] == 0 and off["machine"]["active"] is False
            and off["machine"]["input"]["item"] == "minecraft:cobblestone"
            and start["machine"]["input"] == off["machine"]["input"] == on["machine"]["input"]
            and off["machine"]["input"]["count"] == total and off["machine"]["output"]["count"] == 0,
            "UNPOWERED_CHANGE")
    require(on["tick"] > off["tick"] and on["source"]["occupiedSlots"] == 4 and on["totalEU"] == 400000
            and end["tick"]-on["tick"] >= 128*total and end["machine"]["output"]["count"] == total
            and end["machine"]["output"]["item"] == "minecraft:stone"
            and end["machine"]["input"]["count"] == int(bulk)
            and end["machine"]["active"] is False and end["totalEU"] <= 400000-512*total, "BAD_OUTPUT")
    if bulk:
        full, extra = records["full"], records["more"]
        require(on["tick"] < full["tick"] < extra["tick"] <= end["tick"]-200
                and full["machine"]["input"]["count"]==0 and extra["machine"]["input"]["item"]=="minecraft:cobblestone"
                and extra["machine"]["input"] == end["machine"]["input"]
                and full["machine"]["output"] == extra["machine"]["output"] == end["machine"]["output"],
                "FULL_STACK_CHANGED")
    return dict(unpoweredTicks=off["tick"]-start["tick"], produced=total, queued=int(bulk),
                netDebitEU=on["totalEU"]-end["totalEU"])


def check_reload(before, first, after, second, *, bulk=False):
    require(first["worldSession"] != second["worldSession"] and all(
        first[k] == second[k] for k in ("instance", "jarSha256", "build", "adapters")), "NOT_SAME_INSTALLATION")
    for device in ("machine", "source"):
        for field in ("xyz", "block", "metaTileId", "name", "facing"):
            require(before[device][field] == after[device][field], "DEVICE_CHANGED")
    for slot in ("input", "output"):
        require(canonical(before["machine"][slot]) == canonical(after["machine"][slot]), "STACK_CHANGED")
    require((250000 if bulk else 390000) <= after["totalEU"] <= before["totalEU"]
            and after["totalEU"] == after["machine"]["rawEU"] + after["source"]["totalEU"],
            "RELOAD_ENERGY")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--power", required=True, help="taskId for power.json")
    parser.add_argument("--reload", help="taskId for power-reload.json in the same instance")
    parser.add_argument("--faults", action="store_true", help="Require same-run empty, full and optional full reload")
    args = parser.parse_args()
    try:
        results, env = archive(args.root, args.power, "power")
        data = check_cycle(results)
        if args.reload:
            after, second = archive(args.root, args.reload, "power-reload")
            check_reload(results["end"], env, after["end"], second)
        if args.faults:
            for name in ("power-empty","power-full"):
                task = args.power.rsplit(".",1)[0] + "." + name
                fault, same = archive(args.root,task,name)
                require(same==env,"FAULT_ENVIRONMENT")
                data[name] = check_faults(fault,name=="power-full")
            if args.reload:
                after_full, env_full = archive(args.root,args.reload.rsplit(".",1)[0]+".power-full-reload",
                                               "power-full-reload")
                require(second == env_full,"FULL_RELOAD_ENVIRONMENT")
                check_reload(fault["end"],env,after_full["end"],env_full,bulk=True)
        print(json.dumps(dict(data, status="CONSISTENT", reload="CONSISTENT" if args.reload else "NOT_CHECKED")))
        return 0
    except (OSError, BridgeError, KeyError, TypeError, IndexError, ValueError) as exc:
        print(json.dumps({"status":"REVIEW", "reason":str(exc) if type(exc) is ValueError else "INCOMPLETE_ARCHIVE"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
