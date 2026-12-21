"""Verify an archived observation against its journal, then describe its shape without values."""

from __future__ import annotations

import re
from itertools import islice

from .protocol import BridgeError, _actions, canonical, integer, validate

MAX_STEPS = 32
_KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_:-]{0,95}")
_INDEX = re.compile(r"0|[1-9][0-9]{0,7}")


def _check(ok, message):
    if not ok:
        raise BridgeError("INVALID_OBSERVATION", message)


def verify_observation(store, summary, scene):
    """The bridge has already verified the scenario bytes, request identity and world session."""
    steps = scene["steps"]
    if (summary["state"] != "FINISHED" or summary["verdict"] != "OBSERVED"
            or not integer(summary.get("assertions"), 0, 0) or summary.get("firstDifference") is not None
            or any(_actions()[s["op"]]["mode"] != "observe" or s.get("load") for s in steps)):
        raise BridgeError("NOT_OBSERVATION", "expected a settled OBSERVED task with only non-loading reads")
    if len(steps) > MAX_STEPS:
        raise BridgeError("BUDGET_EXCEEDED", "explore accepts at most 32 source steps")
    task = summary["taskId"]
    evidence = summary.get("evidence")
    _check(isinstance(evidence, list) and all(f in evidence for f in
           ("scenario.json", "environment.json", "events.jsonl")), "incomplete observation evidence")
    _check(summary.get("mode") == "real_ticks" and summary.get("actor") == scene["actor"]["id"]
           and summary.get("actorKind") == scene["actor"]["kind"], "observation identity mismatch")
    results = summary.get("results")
    _check(integer(summary.get("completed"), len(steps), len(steps)) and isinstance(results, dict)
           and set(results) == {s["id"] for s in steps} and all(isinstance(v, dict) for v in results.values()),
           "incomplete step results")
    env = store.report(task, "environment.json")
    _check(env.get("worldSession") == scene["worldSession"] and env.get("mode") == "real_ticks"
           and env.get("side") == "dedicated_server" and isinstance(env.get("actors"), list)
           and isinstance(env.get("bounds"), dict) and isinstance(env.get("limits"), dict),
           "observation environment mismatch")
    validate(scene, env, strict_capabilities=True)
    actors = {a["id"]: a["kind"] for a in [scene["actor"], *scene.get("actors", [])]}
    rows = enumerate(store.journal(task, terminal=True), 1)

    def event(*types, step=None):
        seq, (row, _) = next(rows, (None, ({}, 0)))
        _check(row.get("seq") == seq and row.get("type") in types
               and row.get("runId") == scene["runId"] and row.get("requestId") == scene["requestId"]
               and isinstance(row.get("data"), dict), "missing or inconsistent observation event")
        if step is None:
            _check("step" not in row and "op" not in row, "unexpected step in task event")
        else:
            actor = step.get("actor", scene["actor"]["id"])
            _check(row.get("step") == step["id"] and row.get("op") == step["op"]
                   and row.get("actor") == actor and row.get("actorKind") == actors[actor],
                   "step event identity mismatch")
        return row

    _check(event("RECEIVED")["data"].get("sha256") == summary["sha256"], "request receipt mismatch")
    for step in steps:
        intent = event("INTENT", step=step)["data"]
        _check(intent.get("mode") == "observe" and canonical(intent.get("at")) == canonical(step.get("at")),
               "unexpected observation intent")
        while (row := event("PROGRESS", "CONFIRMED", step=step))["type"] == "PROGRESS":
            pass
        _check(canonical(row["data"]) == canonical(results[step["id"]]), "confirmation differs from summary")
    end = event("FINISHED")["data"]
    _check(end.get("verdict") == "OBSERVED" and end.get("firstDifference") is None
           and next(rows, None) is None, "invalid observation completion")
    return env


def _parts(value):
    if isinstance(value, dict):
        return value.items()
    return ((str(i), v) for i, v in enumerate(value))


def describe(step, result):
    """Sample bounded paths. Never publish arbitrary text values, command strings or NBT payloads."""
    fields = {}
    item = {"step": step["id"], "op": step["op"], "fields": fields}
    types = {str: "string", bool: "boolean", int: "integer", float: "number", type(None): "null",
             list: "array", dict: "object"}

    def visit(path, obj, depth=0):
        count = 3 if isinstance(obj, list) else 48
        if len(obj) > count:
            item["truncated"] = True
        for key, child in islice(_parts(obj), count):
            field = f"{path}.{key}"
            if not _KEY.fullmatch(key) or len(field) > 256:
                item["truncated"] = True
                continue
            if len(fields) >= 48 or depth >= 8:
                item["truncated"] = True
                break
            fields[field] = types[type(child)]
            if isinstance(child, (list, dict)):
                visit(field, child, depth + 1)

    visit(step["id"], result)
    return item


def has_field(results, field):
    """Require a concrete, previously observed path. Mirror the core's decimal array index rules."""
    if not isinstance(field, str) or len(field) > 256 or "." not in field:
        return False
    value = results
    for key in field.split("."):
        if not _KEY.fullmatch(key):
            return False
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and _INDEX.fullmatch(key) and int(key) < len(value):
            value = value[int(key)]
        else:
            return False
    return True
