"""Audit completed built-in client runs offline. No game connection, no evidence writes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import uuid

import chest_timeline
import frame_sync

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads, validate

TEMPLATES = ROOT / "scenarios/client"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def field(results, path):
    value = results
    for part in path.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def picture(directory, step):
    # SDK verifies command/event/response identity and the path, digest, chunks, dimensions and compressed pixels.
    require(directory.parent.name == "runs", "Keep screenshots in the original runs/<task> layout")
    return Bridge(directory.parent.parent).image(directory.name, step).metadata


def verify_cameras(results, images):
    keys = ("hudHidden", "thirdPerson", "fov")
    baseline = {k: results["camera"]["client"][k] for k in keys}
    require(all(results["after"]["client"][k] == baseline[k] for k in keys), "Camera not restored at task end")
    window = results["open"]["server"]["windowId"]
    require(window > 0 and results["close"]["server"]["windowId"] == 0, "Unexpected open/close state")
    for step, image in images.items():
        frame = results[step]["client"]
        require(frame["before"] == baseline and frame["restored"] is True, "Camera leaked between captures")
        require(frame["gl"] == results["camera"]["client"]["gl"], "Renderer changed")
        if image["gui"]:
            require(image["windowId"] == window and image["screenClass"] == "GuiChest", "Wrong container screenshot")
    for gui, shot in (("window", "before"), ("hotbar", "taken"), ("again", "returned")):
        screen = results[gui]["client"]
        require(screen["windowId"] == window and screen["clientTick"] < results[shot]["client"]["clientTick"],
                "Missing matching GUI readback")
    require(len({images[step]["sha256"] for step in ("detail", "wide", "rear", "front")}) == 4,
            "Expected four distinct world frames")
    require(all(images["taken"]["sha256"] != images[shot]["sha256"] for shot in ("before", "returned")),
            "Unchanged image while the stack was moved")


def verify_hand(results):
    states = {}
    for step in ("before", "choose", "after"):
        row = results[step]
        hand = row["client"]["hand"]
        require(hand == row["server"]["hand"], "Client and server hotbar readbacks differ")
        require(type(hand["selected"]) is int and 0 <= hand["selected"] <= 8 and hand["hasEmptySlot"] is True
                and all(hand[key] is False for key in ("containerOpen", "cursorOccupied", "sneaking", "usingItem")),
                "Unexpected interaction state")
        states[step] = hand
    require(not results["before"]["client"]["screenOpen"] and not results["after"]["client"]["screenOpen"],
            "Unexpected screen during selection")
    previous, current = states["before"], states["after"]
    action = results["choose"]
    require(states["choose"] == current and current["empty"] is True and current["count"] == 0
            and action["server"]["confirmed"] is True, "Missing empty hand confirmation")
    changed = previous["selected"] != current["selected"]
    require(action["server"]["previousSlot"] == action["client"]["previousSlot"] == previous["selected"]
            and changed is action["client"]["changed"] and changed is not previous["empty"],
            "Unexpected hotbar selection change")
    require(action["client"]["method"] == ("PlayerControllerMP.updateController" if changed else "already_empty"),
            "Wrong hotbar synchronization method")


def verify_click(client, *, strict=False, shared=False):
    """Keep archived pre-diagnostic reports readable. Never infer server outcomes from prediction."""
    def counts(name):
        pair = client.get(name)
        require(isinstance(pair, list) and len(pair) == 2 and all(type(v) is int and v >= 0 for v in pair),
                "Invalid client " + name)
        return pair

    require(client["click"] == "shift_left", "Unexpected client click method")
    before = counts("before")
    counts("predictedCounts")
    if shared:
        require(before[1] in (0, 1) and client.get("sourceAlreadyEmpty") is (before[1] == 0),
                "Source availability does not match the pre-click observation")
    diagnostics = {"slotCanTake", "clickReturnedStack", "immediateCounts"}
    if not strict and not diagnostics.intersection(client):
        return False
    require(diagnostics.issubset(client) and type(client["slotCanTake"]) is bool
            and type(client["clickReturnedStack"]) is bool, "Incomplete or invalid click diagnostics")
    counts("immediateCounts")
    return True


def verify_dual(step, result, *, strict=False, timeline=False):
    who = ["viewer", "viewer2"]
    users = result["identities"]
    require(result["source"] == "paired_network_clients" and set(users) == set(who)
            and all(users[user]["kind"] == "real_client" for user in who)
            and all(users[user]["uuid"] == chest_timeline.UUIDS[user] for user in who),
            "Missing independent local client identities")
    server, stages = result["server"], result["stages"]
    timing = server["tickTimes"]
    require(timing["samples"] == server["completedTick"] - server["dispatchedTick"] > 0
            and 0 < timing["meanMspt"] <= timing["maxMspt"] and 0 < timing["p95Mspt"] <= timing["maxMspt"],
            "Unexpected dedicated server tick sample")
    frames = step["op"] == "client.parallel"
    race = step.get("race", False)
    order = ["frames"] if frames else ["empty", "view", "open", "inspect"] + (["click", "sync"] if race else []) + ["close"]
    require(set(stages) == set(order), "Unexpected paired action phases")
    last = server["dispatchedTick"]
    for phase in order:
        row = stages[phase]
        require(last <= row["dispatchedTick"] < row["completedTick"] <= server["completedTick"],
                "Unexpected paired action timeline")
        for user in who:
            response = row[user]
            require(response["source"] == "network_client" and response["client"]["clientTick"] > 0
                    and row["dispatchedTick"] < response["server"]["tick"] <= row["completedTick"],
                    "Missing paired response")
        last = row["completedTick"]
    if frames:
        records = [stages["frames"][a]["client"] for a in who]
        common = min(c["endedMs"] for c in records) - max(c["startedMs"] for c in records)
        require(common == server["overlapMs"] > 0 and server["overlapConfirmed"] is True,
                "Missing overlapping client samples")
        for sample in records:
            require(sample["frames"] == step["frames"] and sample["start"]["gl"] == sample["end"]["gl"]
                    and 0 < sample["medianMs"] <= sample["p95Ms"] <= sample["maxMs"], "Mixed renderer or frame count")
        report = {"tickTimes": timing, "overlapMs": common,
                  "clients": {a: {"gl": c["start"]["gl"], "p95Ms": c["p95Ms"]} for a, c in zip(who, records)}}
        if "frameSync" in result or any({"framePhase", "acceptedMs", "releaseMs"}.intersection(c) for c in records):
            report["frameSync"] = frame_sync.verify(step, result.get("frameSync"), result=result)
        return report
    before, after = server["before"], server["after"]
    require(server["xyz"] == step["at"] and server["sameChest"] is True and server["closed"] is True
            and server["conserved"] is True and server["synchronized"] is True and len(before) == len(after) == 3
            and before[2] == 1 and sum(before) == sum(after), "Shared chest accounting mismatch")
    x, y, z = step["at"]
    diagnostics = []
    both_saw_stack = True
    for index, user in enumerate(who):
        require(stages["view"][user]["server"]["xyz"] == [x, y, z + (2 if index == 0 else -2)]
                and stages["open"][user]["server"]["xyz"] == step["at"]
                and stages["close"][user]["client"]["closed"] is True
                and stages["close"][user]["server"]["windowId"] == 0, "Incorrect stance, target or window")
        window = stages["open"][user]["server"]["windowId"]
        require(window > 0 and stages["open"][user]["client"]["windowId"] == window,
                "Unconfirmed shared window")
        for phase in (["inspect", "click", "sync"] if race else ["inspect"]):
            entry = stages[phase][user]
            client = entry["client"]
            require(entry["server"]["windowId"] == client["windowId"] == window and client["slot"] == 0,
                    "Unexpected shared chest slot")
            if phase == "click":
                diagnostics.append(verify_click(client, strict=strict or "timeline" in result, shared=True))
                both_saw_stack &= not client["sourceAlreadyEmpty"]
            elif phase == "inspect":
                require(client["item"] == "minecraft:stone" and client["counts"] == [before[index], 1],
                        "Shared contents before click do not match")
            else:
                require(client["counts"] == [after[index], 0], "Client did not resynchronize")
    if race:
        delta = [a - b for a, b in zip(after, before)]
        require(delta in ([1, 0, -1], [0, 1, -1]) and server["winner"] == who[delta.index(1)],
                "No single authoritative winner")
    else:
        require(before == after and "winner" not in server, "Unexpected item movement")
    receipt = {"tickTimes": timing, "before": before, "after": after, "winner": server.get("winner")}
    if race:
        require(diagnostics[0] == diagnostics[1], "Different click schemas on the two clients")
        receipt.update(clickDiagnostics=all(diagnostics), bothSawStackAtClick=both_saw_stack)
    if "timeline" in result or timeline:
        receipt["timeline"] = chest_timeline.verify(step, result, required=timeline)
    return receipt


def verify_dual_failure(step, difference, *, empty=False, strict=False, timeline=False):
    """Audit the expected empty-box refusal or an explicitly requested historical sync failure."""
    code = "STACK_MISMATCH" if empty else "CLIENT_DESYNC"
    require(difference["step"] == "dual" and difference["xyz"] == step["at"] and difference["code"] == code
            and difference["phase"] == ("inspect" if empty else "sync"), "Unexpected paired failure")
    report = {"code": code, "xyz": difference["xyz"], "phase": difference["phase"], "actual": difference["actual"]}
    if empty:
        require(not {"inspect", "click", "sync", "close"}.intersection(difference), "Empty fixture proceeded to click")
    else:
        before = chest_timeline.vector(difference["before"], 3)
        after = chest_timeline.vector(difference["serverCounts"], 3)
        require(before[2] == 1 and [a - b for a, b in zip(after, before)] in ([1, 0, -1], [0, 1, -1]),
                "Unexpected authoritative inventory change")
        mismatches, diagnostics = [], []
        for i, user in enumerate(chest_timeline.UUIDS):
            inspect = difference["inspect"][user]["client"]
            click = difference["click"][user]["client"]
            sync = difference["sync"][user]["client"]
            require(inspect["counts"] == [before[i], 1] and inspect["item"] == "minecraft:stone"
                    and inspect["windowId"] == click["windowId"] == sync["windowId"] > 0
                    and inspect["slot"] == click["slot"] == sync["slot"] == 0, "Inconsistent pre-click state")
            diagnostics.append(verify_click(click, strict=strict or "timeline" in difference, shared=True))
            if chest_timeline.vector(sync["counts"], 2) != [after[i], 0]:
                require(sync["elapsedClientTicks"] == 200, "Missing 200-tick final mismatch")
                mismatches.append((user, sync["counts"], [after[i], 0]))
        require(mismatches and mismatches[0] == (difference["participant"], difference["actual"], difference["expected"])
                and diagnostics[0] == diagnostics[1], "Wrong failed participant or counts")
        report.update(participant=difference["participant"], serverCounts=after, before=before,
                      expected=difference["expected"], clickDiagnostics=all(diagnostics))
    report["timeline"] = chest_timeline.verify(step, difference, required=timeline or empty, failure=code)
    return report


def history(events, scene, summary):
    require(events[0]["type"] == "RECEIVED" and events[0]["data"]["sha256"] == summary["sha256"],
            "Unexpected initial event")
    require(events[-1]["type"] == "FINISHED" and events[-1]["data"]["verdict"] == summary["verdict"]
            and events[-1]["data"]["firstDifference"] == summary["firstDifference"], "Unexpected final event")
    actors = {a["id"]: a["kind"] for a in [scene["actor"], *scene.get("actors", [])]}
    requested = {step["id"]: step for step in scene["steps"]}
    tick = summary["startedTick"]
    warnings = set()
    seen = []
    for seq, row in enumerate(events, 1):
        require(row["seq"] == seq and tick <= row["tick"] <= summary["endedTick"], "Event sequence or clock mismatch")
        require(row["runId"] == scene["runId"] and row["requestId"] == scene["requestId"], "Mixed task events")
        tick = row["tick"]
        if row["type"] not in ("INTENT", "CONFIRMED", "ERROR"):
            continue
        actor = row["actor"]
        step = requested[row["step"]]
        require(row["op"] == step["op"], "Wrong event operation")
        paired = row["op"].startswith("client.") or row["op"] == "fault.disconnect"
        if paired:
            require(actor == step.get("actor", scene["actor"]["id"]), "Incorrect client event actor")
        if actors[actor] != row["actorKind"]:
            require(not paired, "Incorrect client event actor kind")
            warnings.add("actorKind mismatch for " + row["step"])
        if row["type"] == "CONFIRMED":
            seen.append((row["step"], row["op"]))
            require(row["data"] == summary["results"][row["step"]], "Event data differs from summary")
        elif row["type"] == "ERROR":
            require(row["data"] == summary["firstDifference"], "Unexpected error data")
    require(seen == [(x["id"], x["op"]) for x in scene["steps"][:summary["completed"]]], "Step history mismatch")
    return sorted(warnings)


def inspect(path, *, strict=False, timeline=False, allow_desync=False, allow_no_overlap=False):
    directory = Path(path).resolve(strict=True)
    env = loads((directory / "environment.json").read_bytes())
    summary = loads((directory / "summary.json").read_bytes())
    raw = (directory / "scenario.json").read_bytes()
    scene = loads(raw)
    valid = validate(scene)
    name = scene["requestId"]
    require(name in {p.stem for p in TEMPLATES.glob("*.json")}, "Expected a bundled client scenario")
    template = loads((TEMPLATES / (name + ".json")).read_bytes())
    template.update(runId=scene["runId"], worldSession=scene["worldSession"])
    require(canonical(template) == raw and valid["sha256"] == summary["sha256"], "Scenario template or digest mismatch")
    require(valid["taskId"] == summary["taskId"] == directory.name and summary["protocol"] == env["protocol"] == "1.0"
            and summary["requestId"] == name and summary["runId"] == scene["runId"]
            and summary["worldSession"] == scene["worldSession"] == env["worldSession"], "Wrong task or world session")
    require(summary["actor"] == scene["actor"]["id"] and summary["actorKind"] == scene["actor"]["kind"]
            and summary["mode"] == env["mode"] == "real_ticks" and env["side"] == "dedicated_server"
            and env["adapters"]["client"] and env["world"] == "MTB_Test", "Unexpected actor or execution environment")
    events = [loads(line) for line in (directory / "events.jsonl").read_bytes().splitlines()]
    warnings = history(events, scene, summary)
    report = {"task": summary["taskId"], "verdict": summary["verdict"], "assertions": summary["assertions"],
              "warnings": warnings}
    checks = [step for step in template["steps"] if step["op"] == "assert.equal"]
    results = summary["results"]
    require(summary["state"] == "FINISHED", "Unexpected terminal state")
    if name == "parallel" and allow_no_overlap and summary["verdict"] == "BLOCKED":
        diff = summary["firstDifference"]
        if diff["code"] == "NO_FRAME_OVERLAP":
            require(diff.get("frameSync") is not None, "Frame windows unavailable in this archive")
        require(summary["assertions"] == summary["completed"] == 0 and not results
                and diff["code"] == "NO_FRAME_OVERLAP" and diff["step"] == "sample" and diff["phase"] == "frames"
                and [event["step"] for event in events if event["type"] == "ERROR"] == ["sample"]
                and not (directory / "visual").exists(), "Expected an overlap refusal")
        report["paired"] = {"code": diff["code"],
                            "frameSync": frame_sync.verify(template["steps"][0], diff["frameSync"])}
        return report, env, summary
    if name == "parallel-empty" or (name == "parallel-race" and allow_desync and summary["verdict"] == "BLOCKED"):
        empty = name == "parallel-empty"
        dual = next(step for step in template["steps"] if step["id"] == "dual")
        previous = template["steps"][:template["steps"].index(dual)]
        require(summary["verdict"] == "BLOCKED" and summary["assertions"] == (0 if empty else 1)
                and summary["completed"] == len(previous) and set(results) == {s["id"] for s in previous}
                and [event["step"] for event in events if event["type"] == "ERROR"] == ["dual"]
                and not (directory / "visual").exists(), "Expected dedicated shared-chest failure")
        if not empty:
            require(results["seed"]["accepted"] is True and results["seeded"]["passed"] is True,
                    "Unconfirmed seed transfer")
        report["paired"] = verify_dual_failure(dual, summary["firstDifference"], empty=empty,
                                               strict=strict, timeline=timeline)
        return report, env, summary
    require(summary["assertions"] == len(checks), "Unexpected assertion count")
    if name in ("reject-actor", "reject-gui"):
        expected = ("wrongIdentity", "PERMISSION_DENIED") if name == "reject-actor" else ("noWindow", "CAPTURE_PRIVATE")
        require(not results and summary["verdict"] == "BLOCKED" and summary["completed"] == 0
                and summary["firstDifference"]["code"] == expected[1]
                and summary["firstDifference"]["step"] == expected[0], "Expected blocked wrong role or GUI")
        require(not (directory / "visual").exists(), "Refusal must not create visual evidence")
        return report, env, summary
    if name == "reject-multiview":
        require(summary["verdict"] == "BLOCKED" and summary["completed"] == 1
                and summary["firstDifference"]["code"] == "CAPTURE_PRIVATE"
                and summary["firstDifference"]["step"] == "privateOnly" and set(results) == {"sample"}
                and not (directory / "visual").exists(), "Expected dual screenshot refusal")
        report["paired"] = verify_dual(template["steps"][0], results["sample"])
        return report, env, summary
    require(summary["firstDifference"] is None and summary["completed"] == len(template["steps"])
            and summary["verdict"] == ("PASS" if checks else "OBSERVED"), "Unexpected scenario outcome")
    for step in checks:
        check = results[step["id"]]
        actual = field(results, step["field"])
        require(check["passed"] is True and check["field"] == step["field"] and
                canonical(actual) == canonical(check["actual"]) == canonical(step["expected"]) == canonical(check["expected"]),
                "Independent assertion mismatch: " + step["field"])
    for step in template["steps"]:
        if not step["op"].startswith("client."):
            continue
        result = results[step["id"]]
        if step["op"] in ("client.parallel", "client.parallelChest"):
            report["paired"] = verify_dual(step, result, strict=strict, timeline=timeline)
            continue
        client, server = result["client"], result["server"]
        require(result["source"] == "network_client" and client["clientTick"] > 0
                and summary["startedTick"] <= server["tick"] <= summary["endedTick"], "Missing two-sided evidence")
        if "at" in step:
            require(server["confirmed"] is True and server["xyz"] == step["at"], "Unconfirmed location")
        if step["op"] == "client.pose":
            report["gl"] = client["gl"]
        if step["op"] == "client.capture":
            report.setdefault("images", {})[step["id"]] = picture(directory, step["id"])
    if name in ("chest", "relogin", "rejoin", "capture"):
        slots = results["window"]["client"]
        require(slots["windowId"] == results["open"]["server"]["windowId"] and slots["slots"][0]["slot"] == 0
                and slots["slots"][0]["count"] == 1, "Unexpected chest contents or window")
    if name == "disconnect":
        intents = [e for e in events if e["type"] == "INTENT" and e["op"] == "fault.disconnect"]
        observed = [e for e in events if e["type"] == "CONFIRMED" and e["op"] == "fault.disconnect"]
        require(len(intents) == len(observed) == 1 and intents[0]["data"]["mode"] == "fault"
                and intents[0]["tick"] <= results["drop"]["server"]["requestedTick"]
                and observed[0]["tick"] == results["drop"]["server"]["tick"], "Wrong intent or logout receipt")
        report["disconnect"] = verify_disconnect(summary)
    if name == "rejoin":
        report["connectionId"] = viewer_identity(results["online"]["server"])
    if name == "capture":
        verify_cameras(results, report["images"])
    if name == "empty-hand":
        verify_hand(results)
        report["handChanged"] = results["choose"]["client"]["changed"]
    if name == "chest":
        require(results["setup"]["kind"] == "server_actor" and not results["setup"]["networked"], "Setup role mismatch")
    if name in ("chest", "capture"):
        diagnostics = []
        for key, before in [("take", [0, 1]), ("deposit", [1, 0])]:
            result = results[key]
            require(result["server"]["before"] == before and result["client"]["before"] == before
                    and result["server"]["windowId"] == slots["windowId"], "Unexpected transfer")
            diagnostics.append(verify_click(result["client"], strict=strict))
        require(diagnostics[0] == diagnostics[1], "Different click schemas in one scenario")
        report["clickDiagnostics"] = all(diagnostics)
        require(results["hotbar"]["client"]["slots"][0]["local"] == 8, "Unexpected hotbar mapping")
    if name in ("renderer", "visual"):
        timing = results["timing"]["client"]
        require(timing["start"]["gl"] == timing["end"]["gl"] == report["gl"] and timing["frames"] == 120
                and 0 < timing["medianMs"] <= timing["p95Ms"] <= timing["maxMs"], "Mixed or missing timing context")
        report["timing"] = {key: timing[key] for key in ["frames", "medianMs", "p95Ms", "maxMs", "fpsLimit", "vsync"]}
        if name == "visual":
            report["pngSha256"] = report["images"]["still"]["sha256"]
    return report, env, summary


def restart_artifacts(lab, env):
    """Only MTB components are inventoried by lab.py. Compare against active mods and the loaded main JAR."""
    server, clients = lab["artifacts"], lab["clientArtifacts"]
    require(isinstance(server, dict) and isinstance(clients, dict)
            and set(clients) == set(lab["clientLogin"]), "Wrong client artifact owners")
    mods = env["mods"]
    require(isinstance(mods, dict), "Missing active server mods")
    loaded = {name: version for name, version in mods.items() if name.startswith("mtb_")}
    loaded["MineTestBridge"] = mods["minetestbridge"]
    expected = {f"{name}-{version}.jar" for name, version in loaded.items()}
    require("mtb_client" in loaded and set(server) == expected
            and all(re.fullmatch(r"[a-zA-Z0-9_]+-[a-zA-Z0-9][a-zA-Z0-9._+-]*\.jar", name)
                    and isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest)
                    for name, digest in server.items()),
            "Server MTB artifacts differ from active mods or contain invalid digests")
    require(server[f"MineTestBridge-{loaded['MineTestBridge']}.jar"] == env["jarSha256"],
            "Running server JAR differs from the lab inventory")
    shared = {f"{name}-{loaded[name]}.jar" for name in ("mtb_client", "mtb_qz", "mtb_gtclient") if name in loaded}
    for artifacts in clients.values():
        require(isinstance(artifacts, dict) and shared <= set(artifacts)
                and all(name.startswith("mtb_") and not name.startswith(("mtb_gt-", "mtb_sample-"))
                        and name in server and server[name] == digest for name, digest in artifacts.items()),
                "Client and server MTB components differ")


def restart_session(lab, env, summary):
    require(lab["instance"] == env["instance"] and lab["profile"] == env["profile"]
            and lab["adapters"] == env["adapters"] and lab["worldSession"] == env["worldSession"]
            and lab["runId"] == summary["runId"], "Lab, server and task identities differ")
    joins = lab["clientLogin"]
    require(summary["actor"] == "viewer" and summary["actorKind"] == "real_client"
            and isinstance(joins, dict) and set(joins) in ({"viewer"}, {"viewer", "viewer2"}),
            "Expected the paired viewer login")
    exits = ["serverExit", "clientExit"]
    if "viewer2" in joins:
        exits.append("peerExit")
    require(lab["matched"] is True and lab["clean"] is True and "error" not in lab
            and lab.get("clientForced", False) is False and ("peerExit" in lab) == ("viewer2" in joins)
            and all(type(lab[key]) is int and lab[key] == 0 for key in exits),
            "Unclean shutdown or missing successful client exit")
    times = [lab["startedMs"], lab["serverReadyMs"]]
    for actor in sorted(joins):
        require(any(role["id"] == actor and "real_client" in role["kinds"] for role in env["actors"]),
                "Joined actor is not a network player in this world")
        attempt = joins[actor]["attempt"]
        require(type(attempt) is int and 1 <= attempt <= 3, "Invalid handshake attempt")
        times.append(joins[actor]["ms"])
    times.extend([lab["loginMs"], summary["startedMs"], summary["startedMs"] + summary["elapsedMs"], lab["endedMs"]])
    require(type(summary["elapsedMs"]) is int and all(type(t) is int and t > 0 for t in times)
            and times == sorted(times),
            "Lab startup, join, scenario and shutdown timestamps disagree")
    tasks = lab["tasks"]
    require(isinstance(tasks, list) and len({task["taskId"] for task in tasks}) == len(tasks)
            and all(task["worldSession"] == lab["worldSession"] and isinstance(task["taskId"], str)
                    and task["taskId"].startswith(lab["runId"] + ".")
                    and task["matched"] is True for task in tasks), "Mixed or duplicate lab tasks")
    target = next((task for task in tasks if task["taskId"] == summary["taskId"]), None)
    fields = ("taskId", "worldSession", "sha256", "state", "verdict", "assertions", "elapsedMs", "firstDifference")
    require(target and target["expected"] == summary["verdict"] == "PASS"
            and canonical([target[k] for k in fields]) == canonical([summary[k] for k in fields]),
            "Lab lacks a matching successful task receipt")
    restart_artifacts(lab, env)
    if summary["requestId"] != "disconnect":
        saved_chest(summary["results"])
    return {"task": summary["taskId"], "worldSession": lab["worldSession"], "startedMs": lab["startedMs"],
            "serverReadyMs": lab["serverReadyMs"], "serverExit": lab["serverExit"],
            "viewerJoinedMs": joins["viewer"]["ms"], "attempt": joins["viewer"]["attempt"],
            "endedMs": lab["endedMs"], "clean": lab["clean"], "clientExit": lab["clientExit"]}


def saved_chest(results):
    opened, window, closed = (results[key] for key in ("open", "window", "close"))
    slot = window["client"]["slots"][0]
    windows = [step[side]["windowId"] for step in (opened, window) for side in ("client", "server")]
    closed_id = closed["server"]["windowId"]
    expected = {"slot": 0, "meta": 0, "player": False, "hasNbt": False, "item": "minecraft:stone", "count": 1}
    require(all(type(w) is int and 0 < w <= 255 for w in windows) and len(set(windows)) == 1
            and type(closed_id) is int and closed_id == 0 and closed["client"]["closed"] is True
            and canonical({k: slot[k] for k in expected}) == canonical(expected), "Wrong window or slot after login")


def verify_restart(rows, paths):
    """Bind the two already-audited tasks to the operator's two final lab receipts."""
    require(len(paths) == 2, "Supply the original and restarted lab.json files")
    sessions, labs, environments, reports = [], [], [], {}
    for case, path in zip(("chest", "relogin"), paths):
        matches = [row for row in rows if row[2]["requestId"] == case]
        require(len(matches) == 1, "Strict restart audit requires exactly one chest and one relogin")
        report, env, summary = matches[0]
        reports[case] = report
        lab = loads(Path(path).read_bytes())
        require("reconnect" not in lab, "Do not mix in-session reconnect and server restart evidence")
        sessions.append(restart_session(lab, env, summary))
        labs.append(lab)
        environments.append(env)
    first, second = labs
    require(first["runId"] != second["runId"] and first["worldSession"] != second["worldSession"]
            and first["endedMs"] < second["startedMs"], "Expected two separate, ordered process runs")
    require(all(environments[0][key] == environments[1][key]
                for key in ("instance", "profile", "world", "seed", "dimension", "packSha256", "adapters")),
            "Different world, pack or adapters across restart")
    require(first["artifacts"] == second["artifacts"] and first["clientArtifacts"] == second["clientArtifacts"],
            "MTB artifact sets changed across restart")
    reports["relogin"]["restart"] = {
        "kind": "server_and_client_restart", "actor": "viewer", "instance": first["instance"],
        "sessions": sessions, "artifacts": first["artifacts"], "clientArtifacts": first["clientArtifacts"]}


def viewer_identity(server):
    label = server["connectionId"]
    require(server["actor"] == "viewer" and server["uuid"] == chest_timeline.UUIDS["viewer"]
            and isinstance(label, str) and str(uuid.UUID(label)) == label and uuid.UUID(label).version == 4,
            "Expected the paired viewer with a synthetic connection label")
    return label


def verify_disconnect(summary):
    before = summary["results"]["online"]
    drop = summary["results"]["drop"]
    client, server = drop["client"], drop["server"]
    label = viewer_identity(server)
    require(label == viewer_identity(before["server"]) and drop["source"] == "network_client"
            and client["authorized"] is True and client["idle"] is True
            and type(client["clientTick"]) is int and client["clientTick"] > before["client"]["clientTick"]
            and type(client["worldTick"]) is int and client["worldTick"] >= 0,
            "Unconfirmed idle client or connection changed")
    requested, confirmed = server["requestedTick"], server["tick"]
    require(type(requested) is int and type(confirmed) is int
            and before["server"]["tick"] < requested < confirmed <= summary["endedTick"]
            and confirmed - requested <= 100 and type(server["onlineCount"]) is int
            and server["onlineCount"] == 0 and server["channelClosed"] is True
            and server["disconnected"] is True and server["confirmed"] is True, "Missing bounded server logout proof")
    return {"connectionId": label, "requestedTick": requested, "confirmedTick": confirmed}


def verify_reconnect(rows, path):
    """Require one continuous server lifetime, exactly one confirmed logout, then a different live connection."""
    lab = loads(Path(path).read_bytes())
    reconnect = lab["reconnect"]
    require(set(lab["clientLogin"]) == {"viewer"} and reconnect["actor"] == "viewer"
            and type(reconnect["clientExit"]) is int and reconnect["clientExit"] == 0
            and reconnect.get("clientForced", False) is False
            and reconnect["artifacts"] == lab["clientArtifacts"]["viewer"], "Wrong reconnect actor, exit or JARs")
    records = {}
    for case in ("chest", "disconnect", "rejoin"):
        matches = [row for row in rows if row[2]["requestId"] == case]
        require(len(matches) == 1, "Supply one chest, disconnect and rejoin run")
        report, env, summary = matches[0]
        restart_session(lab, env, summary)
        require("fault.disconnect" in env["capabilities"] and env["adapters"]["fault"],
                "Missing explicit disconnect capability")
        records[case] = (report, env, summary)
    result, world, joined = records["rejoin"]
    chest, dropped = records["chest"][2], records["disconnect"][2]
    require(all(env[key] == world[key] for _, env, _ in records.values()
                for key in ("seed", "dimension", "world", "packSha256")), "Different world during reconnect")
    order = [task["taskId"] for task in lab["tasks"]]
    positions = [order.index(task["taskId"]) for task in (chest, dropped, joined)]
    require(positions == sorted(positions) and chest["endedTick"] <= dropped["startedTick"]
            and dropped["endedTick"] <= joined["startedTick"], "Incorrect lab task or server tick order")
    second = reconnect["login"]
    times = (chest["startedMs"] + chest["elapsedMs"], dropped["startedMs"],
             dropped["startedMs"] + dropped["elapsedMs"], reconnect["exitedMs"], reconnect["startedMs"],
             second["ms"], reconnect["loginMs"], joined["startedMs"])
    require(type(second["attempt"]) is int and 1 <= second["attempt"] <= 3
            and all(type(t) is int and t > 0 for t in times) and list(times) == sorted(times),
            "Reconnect join, client exit or task timing differs")
    logout = verify_disconnect(dropped)
    old, new = (viewer_identity(task["results"]["online"]["server"]) for task in (chest, joined))
    require(old == logout["connectionId"] and old != new, "Expected the original viewer on a different connection")
    require(reconnect.get("before") == old and reconnect.get("after") == new,
            "Lab connection labels differ from the original viewer and rejoin receipts")
    result["reconnect"] = {"kind": "same_server_new_client", "actor": "viewer", "worldSession": lab["worldSession"],
                           "previousConnectionId": old, "connectionId": new, "offlineTick": logout["confirmedTick"],
                           "firstClientExitMs": reconnect["exitedMs"], "rejoinedMs": second["ms"],
                           "serverClean": lab["clean"], "artifacts": reconnect["artifacts"]}


def audit(paths, *, strict=False, timeline=False, allow_desync=False, restart=None, reconnect=None,
          require_frame_sync=False, allow_no_overlap=False, require_slot_evidence=False):
    require(restart is None or reconnect is None, "Select a single lifecycle check")
    rows = [inspect(path, strict=strict, timeline=timeline, allow_desync=allow_desync,
                    allow_no_overlap=allow_no_overlap) for path in paths]
    for report, env, summary in rows:
        sync = report.get("paired", {}).get("frameSync")
        if require_frame_sync and summary["requestId"] in ("parallel", "parallel-cleanup", "reject-multiview"):
            require(sync is not None, "Missing paired frame barrier")
        if sync is not None:
            require(summary["startedTick"] <= sync["ready"]["dispatchedTick"]
                    < sync["frames"]["completedTick"] <= summary["endedTick"], "Frame sync outside task")
        trace = report.get("paired", {}).get("timeline")
        if require_slot_evidence and summary["requestId"] in ("parallel-chest", "parallel-race", "parallel-empty"):
            require(trace is not None, "Missing paired chest timeline")
            for actor in trace["actors"].values():
                require("worldEnd" in actor and all(
                    not actor[key]["omittedTicks"] and not actor[key]["unavailableTicks"]
                    for key in ("worldEnd", "server")), "Incomplete paired server observations")
                for phase in actor["exchanges"].values():
                    slot = phase["client"].get("slotTrace")
                    require(slot and not slot.get("unavailable") and not slot["omittedChanges"],
                            "Missing or incomplete client slot observations")
        if trace is not None:
            require(summary["startedTick"] <= trace["firstServerTick"] < trace["lastServerTick"] <= summary["endedTick"],
                    "Timeline outside task")
        if summary["requestId"] == "parallel-cleanup":
            require(any(e["instance"] == env["instance"] and e["worldSession"] == env["worldSession"]
                        and s["requestId"] in ("parallel-empty", "parallel-race") and s["verdict"] == "BLOCKED"
                        and s["runId"] == summary["runId"] and s["endedTick"] <= summary["startedTick"]
                        for _, e, s in rows), "Supply the earlier blocked paired run from the same world session")
            report["readbackAfterFailure"] = True
        if summary["requestId"] == "relogin":
            require(any(e["instance"] == env["instance"] and e["worldSession"] != env["worldSession"]
                        and s["requestId"] == "chest" and s["startedMs"] + s["elapsedMs"] < summary["startedMs"]
                        for _, e, s in rows), "Supply the earlier chest run from the same instance and a different session")
            report["earlierChestSession"] = True
    if restart is not None:
        verify_restart(rows, restart)
    if reconnect is not None:
        verify_reconnect(rows, reconnect)
    return [row[0] for row in rows]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-diagnostics", action="store_true", help="Require all three fields for every click")
    parser.add_argument("--require-timeline", action="store_true", help="Require complete paired chest timelines")
    parser.add_argument("--require-slot-evidence", action="store_true",
                        help="Require paired WORLD/SERVER END samples and client inventory listeners")
    parser.add_argument("--require-frame-sync", action="store_true", help="Require paired frame barrier receipts")
    parser.add_argument("--allow-no-overlap", action="store_true", help="Audit parallel overlap refusals as BLOCKED")
    parser.add_argument("--allow-desync", action="store_true", help="Audit blocked dual sync failures as BLOCKED")
    lifecycle = parser.add_mutually_exclusive_group()
    lifecycle.add_argument("--require-restart", nargs=2, type=Path, metavar=("BEFORE_LAB", "AFTER_LAB"),
                           help="Check both lab.json process, join, task and JAR records for chest then relogin")
    lifecycle.add_argument("--require-reconnect", type=Path, metavar="LAB",
                           help="Check one lab.json for chest, disconnect and rejoin on one server")
    parser.add_argument("runs", type=Path, nargs="+", help="One or more completed built-in client run directories")
    try:
        args = parser.parse_args()
        print(json.dumps(audit(args.runs, strict=args.require_diagnostics, timeline=args.require_timeline,
                               require_slot_evidence=args.require_slot_evidence,
                               require_frame_sync=args.require_frame_sync, allow_no_overlap=args.allow_no_overlap,
                               allow_desync=args.allow_desync, restart=args.require_restart,
                               reconnect=args.require_reconnect), indent=2))
    except (OSError, ValueError, TypeError, IndexError, KeyError, BridgeError) as error:
        sys.exit(f"Client evidence mismatch: {error}")
