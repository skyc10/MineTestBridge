"""Run one stage against an already-running isolated local MTB server. No process control."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))

from mtb import Bridge, BridgeError, canonical, loads

FACES = {"DOWN": (0, -1, 0), "UP": (0, 1, 0), "NORTH": (0, 0, -1),
         "SOUTH": (0, 0, 1), "WEST": (-1, 0, 0), "EAST": (1, 0, 0)}
POSITIONS = {"furnace": [100, 120, 100], "bus": [104, 120, 100],
             "tank": [100, 120, 104], "power": [104, 120, 104]}


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def gt_environment(info, *, archive=False):
    allowed = ("0.2.0", "0.2.1", "0.3.0", "0.4.0", "0.5.0", "1.0.0") if archive else ("1.0.0",)
    return (info.get("side") == "dedicated_server" and info.get("mode") == "real_ticks"
            and isinstance(info.get("mods"), dict) and info["mods"].get("gregtech") == "5.09.54.279"
            and isinstance(info.get("adapters"), dict) and info["adapters"].get("gt") in allowed
            and ("minetestbridge" not in info["mods"] or info["mods"]["minetestbridge"] == info["adapters"]["gt"]))


def port_events(report, events):
    """Bind each port observation to exactly one confirmed event from the same run."""
    seen = []
    for event in events:
        if event.get("type") != "CONFIRMED" or event.get("op") != "gt.ports":
            continue
        step = event.get("step")
        value = event.get("data")
        if (not isinstance(step, str) or step in seen or not isinstance(value, dict)
                or not isinstance(report.get("results"), dict)
                or any(event.get(k) != report.get(k) for k in ("runId", "requestId"))
                or type(event.get("tick")) is not int or event["tick"] != value.get("tick")
                or canonical(value) != canonical(report["results"].get(step))):
            raise BridgeError("INVALID_REPORT", "inconsistent gt.ports confirmation")
        seen.append(step)
    return seen


def check_ports(results):
    """Compare four idle fixtures with the direction rules of the pinned GT5U implementation."""
    cache_differences = []
    for key, position in POSITIONS.items():
        sample = results[key]
        before, after = results[key + "Before"], results[key + "After"]
        xyz = sample["xyz"]
        check(xyz == position and sample["source"] == "gregtech.tile", f"{key} {xyz}: wrong position or source")
        check(before["tick"] <= sample["tick"] <= after["tick"] and sample["transfer"] == "NOT_TESTED",
              f"{key} {xyz}: expected a server read bracketed by gt.read")
        for field in ("source", "xyz", "block", "meta", "metaTileId", "name", "facing"):
            check(before[field] == sample[field] == after[field], f"{key} {xyz}: unstable {field}")
        for field in ("inventory", "fluids", "energy", "progress"):
            check(before[field] == after[field], f"{key} {xyz}: changed {field} around the observation")
        for field in ("stored", "capacity", "inputVoltage", "outputVoltage"):
            check(before["energy"][field] == sample["energy"][field], f"{key} {xyz}: unexpected {field}")
        front = before["facing"]
        check(front in FACES and set(sample["sides"]) == FACES.keys(), f"{key} {xyz}: invalid facing or incomplete sides")
        check(FACES.get(sample["backFacing"]) == tuple(-v for v in FACES[front]), f"{key} {xyz}: wrong rear face")
        check(sample["energy"]["inputDeclared"] is (key in ("power", "furnace"))
              and sample["energy"]["outputDeclared"] is False, f"{key} {xyz}: wrong EU declarations")
        if key == "furnace":
            check(sample["mainFacing"] in ("NORTH", "SOUTH", "EAST", "WEST")
                  and sample["mainFacing"] != front, f"{key} {xyz}: invalid front texture face")
        if key in ("bus", "tank"):
            rules = sample["itemRules"]
            check(rules["insertFaces"] == rules["extractFaces"] == [front],
                  f"{key} {xyz}: expected front-only item access before filtering")
        for side, offset in FACES.items():
            face = sample["sides"][side]
            where = f"{key} {xyz} {side}"
            check(face["offset"] == list(offset) and FACES.get(face["opposite"]) == tuple(-v for v in offset)
                  and face["covered"] is False, f"{where}: unexpected orientation or cover")
            energy = face["energy"]
            # Compare the evaluated side to the independent machine rule. Caches are separate observations.
            expected = (key == "power" and side == front) or (key == "furnace" and side != sample["mainFacing"])
            check(energy["input"] is expected and energy["output"] is False,
                  f"{where}: expected EU input={expected}, output=False, observed {energy}")
            check(isinstance(energy["cachedInput"], bool) and isinstance(energy["cachedOutput"], bool),
                  f"{where}: missing EU cache readings")
            if energy["input"] != energy["cachedInput"] or energy["output"] != energy["cachedOutput"]:
                cache_differences.append({"xyz": xyz, "side": side, "energy": energy})
            items = face["items"]
            check(items["inventorySize"] == before["inventory"]["size"] and items["truncated"] is False
                  and items["count"] == len(items["slots"]) == len(set(items["slots"]))
                  and all(type(i) is int and 0 <= i < items["inventorySize"] for i in items["slots"]),
                  f"{where}: incomplete or invalid slot list")
            if key == "bus":
                check(items["slots"] == [0, 1, 2, 3], f"{where}: exposed circuit slot or missing inventory slot")
            if key == "power":
                check(not items["slots"], f"{where}: unexpected energy hatch inventory")
            fluids = face["fluids"]
            visible = fluids["visible"]
            check(visible["side"] == side and visible["truncated"] is False
                  and visible["size"] == len(visible["tanks"]), f"{where}: incomplete or wrong fluid side")
            # MetaTileEntity defaults to both declarations even on hatches with no actual tanks.
            if key != "furnace":
                check(fluids["inputDeclared"] is True and fluids["outputDeclared"] is True,
                      f"{where}: unexpected GT fluid direction declarations")
            if key == "furnace":
                active_side = side != sample["mainFacing"]
                check(fluids["outputDeclared"] is active_side and isinstance(fluids["inputDeclared"], bool)
                      and (side == front or fluids["inputDeclared"] is active_side),
                      f"{where}: wrong basic-machine fluid directions")
            if key == "tank":
                check(visible["size"] == 1 and visible["tanks"][0]["capacity"] == 16000
                      and visible["tanks"][0]["empty"] is True, f"{where}: expected one empty LV input hatch")
    return {"inspectedFaces": 24, "cacheDifferences": cache_differences, "transfer": "NOT_TESTED"}


def submit(bridge, status, run_id, name, verdict, *, code=None, assertions=0):
    data = loads((ROOT / "scenarios/gt" / (name + ".json")).read_bytes())
    data.update(worldSession=status["worldSession"], runId=run_id)
    receipt = bridge.run(data, strict_capabilities=True)
    task = receipt["taskId"]
    report = bridge.wait(task, timeout=data["limits"]["seconds"] + 30)
    print(json.dumps({key: report.get(key) for key in
                      ("taskId", "worldSession", "state", "verdict", "assertions", "firstDifference")},
                     ensure_ascii=False))
    check(report["worldSession"] == status["worldSession"] and report["sha256"] == receipt["sha256"],
          f"{task}: wrong request/session")
    check(report["state"] == "FINISHED" and report["verdict"] == verdict, f"{task}: unexpected outcome")
    check(report["assertions"] == assertions, f"{task}: expected {assertions} assertions")
    if code:
        error = report["firstDifference"]
        expected = data["steps"][-1]
        check(error["code"] == code and error["step"] == expected["id"] and error["xyz"] == expected["at"],
              f"{task}: rejection did not match expected code and position")
        check(set(report["results"]) == {s["id"] for s in data["steps"][:-1]},
              f"{task}: expected the exact prefix up to the denied operation")
    if name == "ports":
        check(port_events(report, bridge.events(task)) == ["furnace", "bus", "tank", "power"],
              f"{task}: inconsistent port observations")
        print(json.dumps(check_ports(report["results"])))
    if name == "fixtures":
        again = bridge.run(data)
        check(again["duplicate"] and again["taskId"] == task, f"{task}: request was not deduplicated")
        samples = report["results"]["trace"]["samples"]
        check(len(samples) == 8 and all(b["tick"] == a["tick"] + 1 for a, b in zip(samples, samples[1:])),
              f"{task}: incomplete tick timeline")
        check(all(s["energy"]["stored"] == 0 and not s["progress"]["active"] for s in samples),
              f"{task}: unpowered furnace was not idle")
        receipts = [e for e in bridge.events(task) if e["type"] == "CONFIRMED" and e.get("op") == "gt.fixture"]
        check(len(receipts) == 4, f"{task}: expected four fixture confirmations")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="MTB exchange root, defaults to MTB_ROOT")
    parser.add_argument("--run-id", required=True, help="unique for this isolated test world")
    parser.add_argument("--phase", choices=("discover", "fixtures", "reload", "ports"), default="discover")
    parser.add_argument("--before-root", type=Path, help="previous exchange root if running from a restored copy")
    args = parser.parse_args()
    bridge = Bridge(args.root)
    status = bridge.status()
    check(status["ready"], "No fresh local server handshake")
    check(gt_environment(status), "Unexpected server or GT adapter version")
    if args.phase == "discover":
        submit(bridge, status, args.run_id, "discovery", "OBSERVED")
    elif args.phase == "fixtures":
        submit(bridge, status, args.run_id, "fixtures", "PASS", assertions=14)
        submit(bridge, status, args.run_id, "occupied", "BLOCKED", code="GT_OCCUPIED")
        submit(bridge, status, args.run_id, "forbidden", "BLOCKED", code="INVALID_ARGUMENT")
    elif args.phase == "ports":
        submit(bridge, status, args.run_id, "ports", "PASS", assertions=28)
        submit(bridge, status, args.run_id, "ports-missing", "BLOCKED", code="GT_NOT_MACHINE", assertions=1)
    else:
        source = Bridge(args.before_root) if args.before_root else bridge
        before = source.report(args.run_id + ".fixtures")
        check(before["verdict"] == "PASS" and before["assertions"] == 14, "No successful fixture baseline")
        check(before["worldSession"] != status["worldSession"], "Reload requires another server process")
        after = submit(bridge, status, args.run_id, "reload", "PASS", assertions=12)
        for key in ("furnace", "bus", "tank", "power"):
            for field in ("name", "block", "meta", "xyz", "facing"):
                check(before["results"][key][field] == after["results"][key][field],
                      f"{key}.{field} changed on reload")


if __name__ == "__main__":
    main()
