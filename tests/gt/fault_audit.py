"""Check archived GT fault cases. Read-only and independent of the current server state."""
import argparse
import json
from pathlib import Path

from power_audit import BridgeError, archive, canonical, check_reload, require


def stack(slot, count, item="minecraft:stone"):
    if not count:
        return dict(slot=slot, count=0)
    return dict(slot=slot, item=item, count=count, meta=0, tagged=False)


def line(data, names, site, count):
    x, y, z = site
    tick = -1
    for name in names:
        row = data[name]
        m, s = row["machine"], row["source"]
        require(row["xyz"] == m["xyz"] == site and s["xyz"] == [x+1, y, z]
                and row["tick"] == s["tick"] == m["tick"] > tick, "LINE_POSITION")
        tick = row["tick"]
        require(m["metaTileId"] == 261 and s["metaTileId"] == 171
                and s["occupiedSlots"] == 4 and m["acceptsEast"] is True
                and s["outputVoltage"] == m["inputVoltage"] == 32, "LV_CONNECTION")
        require(all(type(v) is int for v in (row["totalEU"], m["rawEU"], s["totalEU"]))
                and 0 <= m["rawEU"] <= 2080 and 0 <= s["totalEU"] <= 400000
                and row["totalEU"] == m["rawEU"] + s["totalEU"], "BAD_ENERGY")
    start, end = data["start"], data["end"]
    require(start["machine"]["input"] == stack(5, count, "minecraft:cobblestone")
            and start["machine"]["output"] == stack(6, 0) and start["totalEU"] == 400000
            and start["machine"]["rawEU"] == 0 and end["machine"]["input"] == stack(5, 0)
            and end["machine"]["active"] is False, "ORDER_BOUNDARY")
    require(start["source"]["emitsWest"] is True and end["source"]["emitsWest"] is True,
            "DISCONNECTED_LINE")
    return start["totalEU"] - end["totalEU"]


def trip(data):
    names = ("start", "cut", "off", "held", "restore", "end")
    debit = line(data, names, [104, 116, 104], 1)
    start, cut, off, held, restore, end = (data[key] for key in names)
    for point, west in ((cut, False), (restore, True)):
        turn = point["switch"]
        prior = turn["before"]
        source = dict(point["source"], emitsWest=not west, facing="EAST" if west else "WEST")
        require(turn["actor"] == "alice" and turn["path"] == "onWrenchRightClick"
                and turn["from"] == source["facing"] and turn["to"] == point["source"]["facing"]
                and turn["to"] == ("WEST" if west else "EAST") and point["source"]["emitsWest"] is west,
                "WRONG_SWITCH")
        require(canonical(prior) == canonical(dict({k:v for k,v in point.items() if k != "switch"}, source=source)),
                "SWITCH_SIDE_EFFECT")
    m = cut["machine"]
    require(m["active"] is True and m["duration"] == 128 and m["euPerTick"] == 4
            and m["input"] == stack(5, 0) and m["output"] == stack(6, 0)
            and 1 <= m["progress"] <= 5 and 0 < m["rawEU"] < 4 * (128 - m["progress"]), "NO_ACTIVE_ORDER")
    require(off["tick"] - cut["tick"] >= 200 and held["tick"] - off["tick"] >= 80
            and off["source"]["totalEU"] == held["source"]["totalEU"], "NO_OUTAGE_WINDOW")
    for point in (off, held):
        require(point["machine"]["stuttering"] is True and point["machine"]["rawEU"] < 4
                and point["machine"]["output"] == stack(6, 0) and point["source"]["emitsWest"] is False
                and point["source"]["facing"] == "EAST", "NO_STALL")
    require(end["machine"]["output"] == stack(6, 1) and end["machine"]["stuttering"] is False
            and end["tick"] - restore["tick"] >= 128 and 512 <= debit <= 10000, "NO_RECOVERY")
    return dict(cutProgress=m["progress"], cutEU=m["rawEU"], outageTicks=restore["tick"]-cut["tick"],
                deliveredToOutput=1, netDebitEU=debit)


def logistics(data, bulk=False):
    x, y, z = (104, 124, 104) if bulk else (108, 120, 104)
    count = 64 if bulk else 8
    total = count + int(bulk)
    names = ["start"] + (["bulk", "extra"] if bulk else []) + ["held", "resumed", "end"]
    debit = line(data, names, [x, y, z], count)
    held, running, end = data["held"], data["resumed"], data["end"]
    h = held["machine"]
    fit = data["fit"]
    require(fit["kind"] == "server_actor" and fit["networked"] is False and fit["actor"] == "alice"
            and fit["handled"] is True and fit["injected"] is False
            and fit["method"] == "ItemInWorldManager.activateBlockOrUseItem" and fit["face"] == 1
            and [(e["event"], e["xyz"]) for e in fit["events"]] ==
                [("RIGHT_CLICK_BLOCK", [x, y-2, z]), ("PLACE", [x, y-1, z])]
            and all(e["cancelled"] is False for e in fit["events"]), "NO_NATIVE_PLACEMENT")
    for action, old, new in (("lock","air","redstone_block"), ("unlock","redstone_block","air")):
        row = data[action]
        require(row["method"] == "redstone_input" and row["xyz"] == row["before"]["xyz"] == [x-1, y-1, z]
                and row["block"] == "minecraft:"+new and row["before"]["block"] == "minecraft:"+old,
                "NO_REDSTONE_CHANGE")
    require(data["locked"]["meta"] == 8 and data["open"]["meta"] == 0
            and data["locked"]["tick"] < held["tick"] < data["open"]["tick"] < running["tick"],
            "NO_BLOCKAGE")
    for key in ("drain", "locked", "hopper", "open", "transit"):
        row = data[key]
        require(row["xyz"] == [x, y-1, z] and row["block"] == "minecraft:hopper", "OTHER_DRAIN")
    for key in ("chest", "mid", "delivered"):
        row = data[key]
        require(row["xyz"] == [x, y-2, z] and row["block"] == "minecraft:chest", "OTHER_DESTINATION")
    require(h["output"] == stack(6, h["output"]["count"]) and data["chest"]["slots"] == []
            and data["hopper"]["slots"] == [] and data["actor"]["slots"] == [], "UNEXPECTED_ITEM")
    if bulk:
        pending = data["extra"]["machine"]
        require(data["bulk"]["machine"]["output"] == pending["output"] == h["output"] == stack(6, 64)
                and data["bulk"]["machine"]["input"] == stack(5, 0)
                and pending["input"] == h["input"] == stack(5, 1, "minecraft:cobblestone")
                and held["tick"] - data["extra"]["tick"] >= 200 and h["active"] is False, "NO_BACKPRESSURE")
    else:
        require(h["active"] is True and 2 <= h["output"]["count"] <= 4
                and h["input"] == stack(5, 7-h["output"]["count"], "minecraft:cobblestone"), "QUEUE_MISMATCH")
    mid_count = data["mid"]["slots"][0]["count"]
    require(1 <= mid_count < total and data["mid"]["slots"] == [stack(0, mid_count)]
            and running["machine"]["active"] is True, "NO_FLOW")
    require(end["machine"]["output"] == stack(6, 0) and data["transit"]["slots"] == []
            and data["delivered"]["slots"] == [stack(0, count)] + ([stack(1, 1)] if bulk else [])
            and end["tick"] - data["start"]["tick"] >= 128 * total
            and 512 * total <= debit <= 100000, "DELIVERY_MISMATCH")
    return dict(held=h["output"]["count"], midDelivery=mid_count, delivered=total, netDebitEU=debit)


def reloaded(case, before, env, after, env2):
    check_reload(before["end"], env, after["end"], env2, bulk=case!="trip")
    require("gt.powerSetup" not in env2["capabilities"] and after["end"]["source"]["emitsWest"] is True
            and after["end"]["source"]["occupiedSlots"] == 4 and after["end"]["machine"]["active"] is False,
            "UNSAFE_RELOAD")
    if case != "trip":
        for key in ("delivered","transit"):
            require(all(canonical(before[key][field]) == canonical(after[key][field])
                        for field in ("xyz","block","meta","slots")), "DELIVERY_CHANGED")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--reload-id", help="Repeat checks with the same instance and fixture permissions off")
    parser.add_argument("--cases", nargs="+", choices=("trip","logistics","drain"), default=["trip","logistics"])
    args = parser.parse_args()
    evidence = {}
    try:
        for case in args.cases:
            name = "power-" + case
            data, env = archive(args.root, args.run_id + "." + name, name)
            evidence[case] = trip(data) if case == "trip" else logistics(data, case == "drain")
            if args.reload_id:
                after, env2 = archive(args.root, args.reload_id+"."+name+"-reload", name+"-reload")
                reloaded(case, data, env, after, env2)
                evidence[case]["reload"] = "CONSISTENT"
        print(json.dumps(dict(status="CONSISTENT", cases=evidence)))
        return 0
    except (OSError, BridgeError, KeyError, TypeError, IndexError, ValueError) as exc:
        print(json.dumps(dict(status="REVIEW", case=case, cases=evidence,
                              reason=str(exc) if type(exc) is ValueError else "INCOMPLETE_ARCHIVE")))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
