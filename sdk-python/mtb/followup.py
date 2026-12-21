"""Compile a reviewed selection of observation queries. No queue or game access."""

from __future__ import annotations

import math
import re
import uuid
from copy import deepcopy
from decimal import Decimal

from .explore import catalog_page, check_page, read_actor
from .observation import MAX_STEPS, describe, has_field
from .protocol import (
    MAX_LIMITS, PROTOCOL, BridgeError, _actions, _tree, canonical, digest, integer, position, valid_id, validate,
)

MAX_BLOCKS = 32768
MAX_PLAN_BYTES = 192 * 1024
_POINT_READS = {"world.get", "world.chunk", "observe.machine", "observe.series", "observe.tile"}
_REGISTRIES = {"mods", "blocks", "items", "recipes", "fields"}
_FIELD = re.compile(r"[a-z][a-z0-9_]{0,31}:[a-z][a-z0-9_.-]{0,63}")


def _check(ok, message):
    if not ok:
        raise BridgeError("INVALID_OBSERVATION", message)


def _known_field(field, schema):
    return (_FIELD.fullmatch(field) and isinstance(schema, dict) and schema.get("side") == "server"
            and schema.get("type") in ("boolean", "number", "string"))


def _series(step, result):
    """Reconcile the archived column order, tick window and change counts before offering a repeat."""
    names, count = step["fields"], step["ticks"]
    first, columns, rows = result.get("firstTick"), result.get("columns"), result.get("samples")
    _check(result.get("fields") == names and integer(first, 0, 2**63 - count)
           and integer(result.get("lastTick"), first + count - 1, first + count - 1)
           and all(integer(result.get(k), count, count) for k in ("count", "requested"))
           and isinstance(columns, list) and len(columns) == len(names)
           and isinstance(rows, list) and len(rows) == count, "series columns or tick range mismatch")
    for field, column in zip(names, columns):
        _check(_known_field(field, column), "invalid series column")
    previous, changes, size = None, [0] * len(names), 0
    for i, row in enumerate(rows):
        _check(isinstance(row, dict) and integer(row.get("tick"), first + i, first + i)
               and isinstance(row.get("values"), list) and len(row["values"]) == len(names),
               "missing or incomplete series row")
        size += len(canonical(row))
        _check(size <= 256 * 1024, "series rows exceed 256 KiB")
        values = []
        for column, value in zip(columns, row["values"]):
            kind = column["type"]
            _check((kind == "boolean" and type(value) is bool)
                   or (kind == "number" and type(value) in (int, float))
                   or (kind == "string" and isinstance(value, str) and len(value.encode("utf-16-le")) <= 2048),
                   "series value differs from its declared type")
            values.append(Decimal(str(value)) if kind == "number" else value)
        if previous is not None:
            for index, value in enumerate(values):
                changes[index] += value != previous[index]
        previous = values
    _check(canonical(result.get("changes")) == canonical(changes), "series change counts differ from samples")


def _bounded(plan):
    """Preserve executable steps, selections and provenance. Trim only optional shape samples."""
    _tree(plan)
    if len(canonical(plan)) > MAX_PLAN_BYTES:
        for item in plan["observations"]:
            item["fields"] = dict(list(item["fields"].items())[:8])
            if "keys" in item:
                item["keys"] = item["keys"][:4]
            item["truncated"] = True
        if len(canonical(plan)) > MAX_PLAN_BYTES:
            raise BridgeError("BUDGET_EXCEEDED", "plan exceeds 192 KiB, use a smaller source or page")
    return plan


def _registry(step, result, item, spec):
    """Only the local catalog can opt a registry into automatic paging."""
    meta = spec.get("explore", {})
    kind, op = step["kind"], step["op"]
    native = op == "discover"
    if kind not in (_REGISTRIES if native else meta.get("kinds", ())):
        return False, None
    offset, limit = step.get("offset", 0), result.get("limit")
    maximum = 2**31 - 1 if native else meta["maxOffset"]
    _check(integer(limit, 1, 100 if native else meta["maxLimit"]) and limit == step.get("limit", limit)
           and integer(result.get("offset"), offset, offset) and result.get("kind") == kind
           and offset <= maximum, "registry page differs from request")
    check_page(step.get("namespace"), offset, limit)
    if native:
        _check(result.get("namespace") == step.get("namespace", ""), "registry namespace mismatch")
    else:
        _check(len(step.get("namespace", "")) <= meta["maxNamespace"], "unsupported adapter filter")
    rows = result.get("items")
    _check(isinstance(rows, list) and len(rows) <= limit and all(isinstance(row, dict) for row in rows),
           "invalid registry rows")
    keys = [row.get("key", row.get("name")) for row in rows[:16]]
    item.update(kind=kind, records=len(rows), offset=offset,
                keys=[key for key in keys if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_./:-]{1,128}", key)])
    if result.get("nextOffset") is None:
        return True, None
    # Derive the new cursor. Never use free-form game data as an operation or argument.
    cursor = offset + len(rows)
    _check(rows and integer(result["nextOffset"], cursor, cursor), "invalid registry continuation")
    if cursor > maximum:
        item["nextUnavailable"] = "FILTER_OUT_OF_RANGE"
        return True, None
    item["nextOffset"] = cursor
    return True, cursor


def _points(step, result):
    """Derive coordinates from the request and verify the server's Y/Z/X evidence."""
    op = step["op"]
    if op in _POINT_READS:
        _check(position(result.get("xyz")) and result["xyz"] == step["at"], "unexpected point location")
        machine = op in ("observe.machine", "observe.series")
        if op == "observe.series":
            _series(step, result)
        elif machine:
            _check(result.get("field") == step["field"] and "value" in result, "machine field mismatch")
        else:
            _check(type(result.get("loaded")) is bool and (op == "world.chunk" or result["loaded"]),
                   "invalid point availability")
        tile = op != "world.chunk" and result.get("tile") is True and result.get("valid", True) is True
        yield 0, step["at"], machine or result["loaded"], machine or tile
    elif op == "world.scan":
        origin, size, cells = step["at"], step["size"], result.get("cells")
        volume = math.prod(size)
        if volume > MAX_BLOCKS:
            raise BridgeError("BUDGET_EXCEEDED", "scan exceeds 32768 cells")
        _check(result.get("order") == "YZX" and position(result.get("origin")) and result["origin"] == origin
               and position(result.get("size")) and result["size"] == size and isinstance(cells, list)
               and len(cells) == volume and integer(result.get("volume"), volume, volume), "invalid scan extent")
        unloaded = 0
        for i, row in enumerate(cells):
            xyz = [origin[0] + i % size[0], origin[1] + i // size[0] // size[2],
                   origin[2] + i // size[0] % size[2]]
            _check(isinstance(row, dict) and position(row.get("xyz")) and row["xyz"] == xyz
                   and type(row.get("loaded")) is bool, "invalid scan cell")
            if not row["loaded"]:
                _check(not ({"block", "meta", "tile"} & row.keys()), "unloaded cell has block data")
            unloaded += not row["loaded"]
            yield i, xyz, row["loaded"], row.get("tile") is True
        _check(integer(result.get("unloaded"), unloaded, unloaded) and result.get("complete") is (unloaded == 0),
               "inconsistent scan availability")


def _expectations(data, results):
    if data is None:
        return []
    if (not isinstance(data, dict) or set(data) != {"source", "checks"}
            or not valid_id(data["source"]) or len(data["source"]) > 40
            or not isinstance(data["checks"], dict) or not data["checks"]):
        raise BridgeError("INVALID_EXPECTATIONS", "give an external source ID and a non-empty checks object")
    checks = data["checks"]
    _tree(checks)
    if len(checks) > 16 or len(canonical(data)) > 16384:
        raise BridgeError("BUDGET_EXCEEDED", "at most 16 external expectations and 16 KiB")
    steps = []
    for i, (field, expected) in enumerate(sorted(checks.items()), 1):
        if not has_field(results, field):
            raise BridgeError("INVALID_REFERENCE", "expected an observed field path", field=str(field)[:256])
        steps.append({"id": f"external-{data['source']}-{i}", "op": "assert.equal",
                      "field": field, "expected": expected})
    return steps


def _compile(status, actor, steps):
    if len(steps) > MAX_STEPS:
        raise BridgeError("BUDGET_EXCEEDED", "at most 32 steps including external assertions")
    blocks, ticks, chunks, required = 0, 0, set(), set()
    for step in steps:
        op = step["op"]
        required.add(op)
        if op == "observe.machine":
            required.add(step["field"])
        if op == "observe.series":
            required.update(step["fields"])
            ticks += step["ticks"]
            blocks += len(step["fields"]) * step["ticks"]
        elif op != "assert.equal":
            ticks += 1
        if "at" not in step:
            continue
        size = step.get("size", [1, 1, 1])
        if op not in ("world.chunk", "observe.series"):
            blocks += math.prod(size)
        if blocks > MAX_BLOCKS:
            raise BridgeError("BUDGET_EXCEEDED", "split the selection into at most 32768 positions")
        x, _, z = step["at"]
        for cx in range(x // 16, (x + size[0] - 1) // 16 + 1):
            for cz in range(z // 16, (z + size[2] - 1) // 16 + 1):
                chunks.add((cx, cz))
    policy = status.get("limits")
    if not isinstance(policy, dict) or not all(integer(policy.get(k), 1, v) for k, v in MAX_LIMITS.items()):
        raise BridgeError("INVALID_STATUS", "expected a complete target budget")
    limits = {"ticks": min(1200, policy["ticks"]), "seconds": min(90, policy["seconds"]),
              "maxBlocks": max(1, blocks), "maxChunks": max(1, len(chunks))}
    if limits["ticks"] <= ticks:
        raise BridgeError("BUDGET_EXCEEDED", "insufficient ticks for observation steps")
    request = {"protocol": PROTOCOL, "worldSession": status["worldSession"], "runId": "explore",
               "requestId": uuid.uuid4().hex, "actor": {"id": actor, "kind": "server_actor"},
               "requires": sorted(required), "limits": limits, "steps": deepcopy(steps)}
    validate(request, status, strict_capabilities=True)
    return request


def followup(status, summary, scene, *, archived, at, offset, limit, follow, expectations):
    check_page(None, offset, limit)
    if at is not None and not position(at):
        raise BridgeError("INVALID_ARGUMENT", "expected an observed XYZ point")
    plan = catalog_page(status, offset, limit)
    bounds = status.get("bounds")
    if (not isinstance(status.get("actors"), list) or not isinstance(bounds, dict)
            or not all(position(bounds.get(k)) for k in ("min", "max"))):
        raise BridgeError("INVALID_STATUS", "expected target actors and bounds")
    try:
        reader = read_actor(status)
    except BridgeError as exc:
        if exc.code != "UNSUPPORTED":
            raise
        reader = None
        plan["unavailable"].append({"kind": "server_actor", "code": "UNSUPPORTED"})
    results = summary["results"]
    assertions = _expectations(expectations, results)
    needed = {step["field"].split(".", 1)[0] for step in assertions}
    plan.update(source={"taskId": summary["taskId"], "worldSession": scene["worldSession"],
                        "sha256": summary["sha256"], "resultsSha256": digest(canonical(results)),
                        "verdict": "OBSERVED", "actor": scene["actor"]},
                target="archive" if archived else "live", readOnly=True, automaticSubmission=False,
                observationOnly=not assertions, observations=[], scenario=None)
    if assertions:
        plan["expectations"] = {"origin": "external", "source": expectations["source"],
                                "sha256": digest(canonical(expectations)), "independence": "caller_declared"}
    caps, catalog, schemas = set(status["capabilities"]), _actions(), status.get("machineFields", {})
    for capability in sorted(set(scene.get("requires", [])) - caps):
        plan["unavailable"].append({"capability": capability, "code": "UNSUPPORTED"})
    options, default = {}, []
    ids = set(results)

    def offer(key, op, **args):
        if reader is None:
            return
        if op not in caps or catalog.get(op, {}).get("mode") != "observe":
            plan["unavailable"].append({"choice": key, "op": op, "code": "UNSUPPORTED"})
            return
        names = [args["field"]] if op == "observe.machine" else args.get("fields", [])
        for field in names:
            if field not in caps or not _known_field(field, schemas.get(field)):
                code = "UNSUPPORTED" if field not in caps else "INVALID_DESCRIPTION"
                plan["unavailable"].append({"choice": key, "field": field, "code": code})
                return
        if "id" not in args:
            number = 1
            prefix = key.split(":")[0]
            while f"{prefix}-{number}" in ids:
                number += 1
            args["id"] = f"{prefix}-{number}"
            ids.add(args["id"])
        options[key] = {"op": op, **args}

    focus = None
    rank = -1
    for step in scene["steps"]:
        name, op = step["id"], step["op"]
        result = results[name]
        item = describe(step, result)
        plan["observations"].append(item)
        cursor = None
        reusable = op in _POINT_READS or op in ("world.scan", "world.clearance")
        if op == "discover" or op.endswith(".discover") and "kind" in step and catalog[op].get("explore"):
            reusable, cursor = _registry(step, result, item, catalog[op])
            if op == "discover" and step["kind"] == "fields":
                for row in result["items"]:
                    field = row.get("key")
                    if isinstance(field, str) and _FIELD.fullmatch(field) and field not in caps:
                        plan["unavailable"].append({"field": field, "code": "UNSUPPORTED"})
        if not reusable:
            plan["unavailable"].append({"step": name, "op": op, "code": "MANUAL_ONLY"})
            continue
        if op == "world.scan":
            item.update(volume=result.get("volume"), unloaded=result.get("unloaded"))
        for index, xyz, loaded, tile in _points(step, result):
            priority = 2 if loaded and tile else int(loaded)
            if priority > rank and (at is None or at == xyz):
                rank = priority
                focus = {"step": name, "index": index, "xyz": xyz, "loaded": loaded, "tile": loaded and tile}
        key = f"repeat:{name}"
        if op == "observe.series":
            item.update(columns=step["fields"], ticks=step["ticks"])
            if any(_known_field(f, schemas.get(f)) and schemas[f] != col
                   for f, col in zip(step["fields"], result["columns"])):
                plan["unavailable"].append({"choice": key, "op": op, "code": "DESCRIPTION_CHANGED"})
                continue
        offer(key, **step)
        if key in options and (not assertions or name in needed):
            default.append(key)
        if cursor is not None:
            offer(f"next:{name}", **{k: v for k, v in step.items() if k not in ("id", "offset")}, offset=cursor)
    if at is not None and focus is None:
        raise BridgeError("INVALID_REFERENCE", "coordinate was not in a verified point or scan", xyz=at)
    plan["focus"] = focus
    if focus:
        suffix, xyz = f"{focus['step']}:{focus['index']}", focus["xyz"]
        if not all(lo <= n <= hi for lo, n, hi in zip(bounds["min"], xyz, bounds["max"])):
            plan["unavailable"].append({"xyz": xyz, "code": "OUT_OF_BOUNDS"})
        elif not focus["loaded"]:
            plan["unavailable"].append({"xyz": xyz, "code": "NOT_LOADED"})
            offer("chunk:" + suffix, "world.chunk", at=xyz)
        else:
            offer("get:" + suffix, "world.get", at=xyz)
            if focus["tile"]:
                offer("tile:" + suffix, "observe.tile", at=xyz)
                for field in plan["machineFields"]:
                    offer(f"machine:{suffix}:{field}", "observe.machine", at=xyz, field=field)
                    offer(f"series:{suffix}:{field}", "observe.series", at=xyz, fields=[field], ticks=8)
                for op, spec in sorted(catalog.items()):
                    meta = spec.get("explore")
                    if (spec.get("mode") == "observe" and isinstance(meta, dict) and meta.get("tile") is True
                            and spec.get("required") == {"at": "pos"}):
                        offer(f"adapter:{suffix}:{op}", op, at=xyz)
    plan["choices"] = options
    if follow is not None and (not isinstance(follow, list) or not follow or len(follow) > MAX_STEPS
                               or any(not isinstance(key, str) or key not in options for key in follow)
                               or len(follow) != len(set(follow))):
        raise BridgeError("INVALID_REFERENCE", "choose 1..32 distinct keys from the current choices")
    selected = default if follow is None else follow
    if any(f"repeat:{name}" not in selected for name in needed):
        raise BridgeError("INVALID_REFERENCE", "each assertion requires the corresponding original read")
    plan["selected"] = selected
    if selected:
        if assertions and "assert.equal" not in caps:
            raise BridgeError("UNSUPPORTED", "assertions unavailable", missingCapabilities=["assert.equal"])
        plan["scenario"] = _compile(status, reader, [options[k] for k in selected] + assertions)
    return _bounded(plan)
