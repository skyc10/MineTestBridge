"""Audit a completed built-in furnace run, including paired server reads and original PNG files."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads, validate

TEMPLATES = ROOT / "scenarios/gt-client"
NAME = "basicmachine.e_furnace.tier.01"
AT = [100, 120, 100]


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def environment(info):
    require(info["world"] == "MTB_Test" and info["side"] == "dedicated_server"
            and info["mode"] == "real_ticks" and info["protocol"] == "1.0", "Unexpected server or world")
    require(info["mods"].get("gregtech") == "5.09.54.279" and info["mods"].get("modularui2") == "2.3.99-1.7.10",
            "Expected GTNH 2.9.3 with the pinned GT and MUI2 versions")
    versions = [info["adapters"].get(adapter) for adapter in ("gt", "client", "gtclient")]
    require(versions[0] in ("0.1.0", "0.2.0", "0.2.1", "0.3.0", "0.4.0", "0.5.0", "1.0.0") and versions == [versions[0]] * 3,
            "Incompatible or mixed GT client adapters")
    require(info["mods"].get("minetestbridge") == versions[0], "Wrong MTB host for this adapter set")


def audit_history(scene, summary, events):
    require(events[0]["type"] == "RECEIVED" and events[0]["data"]["sha256"] == summary["sha256"]
            and events[-1]["type"] == "FINISHED" and events[-1]["data"]["verdict"] == "PASS"
            and events[-1]["data"]["firstDifference"] is None, "Missing initial or terminal receipt")
    tick = summary["startedTick"]
    seen = []
    for seq, row in enumerate(events, 1):
        require(row["seq"] == seq and tick <= row["tick"] <= summary["endedTick"]
                and row["runId"] == scene["runId"] and row["requestId"] == scene["requestId"],
                "Event order, task or clock mismatch")
        tick = row["tick"]
        if row["type"] not in ("INTENT", "CONFIRMED", "ERROR"):
            continue
        require(row["actor"] == "viewer" and row["actorKind"] == "real_client", "Wrong event actor")
        seen.append((row["type"], row["step"], row["op"]))
        if row["type"] == "CONFIRMED":
            require(canonical(summary["results"][row["step"]]) == canonical(row["data"]),
                    "Summary differs from the original event for " + row["step"])
    expected = [(kind, s["id"], s["op"]) for s in scene["steps"] for kind in ("INTENT", "CONFIRMED")]
    require(seen == expected, "Missing, duplicated or out-of-order step")


def audit_furnace(results, image):
    before = results["before"]
    for key in ("before", "during", "after"):
        reading = results[key]
        require(reading["source"] == "gregtech.tile" and reading["xyz"] == AT and reading["name"] == NAME
                and reading["block"] == "gregtech:gt.blockmachines", "Wrong server machine at " + key)
        for field in ("metaTileId", "meta", "facing", "inventory", "fluids"):
            require(reading.get(field) == before.get(field), "Changed furnace field " + field)
        require(reading["energy"]["stored"] == 0 and reading["energy"]["capacity"] == 2048
                and reading["progress"]["active"] is False, "Unexpected active or energized furnace")
        inv = reading["inventory"]
        require(inv["hasMore"] is False and inv["offset"] == 0 and 0 < inv["size"] == len(inv["slots"]) <= 64
                and all(s["slot"] == i and s["empty"] is True for i, s in enumerate(inv["slots"])),
                "Missing, truncated or nonempty inventory")
    opened = results["opened"]["server"]
    window = opened["windowId"]
    require(0 < window <= 255 and opened["slotCount"] > 0, "Invalid opening receipt")
    for key in ("opened", "layout", "matched", "closed"):
        step = results[key]
        client, server = step["client"], step["server"]
        require(step["xyz"] == server["xyz"] == AT and server["confirmed"] is True and server["reading"] == "before"
                and server["name"] == NAME and server["windowId"] == window == client["windowId"],
                "Mismatched paired furnace receipt at " + key)
        if key == "closed":
            require(client["closed"] is server["closed"] is True, "Missing close receipt")
        else:
            require(client["screenClass"] == "GuiContainerWrapper" and client["owner"] == "gregtech"
                    and client["panel"] == NAME and client["slotCount"] == opened["slotCount"] == server["slotCount"],
                    "Wrong client furnace GUI")
    require(image["gui"] is True and image["screenClass"] == "GuiContainerWrapper" and image["windowId"] == window
            and image["sha256"] == results["matched"]["server"]["captureSha256"], "Unpaired GUI capture")
    require(before["tick"] <= opened["tick"] <= results["layout"]["server"]["tick"] <= results["during"]["tick"]
            <= image["serverTick"] <= results["matched"]["server"]["tick"] <= results["closed"]["server"]["tick"]
            <= results["after"]["tick"], "Furnace evidence in wrong order")
    require(results["layout"]["client"]["clientTick"] < image["clientTick"] < results["matched"]["client"]["clientTick"],
            "Missing surrounding client observations")
    require(results["screen"]["client"]["screen"] == "world" and results["screen"]["server"]["windowId"] == 0,
            "Window still open")
    panel = results["matched"]["client"]
    require(panel["panelBounds"]["width"] > 0 and panel["panelBounds"]["height"] > 0
            and 0 < panel["widgetCount"] <= 256 and len(panel["controls"]) <= 64, "Invalid panel layout")
    return {key: panel[key] for key in ("panel", "windowId", "panelBounds", "slotCount", "widgetCount",
                                       "buttonWidgets", "slotWidgets", "progressWidgets", "truncated")}


def audit_hand(results):
    selection = results["hand"]
    previous = selection["server"]["previousSlot"]
    selected = selection["server"]["hand"]["selected"]
    changed = selected != previous
    require(0 <= selected < 9 and 0 <= previous < 9 and selection["server"]["confirmed"] is True
            and selection["client"]["previousSlot"] == previous and selection["client"]["changed"] is changed
            and selection["client"]["method"] == ("PlayerControllerMP.updateController" if changed else "already_empty"),
            "Invalid held slot transition")
    for side in ("client", "server"):
        start = results["online"][side]["hand"]
        require(start["selected"] == previous and start["empty"] is (not changed) and start["hasEmptySlot"] is True,
                "Unexpected initial hotbar state")
        for key in ("hand", "pose"):
            hand = results[key][side]["hand"]
            require(hand["selected"] == selected and hand["empty"] is True and hand["count"] == 0
                    and hand["cursorOccupied"] is False and hand["containerOpen"] is False,
                    "Hand or cursor changed during observation")
    return {"selected": selected, "previousSlot": previous, "changed": changed}


def audit_camera(view, result):
    require(view is not None, "Missing preceding camera fixture")
    x, y, z = view["at"]
    expected = (x + .5, y, z + .5)
    for side in ("client", "server"):
        pose = result[side]
        position = pose["position"]
        yaw_error = (pose["yaw"] - view["yaw"] + 180) % 360 - 180
        require(len(position) == 3 and all(abs(a - b) < .05 for a, b in zip(position, expected))
                and abs(yaw_error) <= .5 and abs(pose["pitch"] - view["pitch"]) <= .5,
                "Camera drift after " + view["id"] + " on " + side)


def audit(bridge, task):
    scene, summary = bridge.export(task), bridge.report(task)
    env = bridge.report(task, "environment.json")
    environment(env)
    template = loads((TEMPLATES / "furnace.json").read_bytes())
    template.update(runId=scene["runId"], worldSession=scene["worldSession"])
    require(canonical(scene) == canonical(template) and validate(template)["sha256"] == summary["sha256"]
            and scene["worldSession"] == summary["worldSession"] == env["worldSession"], "Wrong template or session")
    checks = [s for s in scene["steps"] if s["op"] == "assert.equal"]
    require(summary["state"] == "FINISHED" and summary["verdict"] == "PASS" and summary["firstDifference"] is None
            and summary["assertions"] == len(checks) and summary["completed"] == len(scene["steps"])
            and summary["actor"] == "viewer" and summary["actorKind"] == "real_client"
            and summary["mode"] == "real_ticks", "Expected a successful structural run by the paired viewer")
    audit_history(scene, summary, list(bridge.events(task)))
    results = summary["results"]
    for step in checks:
        value = results
        for key in step["field"].split("."):
            value = value[key]
        result = results[step["id"]]
        require(result["passed"] is True and result["field"] == step["field"]
                and canonical(step["expected"]) == canonical(value) == canonical(result["actual"])
                == canonical(result["expected"]), "Assertion mismatch for " + step["field"])
    images = {}
    view = None
    camera = {k: results["online"]["client"][k] for k in ("hudHidden", "thirdPerson", "fov")}
    require(all(results["pose"]["client"][k] == v for k, v in camera.items()), "Camera not restored at task end")
    for step in scene["steps"]:
        if not step["op"].startswith(("client.", "gtclient.")):
            continue
        key = step["id"]
        result = results[key]
        client, server = result["client"], result["server"]
        require(result["source"] == "network_client" and client["clientTick"] > 0
                and summary["startedTick"] <= server["tick"] <= summary["endedTick"], "Missing two-sided evidence")
        if step["op"] == "client.view":
            require(server["confirmed"] is True and server["xyz"] == step["at"], "Unconfirmed camera location")
            view = step
            audit_camera(view, result)
        if step["op"] == "client.capture":
            audit_camera(view, result)
            # The SDK also verifies the exact path, source, digest, IHDR, CRCs, compression and pixel length.
            images[key] = bridge.image(task, key).metadata
            require(client["before"] == camera and client["gl"] == results["online"]["client"]["gl"],
                    "Camera or renderer changed")
    require(len({i["sha256"] for i in images.values()}) == len(images), "Unexpected duplicate frame")
    panel = audit_furnace(results, images["gui"])
    hand = audit_hand(results)
    return {"taskId": task, "assertions": len(checks), "visualReview": "REQUIRED",
            "machine": NAME, "xyz": AT, "hand": hand, "panel": panel, "images": images}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Original runs/<runId>.furnace directory")
    try:
        path = parser.parse_args().run.resolve(strict=True)
        require(path.parent.name == "runs", "Expected original runs/<task> layout")
        print(json.dumps(audit(Bridge(path.parent.parent), path.name), indent=2))
    except (BridgeError, OSError, ValueError, TypeError, KeyError, IndexError) as error:
        sys.exit(f"GT client evidence mismatch: {error}")
