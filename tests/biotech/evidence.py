"""Read the two closed BioTech manual runs and verify the four linked, original PNG files."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads, validate

TIERS = "ULV LV MV HV EV IV LuV ZPM UV UHV UEV UIV UMV UXV MAX".split()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def diagram(text):
    """External expectation from the preview's public construction instructions."""
    rows = [unicodedata.normalize("NFKC", value).split() for value in text.splitlines()]
    require(len(rows) == 7 and all(len(row) == 3 for row in rows[1:6]), "Incomplete diagram")
    base, middle, cap = map(list, zip(*rows[1:6]))
    require(base == ["FFIFF", "FFFFF", "EFSFM", "FFFFF", "FOKLF"]
            and middle == ["F...F", ".....", "..S..", ".....", "F...F"]
            and cap == ["..F..", ".GGG.", "FGGGF", ".GGG.", "..F.."], "Wrong south-facing EV guide")
    return dict(Counter("".join(base + middle * 3 + cap)))


def check_run(bridge, run, name):
    task = run + "." + name
    env = bridge.report(task, "environment.json")
    report = bridge.report(task)
    require(env["side"] == "dedicated_server" and env["profile"] == "gtnh" and env["world"] == "MTB_Test"
            and report["mode"] == env["mode"] == "real_ticks" and env["worldSession"] == report["worldSession"]
            and env["mods"]["biotech"] == "0.2.0-preview.1" and env["mods"]["modularui2"] == "2.3.99-1.7.10"
            and env["mods"]["minetestbridge"] == env["adapters"]["client"] == env["adapters"]["biotech"] == "1.0.0",
            "Wrong environment or version")
    scene = loads((ROOT / "scenarios/biotech" / (name + ".json")).read_bytes())
    scene.update(runId=run, worldSession=env["worldSession"])
    require(canonical(bridge.export(task)) == canonical(scene) and validate(scene)["sha256"] == report["sha256"]
            and report["actor"] == "viewer" and report["actorKind"] == "real_client"
            and report["state"] == "FINISHED" and report["verdict"] == "PASS" and report["firstDifference"] is None
            and report["completed"] == len(scene["steps"]), "Wrong scene or unsuccessful source task")
    steps = scene["steps"]
    values = report["results"]
    require(set(values) == {s["id"] for s in steps}, "Missing results")
    checks = [s for s in steps if s["op"] == "assert.equal"]
    require(len(checks) == report["assertions"], "Unexpected assertion count")
    for step in checks:
        value = values
        for key in step["field"].split("."):
            value = value[key]
        result = values[step["id"]]
        require(result["passed"] is True and result["field"] == step["field"]
                and canonical(step["expected"]) == canonical(value) == canonical(result["actual"])
                == canonical(result["expected"]), "Assertion mismatch at " + step["id"])
    events = list(bridge.events(task))
    require(events[0]["type"] == "RECEIVED" and events[0]["data"]["sha256"] == report["sha256"]
            and events[-1]["type"] == "FINISHED" and events[-1]["data"]["verdict"] == "PASS", "Event boundary")
    tick = report["startedTick"]
    seen = []
    for i, event in enumerate(events, 1):
        require(event["seq"] == i and tick <= event["tick"] <= report["endedTick"]
                and event["runId"] == run and event["requestId"] == name, "Event order")
        tick = event["tick"]
        if event["type"] in ("INTENT", "CONFIRMED", "ERROR"):
            require(event["actor"] == "viewer" and event["actorKind"] == "real_client", "Wrong event actor")
            seen.append((event["type"],event["step"],event["op"]))
            if event["type"] == "CONFIRMED":
                require(canonical(event["data"]) == canonical(values[event["step"]]), "Changed event " + event["step"])
    require(seen == [(k,s["id"],s["op"]) for s in steps for k in ("INTENT","CONFIRMED")], "Missing event")
    return env, values, steps, report


def inspect(bridge, run, name):
    env, results, steps, report = check_run(bridge, run, name)
    window = results["open"]["server"]["windowId"]
    require(1 <= window <= 255 and results["screen"]["client"]["screen"] == "world"
            and results["screen"]["server"]["windowId"] == 0, "Manual did not open or close")
    page = 1
    drawing = False
    frames = set()
    pages = set()
    leaf = None
    clock = 0
    checks = {"taskId":report["taskId"], "assertions":report["assertions"]}
    images = {}
    for step in steps:
        key, op = step["id"], step["op"]
        if op == "client.capture":
            before, after = results[key+"Before"], results[key+"After"]
            image = bridge.image(report["taskId"], key).metadata
            require(before["client"]["leaf"] == after["client"]["leaf"] == leaf
                    and before["server"]["tick"] <= image["serverTick"] <= after["server"]["tick"]
                    and before["client"]["clientTick"] < image["clientTick"] < after["client"]["clientTick"]
                    and image["windowId"] == window and image["screenClass"] == "GuiContainerWrapper"
                    and image["gui"] is True and image["sha256"] == after["server"]["captureSha256"],
                    "Missing linked capture at " + key)
            images[key] = image["sha256"]
        if not op.startswith("biotech."):
            continue
        pair = results[key]
        client, server = pair["client"], pair["server"]
        require(pair["source"] == "network_client" and client["clientTick"] > clock and server["confirmed"] is True
                and server["windowId"] == window == client["windowId"] and server["chatHidden"] is True
                and server["targetVersion"] == "0.2.0-preview.1", "Unexpected client receipt at " + key)
        clock = client["clientTick"]
        if op == "biotech.close":
            require(client["closed"] is server["closed"] is True, "Missing close receipt")
            continue
        next_leaf = client["leaf"]
        digest = next_leaf["frameSha256"]
        require(re.fullmatch("[a-f0-9]{64}", digest) and digest == server["frameSha256"]
                and client["owner"] == "biotech" and client["panel"] == "biotech.archive"
                and client["screenClass"] == "GuiContainerWrapper" and client["width"] == 304 and client["height"] == 228,
                "Unexpected manual panel at " + key)
        if op == "biotech.turn":
            button = step["button"]
            if button == "diagram":
                require(page == 5, "Diagram outside EV")
                drawing = not drawing
            else:
                page = {"next":page + 1, "previous":page - 1, "current":1}[button]
                drawing = False
            require(digest not in frames and client["interaction"] == "MUI_BUTTON", "Replayed revision at " + key)
        elif op == "biotech.inspect":
            require(leaf == next_leaf and client["interaction"] == "READ", "Changed observation at " + key)
        else:
            require(op == "biotech.open" and client["interaction"] == "BIOBOOK", "Wrong opening action")
        leaf = next_leaf
        require(leaf["page"] == page == server["page"] and leaf["tier"] == TIERS[page-1]
                and leaf["diagram"] is drawing and bool(leaf["title"]) and 1 <= leaf["lines"] <= 7,
                "Unexpected leaf at " + key)
        if drawing:
            checks["evPlan"] = diagram(leaf["text"])
        frames.add(digest)
        pages.add(page)
    require(len(images) == len(set(images.values())) == (4 if name == "tour" else 0), "Duplicate or missing PNG")
    require(len(pages) == (15 if name == "tour" else 1), "Incomplete manual traversal")
    checks.update(pages=len(pages), images=images)
    return env, report, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    bridge = Bridge(args.root)
    env, first, manual = inspect(bridge, args.run_id, "manual")
    again, second, tour = inspect(bridge, args.run_id, "tour")
    require(env == again and first["endedTick"] <= second["startedTick"], "Different session or wrong order")
    print(json.dumps(dict(status="CONSISTENT", manual=manual, tour=tour, visualReview="REQUIRED")))


if __name__ == "__main__":
    try:
        main()
    except (BridgeError, OSError, ValueError, TypeError, KeyError, IndexError) as error:
        print(json.dumps({"status":"REVIEW", "reason":str(error) if type(error) is ValueError else "INCOMPLETE_ARCHIVE"}))
        sys.exit(2)
