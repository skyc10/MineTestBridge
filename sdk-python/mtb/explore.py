"""Build observation requests from the live capability set and the local, pinned catalog."""

from __future__ import annotations

import re
from copy import deepcopy

from .protocol import BridgeError, _actions, integer, position, valid_id


def check_page(namespace, offset, limit):
    if not integer(offset, 0) or not integer(limit, 1, 100):
        raise BridgeError("INVALID_ARGUMENT", "expected offset >= 0 and limit in [1, 100]")
    if namespace is not None and (not isinstance(namespace, str)
                                  or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", namespace)):
        raise BridgeError("INVALID_ARGUMENT", "invalid namespace")


def read_actor(status: dict) -> str:
    """Prefer a read-only server identity, never an attached human or networking client."""
    roster = status.get("actors")
    if roster is None:
        return "alice"
    if not isinstance(roster, list) or not all(isinstance(actor, dict) for actor in roster):
        raise BridgeError("INVALID_STATUS", "invalid actor policy")
    choices = [role for role in roster if valid_id(role.get("id")) and isinstance(role.get("kinds"), list)
               and "server_actor" in role["kinds"]]
    if not choices:
        raise BridgeError("UNSUPPORTED", "no server_actor for local observations")
    return min(choices, key=lambda a: (bool(a.get("write")), a["id"] != "alice", a["id"]))["id"]


def catalog_page(status: dict, offset, limit):
    names = status.get("capabilities")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise BridgeError("INVALID_STATUS", "invalid capabilities")
    catalog = _actions()
    fields = status.get("machineFields", {})
    if not isinstance(fields, dict):
        raise BridgeError("INVALID_STATUS", "invalid machine field descriptions")
    field_names = sorted(name for name in set(names) if ":" in name)
    available = sorted(set(names) - set(field_names))
    operations = [{"op": name, **deepcopy(catalog[name])} for name in available[offset:offset + limit]
                  if name in catalog]
    missing = [{"op": name, "code": "MISSING_CONTRACT"} for name in available if name not in catalog]
    missing.extend({"field": name, "code": "MISSING_DESCRIPTION"} for name in field_names
                   if not isinstance(fields.get(name), dict))
    descriptions = {name: fields[name] for name in field_names[offset:offset + limit]
                    if isinstance(fields.get(name), dict)}
    next_page = offset + limit
    return {
        "observationOnly": True, "unavailable": missing, "operations": operations,
        "operationsTotal": len(available), "nextOffset": next_page if next_page < len(available) else None,
        "machineFields": descriptions, "machineFieldsTotal": len(field_names),
        "machineFieldsNextOffset": next_page if next_page < len(field_names) else None,
        "adapters": status.get("adapters", {}), "worldSession": status["worldSession"],
    }


def candidates(status: dict, namespace, at, offset, limit):
    check_page(namespace, offset, limit)
    if at is not None and not position(at):
        raise BridgeError("INVALID_ARGUMENT", "expected integer XYZ origin")
    plan = catalog_page(status, offset, limit)
    available = set(status["capabilities"])
    catalog = _actions()
    missing = plan["unavailable"]
    steps = []

    def eligible(name):
        if name not in available:
            missing.append({"op": name, "code": "UNSUPPORTED"})
            return False
        if catalog.get(name, {}).get("mode") != "observe":
            missing.append({"op": name, "code": "NOT_READ_ONLY"})
            return False
        return True

    if eligible("discover"):
        for kind in ("mods", "blocks", "items", "recipes", "fields"):
            step = {"id": kind, "op": "discover", "kind": kind, "offset": offset, "limit": limit}
            if namespace and kind != "fields":
                step["namespace"] = namespace
            steps.append(step)
    # No class names or argument templates from game data. Only pinned, read-only adapters
    # advertising a paged registry with a literal kind can contribute discovery steps.
    for name, spec in sorted(catalog.items()):
        meta = spec.get("explore")
        if not meta or not name.endswith(".discover") or not eligible(name):
            continue
        if offset > meta["maxOffset"] or len(namespace or "") > meta["maxNamespace"]:
            missing.append({"op": name, "code": "FILTER_OUT_OF_RANGE"})
            continue
        for kind in meta["kinds"]:
            if len(steps) >= 31:
                missing.append({"op": name, "code": "PLAN_LIMIT"})
                break
            step = {"id": "registry-" + str(len(steps)), "op": name, "kind": kind,
                    "offset": offset, "limit": min(limit, meta["maxLimit"])}
            if namespace:
                step["namespace"] = namespace
            steps.append(step)
    if at is not None and eligible("world.scan"):
        steps.append({"id": "point", "op": "world.scan", "at": list(at), "size": [1, 1, 1]})
    return steps, plan
