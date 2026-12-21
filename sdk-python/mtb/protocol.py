"""Validation and wire bytes shared by the SDK, CLI and MCP server."""

from __future__ import annotations

import hashlib
import json
import math
import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from .blueprint import Footprints

PROTOCOL = "1.0"
MAX_BYTES = 8 * 1024 * 1024
MAX_LIMITS = {"ticks": 72000, "seconds": 3600, "maxBlocks": 4194304, "maxChunks": 256}
DEFAULT_LIMITS = {"ticks": 400, "seconds": 45, "maxBlocks": 16, "maxChunks": 1}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
DEVICE = re.compile(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", re.I)
RESOURCE = re.compile(r"[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+")
CAPABILITY = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}")
KINDS = ("server_actor", "fake_player", "real_client")
ASSERTIONS = frozenset(("assert.equal", "assert.range", "assert.delta", "assert.total"))


class BridgeError(Exception):
    """Stable machine-readable error. No local paths in MCP responses."""

    def __init__(self, code: str, message: str, **details: Any):
        super().__init__(message)
        self.code = code
        self.details = details

    def as_dict(self) -> dict:
        return {"code": self.code, "message": str(self), **self.details}


def _require(ok: bool, message: str, code: str = "INVALID_SCENARIO", **details: Any) -> None:
    if not ok:
        raise BridgeError(code, message, **details)


def _members(pairs: list) -> dict:
    obj = {}
    for key, value in pairs:
        _require(key not in obj, "duplicate JSON key", "INVALID_JSON", key=key[:64])
        obj[key] = value
    return obj


def _finite(value: str) -> float:
    result = float(value)
    _require(math.isfinite(result), "non-finite JSON number", "INVALID_JSON")
    return result


def loads(data: bytes | str) -> Any:
    """Parse strict UTF-8 JSON, rejecting BOMs, duplicate keys and non-finite numbers."""
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        result = json.loads(data, object_pairs_hook=_members, parse_constant=_finite, parse_float=_finite)
        # Python's JSON decoder keeps unpaired escaped surrogates. They cannot cross UTF-8.
        if "\\u" in data:
            json.dumps(result, ensure_ascii=False).encode("utf-8")
        return result
    except (ValueError, RecursionError, TypeError) as exc:
        raise BridgeError("INVALID_JSON", "invalid UTF-8 JSON") from exc


def canonical(obj: Any) -> bytes:
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        raise BridgeError("INVALID_JSON", "value cannot be encoded as JSON") from exc


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def valid_id(value: Any) -> bool:
    return (isinstance(value, str) and ID.fullmatch(value) is not None
            and DEVICE.fullmatch(value) is None)


def check_task_id(value: str) -> str:
    parts = value.split(".") if isinstance(value, str) else []
    _require(len(parts) == 2 and all(valid_id(p) for p in parts),
             "expected runId.requestId", "INVALID_TASK_ID")
    return value


@lru_cache(maxsize=1)
def _actions() -> dict:
    # Wheel builds include the contract. Source and unpacked bundles use the repository copy.
    bundled = Path(__file__).with_name("actions.json")
    path = bundled if bundled.is_file() else Path(__file__).resolve().parents[2] / "protocol/actions.json"
    try:
        return loads(path.read_bytes())
    except OSError as exc:
        raise BridgeError("MISSING_CONTRACT", "install the matching protocol/actions.json") from exc


def _shape(obj: Any, required, optional, where: str) -> None:
    _require(isinstance(obj, dict), f"{where} must be an object")
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    _require(not missing and not extra, f"{where} fields do not match the contract",
             missing=sorted(missing), unknown=sorted(extra))


def _tree(value: Any, depth: int = 0) -> None:
    if depth > 32:
        raise BridgeError("INVALID_JSON", "maximum nesting depth exceeded")
    if type(value) is dict:
        for key, child in value.items():
            _require(isinstance(key, str) and len(key.encode("utf-16-le", "surrogatepass")) <= 512,
                     "expected a JSON key of at most 256 UTF-16 units", "INVALID_JSON")
            _tree(child, depth + 1)
    elif type(value) is list:
        _require(len(value) <= 262144, "excessive array length", "INVALID_JSON")
        for child in value:
            _tree(child, depth + 1)
    elif type(value) is int:
        if not -(2**63) <= value < 2**63:
            raise BridgeError("INVALID_JSON", "integer exceeds signed 64-bit range")
    elif type(value) is float:
        _require(math.isfinite(value) and abs(Decimal(str(value)).as_tuple().exponent) <= 308,
                 "unsupported decimal", "INVALID_JSON")
    elif value is not None and type(value) not in (str, bool, int, float):
        raise BridgeError("INVALID_JSON", "use JSON values only")


def integer(value, low=-(2**31), high=2**31 - 1) -> bool:
    return type(value) is int and low <= value <= high


def position(value) -> bool:
    return type(value) is list and len(value) == 3 and all(integer(n) for n in value)


def _valid(value, kind: str) -> bool:
    if kind == "pos":
        return position(value)
    if kind == "key":
        return isinstance(value, str) and RESOURCE.fullmatch(value) is not None
    if kind == "id":
        return valid_id(value)
    if kind == "str":
        return isinstance(value, str) and bool(value)
    if kind == "bool":
        return type(value) is bool
    if kind == "int":
        return integer(value)
    if kind == "number":
        return type(value) in (int, float)
    if kind == "nat":
        return integer(value, 0)
    if kind == "positive":
        return integer(value, 1)
    if kind == "meta":
        return integer(value, 0, 15)
    if kind == "strings":
        return isinstance(value, list) and all(isinstance(s, str) and s for s in value)
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "any":
        return True
    raise BridgeError("INVALID_CONTRACT", "unknown field type", kind=kind)


def _references(step: dict, prior: dict[str, str], actors: set[str]) -> None:
    op = step["op"]
    if "actor" in step:
        _require(step["actor"] in actors, "undeclared step actor", step=step["id"])
    if op in ASSERTIONS:
        if op == "assert.delta":
            fields = [step["before"], step["after"]]
        elif op == "assert.total":
            fields = step["fields"]
            _require(2 <= len(fields) <= 32, "expected 2..32 numeric observations", step=step["id"])
        else:
            fields = [step["field"]]
            if op == "assert.range":
                _require(Decimal(str(step["min"])) <= Decimal(str(step["max"])),
                         "inverted range", step=step["id"])
        _require(len(set(fields)) == len(fields), "repeated assertion operand", step=step["id"])
        for field in fields:
            source, sep, suffix = field.partition(".")
            _require(source in prior and sep and all(suffix.split(".")),
                     "field must refer to an earlier step", step=step["id"])
    if op == "player.swap":
        _require(step["box"].endswith(".box") and prior.get(step["box"][:-4]) in
                 ("fixture.box", "fixture.attachBox"), "expected a prior box fixture", step=step["id"])
        _require(step["slot"] <= 26 and step["hotbar"] <= 8,
                 "expected chest slot 0..26 and hotbar index 0..8", step=step["id"])
    if op.startswith("blueprint."):
        for key in ("source", "baseline"):
            if key in step:
                _require(prior.get(step[key], "").startswith("blueprint."),
                         f"{key} must refer to an earlier blueprint step", step=step["id"])
    if op.startswith("inventory.") or op in ("player.transfer", "player.race"):
        refs = [step[k] for k in ("from", "to", "target") if k in step]
        refs.extend(step.get("targets", []))
        refs.extend(step.get("contenders", []))
        for ref in refs:
            if ref.endswith(".box"):
                _require(prior.get(ref[:-4]) in ("fixture.box", "fixture.attachBox"),
                         "expected a prior box fixture", step=step["id"])
            else:
                _require(ref in actors, "undeclared actor reference", step=step["id"])
        if op == "player.transfer":
            _require((step["from"] in actors) != (step["to"] in actors),
                     "transfer needs one actor and one box", step=step["id"])
        elif op == "player.race":
            people = step["contenders"]
            _require(step["from"].endswith(".box") and len(people) == len(set(people)) == 2
                     and set(people) <= actors, "race needs a box and two distinct actors", step=step["id"])
        elif op == "inventory.read":
            _require(1 <= len(step["targets"]) <= 32, "expected 1..32 targets", step=step["id"])


def _location(step: dict, bounds: dict | None, chunks: set, maximum: int) -> None:
    at = step.get("at")
    if not position(at):
        return
    end = at
    if step["op"].startswith("world.") and "size" in step:
        size = step["size"]
        _require(all(n >= 1 for n in size), "size must be positive", step=step["id"])
        end = [a + n - 1 for a, n in zip(at, size)]
        _require(position(end), "position overflow", step=step["id"])
    elif step["op"] == "world.reachable":
        end = step["end"]
        _require(step.get("maxStep", 0) <= 1 and step.get("maxDrop", 0) <= 3
                 and step.get("maxNodes", 1024) <= 8192,
                 "expected maxStep 0..1, maxDrop 0..3, maxNodes 1..8192", step=step["id"])
    if bounds is not None:
        _require(isinstance(bounds, dict) and all(position(bounds.get(k)) for k in ("min", "max")),
                 "invalid status bounds", "INVALID_STATUS")
        for p in (at, end):
            _require(all(lo <= n <= hi for lo, n, hi in zip(bounds["min"], p, bounds["max"])),
                     "outside the test area", "OUT_OF_BOUNDS", step=step["id"], xyz=p)
    if step["op"] == "world.reachable":
        chunks.update((p[0] // 16, p[2] // 16) for p in (at, end))
        _require(len(chunks) <= maximum, "distinct chunk limit", "BUDGET_EXCEEDED", step=step["id"])
        return
    for x in range(at[0] // 16, end[0] // 16 + 1):
        for z in range(at[2] // 16, end[2] // 16 + 1):
            chunks.add((x, z))
            _require(len(chunks) <= maximum, "distinct chunk limit", "BUDGET_EXCEEDED", step=step["id"])


def _permissions(scene: dict, status: dict) -> None:
    if "actors" not in status:
        return
    roster = status["actors"]
    _require(isinstance(roster, list) and all(isinstance(a, dict) and valid_id(a.get("id"))
             and _valid(a.get("kinds"), "strings") for a in roster), "invalid actor policy", "INVALID_STATUS")
    by_id = {a["id"]: a for a in roster}
    for actor in [scene["actor"], *scene.get("actors", [])]:
        _require(actor["kind"] in by_id.get(actor["id"], {}).get("kinds", []),
                 "actor or kind is not enabled", "PERMISSION_DENIED", actor=actor["id"])
    owner = scene["actor"]["id"]
    for step in scene["steps"]:
        op = step["op"]
        if not step.get("load") and (_actions()[op]["mode"] == "observe" or op in ASSERTIONS or op == "wait.ticks"):
            continue
        identities = [owner]
        if "actor" in step:
            identities.append(step["actor"])
        if "peer" in step:
            identities.append(step["peer"])
        if op == "player.transfer":
            identities.append(step["to"] if step["from"].endswith(".box") else step["from"])
        # A race deliberately includes read-only contenders. Their rejection is a runtime observation.
        for actor in identities:
            _require(status.get("writes") is True and by_id[actor].get("write") is True,
                     "actor lacks write permission", "PERMISSION_DENIED", step=step["id"], actor=actor)


def validate(scenario: dict, status: dict | None = None, *, strict_capabilities: bool = False) -> dict:
    """Validate a scene and return only its identity, canonical digest and unmet requirements."""
    _tree(scenario)
    payload = canonical(scenario)
    _require(len(payload) <= MAX_BYTES, "request exceeds 8 MiB", "TOO_LARGE")
    _shape(scenario, ("protocol", "runId", "requestId", "worldSession", "actor", "limits", "steps"),
           ("requires", "actors"), "scenario")
    _require(scenario["protocol"] == PROTOCOL, "protocol 1.0 required", "PROTOCOL_MISMATCH")
    for key in ("runId", "requestId", "worldSession"):
        _require(valid_id(scenario[key]), f"invalid {key}")
    limits = scenario["limits"]
    _shape(limits, MAX_LIMITS, (), "limits")
    for name, ceiling in MAX_LIMITS.items():
        _require(integer(limits[name], 1, ceiling), f"invalid {name} budget", "BUDGET_EXCEEDED")
    extras = scenario.get("actors", [])
    _require(isinstance(extras, list) and len(extras) < 16, "expected 1..16 declared actors")
    actor_ids = set()
    for actor in [scenario["actor"], *extras]:
        _shape(actor, ("id", "kind"), (), "actor")
        _require(valid_id(actor["id"]) and actor["kind"] in KINDS, "invalid actor")
        _require(actor["id"] not in actor_ids, "duplicate actor")
        actor_ids.add(actor["id"])
    requirements = scenario.get("requires", [])
    _require(_valid(requirements, "strings") and all(CAPABILITY.fullmatch(k) for k in requirements),
             "invalid requires")
    needed = set(requirements)
    _require(len(needed) == len(requirements), "duplicate requires")
    steps = scenario["steps"]
    _require(isinstance(steps, list) and 1 <= len(steps) <= 512, "expected 1..512 steps")
    prior = {}
    chunks = set()
    plans = Footprints()
    series_cells = 0
    clock_samples = controlled = holds = 0
    disconnected = False
    for step in steps:
        _require(isinstance(step, dict) and valid_id(step.get("id")), "invalid step id")
        _require(step["id"] not in prior, "duplicate step id", step=step["id"])
        op = step.get("op")
        _require(isinstance(op, str) and op in _actions(), "unknown operation",
                 "UNSUPPORTED", step=step["id"])
        _require(not disconnected or op in ASSERTIONS, "only assertions may follow a disconnect", step=step["id"])
        if op == "fault.disconnect":
            _require(scenario["actor"]["kind"] == "real_client" and not extras,
                     "expected one real client", step=step["id"])
            disconnected = True
        spec = _actions()[op]
        required, optional = spec.get("required", {}), spec.get("optional", {})
        _shape(step, {"op", "id", *required}, optional, step["id"])
        for name, kind in {**required, **optional}.items():
            if name in step:
                _require(_valid(step[name], kind), f"invalid {kind} in {name}", step=step["id"])
        if op in ("observe.machine", "wait.machine"):
            needed.add(step["field"])
        if "exclusiveTrue" in spec:
            _require(sum(step.get(k, False) for k in spec["exclusiveTrue"]) <= 1,
                     "mutually exclusive options", step=step["id"])
        if "sampling" in spec:
            sample = spec["sampling"]
            _require(step["ticks"] <= sample["maxTicks"] and step["ticks"] < limits["ticks"],
                     "invalid sampling window", step=step["id"])
            series_cells += sample["positionsPerSample"] * (step["ticks"] + 1)
        if op == "time.window":
            _require(("at" in step) == ("untilBlock" in step), "expected both at and untilBlock", step=step["id"])
            if "at" in step:
                series_cells += step["ticks"]
            controlled += step["ticks"]
            holds += step.get("holdMs", 0)
            _require(scenario["actor"]["kind"] == "server_actor" and not extras
                     and step["ticks"] <= 1200 and step["rate"] <= 10 and step.get("holdMs", 0) <= 1000
                     and controlled < limits["ticks"] and controlled <= 4096
                     and holds <= 3000 and holds < limits["seconds"] * 1000,
                     "invalid controlled tick window, actor or task budget", step=step["id"])
        if op == "observe.clock":
            clock_samples += step["ticks"]
            _require(2 <= step["ticks"] <= 1201 and step.get("stopAtGapMs", 0) <= 60000
                     and clock_samples <= min(4096, scenario["limits"]["ticks"]),
                     "invalid clock sample count, task budget or stop threshold", step=step["id"])
        if op == "observe.series":
            fields = step["fields"]
            amount = len(fields) * step["ticks"]
            _require(1 <= len(fields) <= 8 and step["ticks"] <= 200 and amount <= 1024,
                     "expected 1..8 fields, 1..200 ticks and at most 1024 values", step=step["id"])
            _require(len(set(fields)) == len(fields) and all(_valid(x, "key") for x in fields),
                     "invalid or duplicate field", step=step["id"])
            needed.update(fields)
            series_cells += amount
        if op in ("wait.machine", "wait.block"):
            _require(step.get("stable", 1) <= step["ticks"] + 1,
                     "stability window exceeds deadline", step=step["id"])
        if op == "wait.machine":
            comparison = step.get("compare", "eq")
            scalar = step["expected"]
            _require(type(scalar) in (str, bool, int, float), "expected a scalar machine field", step=step["id"])
            _require(comparison in ("eq", "ne") or
                     (comparison in ("gt", "gte", "lt", "lte") and _valid(scalar, "number")),
                     "expected a numeric threshold and a valid comparator", step=step["id"])
        if "peer" in step:
            clients = {a["id"] for a in extras if a["kind"] == "real_client"}
            _require(scenario["actor"]["kind"] == "real_client" and step["peer"] in clients,
                     "expected two distinct declared network clients", step=step["id"])
        if op == "client.parallel":
            _require(integer(step["frames"],1,1800), "expected 1..1800 frames", step=step["id"])
        if op == "client.capture":
            _require(integer(step.get("thirdPerson", 0), 0, 2) and integer(step.get("fov", 70), 30, 110),
                     "expected thirdPerson 0..2 and fov 30..110", step=step["id"])
            _require(not (step.get("gui") and ("thirdPerson" in step or "fov" in step)),
                     "GUI captures do not accept camera parameters", step=step["id"])
        _references(step, prior, actor_ids)
        _location(step, status.get("bounds") if status else None, chunks, limits["maxChunks"])
        if op.startswith("blueprint."):
            try:
                placement = plans.add(step)
            except ValueError as exc:
                raise BridgeError("INVALID_BLUEPRINT", str(exc), step=step["id"]) from exc
            footprint = {"id": step["id"], "op": "world.bounds",
                         "at": placement.origin, "size": placement.size}
            _location(footprint, status.get("bounds") if status else None, chunks, limits["maxChunks"])
        _require(plans.charged + series_cells <= limits["maxBlocks"], "position budget exceeded",
                 "BUDGET_EXCEEDED", step=step["id"])
        needed.add(op)
        prior[step["id"]] = op
    missing = []
    if status is not None:
        _require(status.get("protocol") == PROTOCOL, "protocol 1.0 required", "PROTOCOL_MISMATCH")
        _require(status.get("worldSession") == scenario["worldSession"],
                 "world session has changed", "STALE_SESSION")
        policy = status.get("limits", {})
        _require(isinstance(policy, dict), "invalid status limits", "INVALID_STATUS")
        for name, value in limits.items():
            cap = policy.get(name, MAX_LIMITS[name])
            _require(integer(cap, 1) and value <= cap, f"server {name} limit exceeded", "BUDGET_EXCEEDED")
        _permissions(scenario, status)
        capabilities = status.get("capabilities")
        _require(_valid(capabilities, "strings"), "invalid status capabilities", "INVALID_STATUS")
        missing = sorted(needed - set(capabilities))
        _require(not (strict_capabilities and missing), "unsupported capabilities", "UNSUPPORTED",
                 missingCapabilities=missing)
    return {"taskId": f"{scenario['runId']}.{scenario['requestId']}", "sha256": digest(payload),
            "missingCapabilities": missing}
