"""Turn verified registry pages into bounded, unsubmitted observation scenarios."""

from __future__ import annotations

import re

from .bridge import Bridge, _io
from .explore import read_actor
from .followup import MAX_PLAN_BYTES, _compile, _registry
from .observation import verify_observation
from .protocol import RESOURCE, BridgeError, _actions, canonical, digest, integer

MAX_SCENARIOS = 6
MAX_NAMES = 64
_NAMESPACE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
_MAP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,255}")


def _require(ok, message):
    if not ok:
        raise BridgeError("INVALID_OBSERVATION", message)


def _inventory(scene, results):
    """Use only the two known page formats. No operation, path or expression comes from a row."""
    namespaces, maps, pages, unavailable = {}, {}, [], []
    for step in scene["steps"]:
        op, name, kind = step["op"], step["id"], step.get("kind")
        if not ((op == "discover" and kind in ("mods", "blocks", "items", "recipes"))
                or (op == "gt.discover" and kind in ("maps", "machines"))):
            unavailable.append({"step": name, "code": "NOT_INDEXED"})
            continue
        result = results[name]
        native = op == "discover"
        known, cursor = _registry(step, result, {}, _actions()[op])
        _require(known and result.get("source") == ("server_registry" if native else "gregtech.registry"),
                 "unknown registry page")
        rows = result["items"]
        offset = step.get("offset", 0)
        scope = step.get("namespace")
        page = {"step": name, "op": op, "kind": kind, "records": len(rows), "offset": offset,
                "nextOffset": cursor, "ignoredRows": 0}
        if native:
            total, dropped = result.get("total"), result.get("unavailable", 0)
            _require(integer(total, 0) and integer(dropped, 0)
                     and len(rows) <= max(0, total - offset)
                     and (offset + len(rows) < total) == (cursor is not None),
                     "inconsistent registry totals")
            page.update(total=total, unavailable=dropped)
        else:
            _require(result.get("hasMore") is (result.get("nextOffset") is not None), "invalid GT continuation")
            if result["hasMore"] and cursor is None:
                unavailable.append({"step": name, "code": "FILTER_OUT_OF_RANGE"})
        pages.append(page)
        for i, row in enumerate(rows):
            ref = {"step": name, "index": i}
            if kind == "maps":
                key = row.get("ownerMod")
                label = row.get("name")
                _require(not scope or scope == key, "map outside source filter")
                if isinstance(label, str) and _MAP.fullmatch(label):
                    maps.setdefault(label, ref)
                else:
                    page["ignoredRows"] += 1
                    continue
                if key is None and scope is None:
                    continue
            else:
                key = row.get("block" if kind == "machines" else "key")
                if kind != "mods":
                    key = key.split(":", 1)[0] if isinstance(key, str) and RESOURCE.fullmatch(key) else None
            if not isinstance(key, str) or not _NAMESPACE.fullmatch(key):
                page["ignoredRows"] += 1
                continue
            _require(not scope or scope == key, "registry row outside source filter")
            namespaces.setdefault(key, ref)
    if not pages:
        unavailable.append({"code": "NO_REGISTRY_PAGE"})
    return namespaces, maps, pages, unavailable


def _selection(values, index):
    if values is None:
        return []
    if (not isinstance(values, list) or not values or len(values) > MAX_SCENARIOS
            or any(not isinstance(x, str) or x not in index for x in values) or len(values) != len(set(values))):
        raise BridgeError("INVALID_REFERENCE", "select distinct names from the verified registry pages")
    return values


@_io
def discovery_plan(bridge: Bridge, source_task: str, *, namespaces: list[str] | None = None,
                   maps: list[str] | None = None, limit: int = 8, archived: bool = False) -> dict:
    """Plan at most six probes. GT recipe maps require explicit reviewed names. Never enqueue."""
    if type(archived) is not bool or not integer(limit, 1, 8):
        raise BridgeError("INVALID_ARGUMENT", "expected boolean archived and page limit 1..8")
    summary = bridge.report(source_task)
    scene = bridge._recording(source_task, summary)
    origin = verify_observation(bridge._store, summary, scene)
    ns, tables, pages, missing = _inventory(scene, summary["results"])
    selected = _selection(namespaces, ns)
    recipes = _selection(maps, tables)
    if namespaces is None and maps is None:
        selected = sorted(ns)[:MAX_SCENARIOS]
        if len(ns) > len(selected):
            missing.append({"code": "SCENARIO_LIMIT", "deferred": len(ns) - len(selected)})
    if len(selected) + len(recipes) > MAX_SCENARIOS:
        raise BridgeError("BUDGET_EXCEEDED", "at most six namespaces and maps combined")
    status = origin if archived else bridge._active()
    caps = status.get("capabilities")
    if (not isinstance(caps, list) or not all(isinstance(k, str) for k in caps)
            or not isinstance(status.get("actors"), list)):
        raise BridgeError("INVALID_STATUS", "expected target capabilities and actors")
    try:
        actor = read_actor(status)
    except BridgeError as exc:
        if exc.code != "UNSUPPORTED":
            raise
        actor = None
        missing.append({"kind": "server_actor", "code": exc.code})

    def enabled(op):
        if op not in caps:
            missing.append({"op": op, "code": "UNSUPPORTED"})
        elif _actions().get(op, {}).get("mode") != "observe":
            missing.append({"op": op, "code": "NOT_READ_ONLY"})
        else:
            return True
        return False

    native = bool(selected) and enabled("discover")
    gt = bool(selected or recipes) and enabled("gt.discover")
    gt_meta = _actions().get("gt.discover", {}).get("explore", {})
    scenarios = []

    def add(target, ref, steps):
        if actor is not None and steps:
            request = _compile(status, actor, steps)
            scenarios.append({**target, "origin": ref, "scenario": request, "sha256": digest(canonical(request))})

    for key in selected:
        steps = []
        if native:
            for kind in ("blocks", "items", "recipes"):
                steps.append({"id": kind, "op": "discover", "kind": kind, "namespace": key, "limit": limit})
        if gt:
            if len(key) > gt_meta.get("maxNamespace", 0):
                missing.append({"namespace": key, "op": "gt.discover", "code": "FILTER_OUT_OF_RANGE"})
            else:
                for kind in ("machines", "maps"):
                    if kind in gt_meta.get("kinds", ()):
                        steps.append({"id": kind, "op": "gt.discover", "kind": kind, "namespace": key,
                                      "limit": min(limit, gt_meta["maxLimit"])})
        add({"namespace": key}, ns[key], steps)
    # A GT map's owner may differ from the registry namespace of its outputs.
    if gt:
        for name in recipes:
            add({"map": name}, tables[name], [{"id": "recipes", "op": "gt.discover", "kind": "recipes",
                                               "map": name, "limit": limit}])
    count = sum(len(item["scenario"]["steps"]) for item in scenarios)
    plan = {"format": "mtb-discovery-plan-v1", "observationOnly": True, "automaticSubmission": False,
            "target": "archive" if archived else "live", "worldSession": status["worldSession"],
            "source": {"taskId": source_task, "worldSession": scene["worldSession"], "verdict": "OBSERVED",
                       "sha256": summary["sha256"], "resultsSha256": digest(canonical(summary["results"]))},
            "pages": pages, "namespaceCount": len(ns), "namespaces": sorted(ns)[:MAX_NAMES],
            "mapCount": len(tables), "maps": sorted(tables)[:MAX_NAMES], "unavailable": missing,
            "budget": {"scenarios": len(scenarios), "steps": count, "maxReturnedRows": count * limit},
            "scenarios": scenarios}
    if len(canonical(plan)) > MAX_PLAN_BYTES:
        raise BridgeError("BUDGET_EXCEEDED", "plan exceeds 192 KiB")
    return plan
