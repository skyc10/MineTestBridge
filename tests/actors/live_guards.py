"""Expected refusals on a fresh isolated flat world. Validation alone never submits tasks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"sdk-python"))
from mtb import Bridge, scenario, validate


def cases(session: str, run_id: str):
    def make(name, steps, **kwargs):
        # The final wait must be excluded from a verified failure prefix.
        return scenario(session, run_id, name, [*steps, {"op": "wait.ticks", "id": "unused", "ticks": 1}],
                        limits={"ticks": 400, "seconds": 45, "maxBlocks": 64, "maxChunks": 1}, **kwargs)

    def box(x: int, step="box", **kwargs):
        return {"op": "fixture.box", "id": step, "at": [x, 80, 520], "item": "minecraft:stone",
                "count": 1, **kwargs}

    yield make("declared", [
        {"op": "player.state", "id": "state"},
        {"op": "inventory.inspect", "id": "stop", "target": "observer"},
    ], actor_id="observer"), "ACTOR_NOT_CREATED", None

    yield make("reconnect", [
        {"op": "player.teleport", "id": "stand", "at": [664, 80, 520]},
        {"op": "fixture.give", "id": "supply", "item": "minecraft:stone", "count": 1},
        {"op": "player.disconnect", "id": "leave"},
        {"op": "fault.obstruct", "id": "wall", "at": [664, 80, 520], "block": "minecraft:stone"},
        {"op": "player.reconnect", "id": "stop"},
    ]), "COLLISION", [664, 80, 520]

    # The anchor fits, but checking its east neighbour would require a second chunk.
    yield make("boundary", [box(687, "stop")]), "BUDGET_EXCEEDED", [688, 80, 520]

    yield make("reach", [
        box(696),
        {"op": "player.teleport", "id": "stand", "at": [696, 80, 526]},
        {"op": "player.transfer", "id": "stop", "from": "alice", "to": "box.box",
         "item": "minecraft:stone", "count": 1},
    ]), "OUT_OF_REACH", [696, 80, 520]

    yield make("double", [
        box(712), box(713, "stop", actor="bob"),
    ], actors=[{"id": "bob", "kind": "server_actor"}]), "DOUBLE_CHEST", [713, 80, 520]

    yield make("unloaded", [
        {"op": "world.load", "id": "load", "at": [728, 80, 520]},
        {"op": "world.unload", "id": "release", "at": [728, 80, 520]},
        {"op": "fixture.attachBox", "id": "stop", "at": [728, 80, 520]},
    ]), "CHUNK_UNLOADED", [728, 80, 520]

    yield make("move", [
        {"op": "player.teleport", "id": "stand", "at": [744, 80, 520]},
        {"op": "fault.obstruct", "id": "wall", "at": [745, 80, 520], "block": "minecraft:stone"},
        {"op": "player.move", "id": "stop", "at": [745, 80, 520]},
    ]), "COLLISION", [745, 80, 520]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def verify(bridge, scene, code, xyz):
    ticket = bridge.run(scene, strict_capabilities=True)
    task = ticket["taskId"]
    summary = bridge.wait(task, timeout=60)
    diff = summary.get("firstDifference") or {}
    check((summary["state"], summary["verdict"]) == ("FINISHED", "BLOCKED"), (task, summary["verdict"]))
    check((diff.get("step"), diff.get("code"), diff.get("xyz")) == ("stop", code, xyz), (task, diff))
    check(bridge.reproduction(task).metadata["omittedSteps"] == 1, (task, "incorrect failure prefix"))
    evidence = diff.get("evidence", {})
    name = scene["requestId"]
    if name == "declared":
        state = summary["results"]["state"]
        check(state["lifecycle"] == "declared" and state["connected"] is False
              and state["inventoryAvailable"] is False and "slots" not in state, (task, state))
    elif name == "reconnect":
        check(summary["results"]["leave"]["before"]["slots"][0]["count"] == 1, task)
        check(evidence["before"]["lifecycle"] == evidence["after"]["lifecycle"] == "disconnected"
              and evidence["after"]["inventoryAvailable"] is False, (task, evidence))
    elif name == "reach":
        check(evidence["before"] == evidence["after"] and evidence["transaction"]["receipts"] == [],
              (task, "remote click changed inventory or submitted a transaction"))
    elif name == "move":
        check(evidence["before"]["xyz"] == evidence["after"]["xyz"] == [744, 80, 520], task)
    elif name in ("boundary", "double"):
        check(evidence["before"] == evidence["after"] and "xyz" not in evidence["after"], task)
    elif name == "unloaded":
        check(summary["results"]["release"]["loaded"] is False, task)
    return {"taskId": task, "verdict": summary["verdict"], "code": code, "xyz": xyz}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submit", type=Path, metavar="MTB_ROOT",
                        help="Submit the seven probes to this isolated writable instance")
    parser.add_argument("--run-id", default="actor-guards")
    args = parser.parse_args()
    if args.submit is None:
        checks = [validate(scene)["taskId"] for scene, _, _ in cases("qa-session-01", args.run_id)]
        print(json.dumps({"submitted": False, "validated": checks}))
        return
    bridge = Bridge(args.submit)
    status = bridge.status()
    check(status["ready"] and status["writes"] and status["world"] == "MTB_Test", "No live isolated instance")
    for test in cases(status["worldSession"], args.run_id):
        print(json.dumps(verify(bridge, *test)), flush=True)


if __name__ == "__main__":
    main()
