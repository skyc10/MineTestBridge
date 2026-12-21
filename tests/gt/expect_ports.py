"""Check independent role expectations against a completed MTB archive. Never submits work."""
import argparse
import json
from pathlib import Path
import sys

from live import FACES, gt_environment, port_events
from mtb import Bridge, BridgeError, PROTOCOL, loads
from mtb.protocol import digest, integer, position, valid_id
from mtb.store import Store


def field_types():
    fields = {"name": str, "tier.name": str, "tier.index": int, "tier.nominalVoltage": int,
              "facing": "face", "backFacing": "face", "mainFacing": "face",
              "energy.inputDeclared": bool, "energy.outputDeclared": bool,
              "itemRules.insertFaces": "faces", "itemRules.extractFaces": "faces"}
    for key in ("inputVoltage", "outputVoltage", "inputAmperage", "outputAmperage", "stored", "capacity"):
        fields["energy." + key] = int
    for key in ("circuitSlot", "insertSlot", "extractSlot"):
        fields["itemRules." + key] = int
    for key in ("recipeMapPresent", "filterDisabled", "oneStackLimitDisabled", "sortDisabled", "itemLocked",
                "multiStackDisabled", "autoItemOutput", "allowInputFromOutputSide"):
        fields["itemRules." + key] = bool
    for face in FACES:
        side = "sides." + face + "."
        for key in ("covered", "energy.input", "energy.output", "energy.cachedInput", "energy.cachedOutput",
                    "fluids.inputDeclared", "fluids.outputDeclared"):
            fields[side + key] = bool
        for key in ("items.count", "items.inventorySize", "fluids.visible.size"):
            fields[side + key] = int
        fields[side + "items.slots"] = "slots"
        for i in range(16):
            tank = side + f"fluids.visible.tanks.{i}."
            fields.update({tank + "capacity": int, tank + "empty": bool,
                           tank + "fluid.fluid": str, tank + "fluid.amount": int})
    return fields


FIELDS = field_types()


def valid(field, value):
    kind = FIELDS.get(field)
    if kind == "face":
        return isinstance(value, str) and value in FACES
    if kind in ("faces", "slots"):
        return (isinstance(value, list) and len(value) <= 64
                and all(valid("facing", x) if kind == "faces" else integer(x, 0) for x in value)
                and len(value) == len(set(value)))
    if kind is str:
        return isinstance(value, str) and bool(value.strip())
    if kind is int:
        return integer(value, -(2**63), 2**63 - 1)
    return kind is bool and type(value) is bool


def validate_plan(plan):
    if not isinstance(plan, dict) or not plan:
        raise BridgeError("INVALID_EXPECTATION", "expected one or more role IDs")
    for role, spec in plan.items():
        if (not role.strip() or not isinstance(spec, dict) or set(spec) != {"step", "at", "expect"}
                or not valid_id(spec["step"]) or not position(spec["at"])
                or not isinstance(spec["expect"], dict) or not spec["expect"]):
            raise BridgeError("INVALID_EXPECTATION", "each role needs step, at and nonempty expect", role=role)
        for field, value in spec["expect"].items():
            if not valid(field, value):
                raise BridgeError("INVALID_EXPECTATION", "unknown field or invalid value", role=role, field=field)


def read(sample, field):
    """Distinguish absent data, GT unavailability and truncation from false, zero or an empty array."""
    value = sample
    parts = field.split(".")
    if parts[0] == "sides":
        face = sample["sides"][parts[1]]
        offset = FACES[parts[1]]
        if (not isinstance(face, dict) or not position(face.get("offset")) or tuple(face["offset"]) != offset
                or not valid("facing", face.get("opposite"))
                or FACES[face["opposite"]] != tuple(-n for n in offset)):
            return None, "INVALID_FACE"
    for key in parts:
        if isinstance(value, list) and key.isdecimal() and int(key) < len(value):
            value = value[int(key)]
            if not isinstance(value, dict) or not integer(value.get("index"), int(key), int(key)):
                return None, "INVALID_TANK_INDEX"
            continue
        if not isinstance(value, dict):
            return None, "MISSING"
        missing = value.get("unavailable")
        if isinstance(missing, dict) and key in missing:
            return None, missing[key] if isinstance(missing[key], str) and missing[key] else "NO_DATA"
        if missing is True or isinstance(missing, str):
            return None, missing if isinstance(missing, str) else "NO_DATA"
        if key not in value or value[key] is None:
            return None, "MISSING"
        if key in ("slots", "tanks") and value.get("truncated") is not False:
            return None, "INCOMPLETE_LIST"
        if key == "slots" and (not valid(field, value[key]) or not integer(value.get("inventorySize"), 0)
                               or not integer(value.get("count"), 0) or value["count"] != len(value[key])
                               or any(slot >= value["inventorySize"] for slot in value[key])):
            return None, "INVALID_SLOTS"
        if key == "tanks" and (not isinstance(value[key], list) or not integer(value.get("size"), 0)
                               or value["size"] != len(value[key])):
            return None, "INVALID_TANKS"
        if key == "empty" and value[key] is True and "fluid" in value:
            return None, "INVALID_TANK_CONTENTS"
        if key == "fluid" and "index" in value and (value.get("empty") is not False
                                                    or not isinstance(value[key], dict)
                                                    or value[key].get("unit") != "mB"):
            return None, "INVALID_TANK_CONTENTS"
        value = value[key]
        if key == "visible" and (not isinstance(value, dict) or value.get("side") != parts[1]
                                 or value.get("unit") != "mB"):
            return None, "INVALID_TANK_VIEW"
        if key == "energy" and parts[0] == "energy" and (not isinstance(value, dict) or value.get("unit") != "EU"):
            return None, "INVALID_ENERGY_UNIT"
        if key == "amount" and "fluid" in parts and not integer(value):
            return None, "INVALID_AMOUNT"
    return (value, None) if valid(field, value) else (None, "INVALID_OR_UNKNOWN")


def status(rows):
    states = {row["status"] for row in rows}
    if "MISMATCH" in states:
        return "MISMATCH"
    return "MATCH" if states == {"MATCH"} else "UNAVAILABLE"


def compare(spec, step, sample):
    result = {"step": spec["step"], "at": spec["at"], "status": "UNAVAILABLE"}
    if not step or step["op"] != "gt.ports":
        return dict(result, reason="NO_PORT_STEP")
    if (not isinstance(sample, dict) or sample.get("source") != "gregtech.tile"
            or sample.get("transfer") != "NOT_TESTED" or type(sample.get("tick")) is not int
            or not position(sample.get("xyz")) or not position(step.get("at")) or sample["xyz"] != step["at"]):
        return dict(result, reason="INVALID_PORT_OBSERVATION")
    result.update(xyz=sample["xyz"], tick=sample["tick"])
    if sample["xyz"] != spec["at"]:
        return dict(result, status="MISMATCH", reason="WRONG_POSITION")
    if not isinstance(sample.get("sides"), dict) or set(sample["sides"]) != FACES.keys():
        return dict(result, reason="INCOMPLETE_SIDES")
    checks = {}
    for field, expected in spec["expect"].items():
        actual, reason = read(sample, field)
        if reason:
            checks[field] = dict(expected=expected, status="UNAVAILABLE", reason=reason)
        else:
            same = set(expected) == set(actual) if FIELDS[field] == "faces" else expected == actual
            checks[field] = dict(expected=expected, actual=actual, status="MATCH" if same else "MISMATCH")
    return dict(result, checks=checks, status=status(checks.values()))


def audit(root, task, expected):
    plan = loads(expected)
    validate_plan(plan)
    bridge = Bridge(root)
    report = bridge.report(task)
    env = bridge.report(task, "environment.json")
    raw = Store(root).recording(task)
    if raw is None or digest(raw) != report.get("sha256"):
        raise BridgeError("INVALID_REPORT", "missing or changed recorded scenario")
    scene = loads(raw)
    if (not isinstance(scene, dict) or not gt_environment(env, archive=True)
            or not valid_id(report.get("worldSession")) or env.get("worldSession") != report["worldSession"]
            or env.get("protocol") != PROTOCOL or scene.get("protocol") != PROTOCOL
            or report.get("mode") != "real_ticks" or task != f"{report.get('runId')}.{report.get('requestId')}"
            or any(scene.get(k) != report.get(k) for k in ("worldSession", "runId", "requestId"))):
        raise BridgeError("INVALID_REPORT", "unexpected GT version, scenario, mode or session")
    result = dict(taskId=task, worldSession=report["worldSession"], sourceVerdict=report["verdict"],
                  gtAdapterVersion=env["adapters"]["gt"],
                  scenarioSha256=report["sha256"], expectationsSha256=digest(expected), transfer="NOT_TESTED")
    if report["state"] != "FINISHED" or report["verdict"] not in ("OBSERVED", "PASS"):
        return dict(result, status="UNAVAILABLE", reason="INCOMPLETE_RUN", firstDifference=report.get("firstDifference"))
    steps = {}
    if not isinstance(scene.get("steps"), list):
        raise BridgeError("INVALID_REPORT", "missing recorded steps")
    for step in scene["steps"]:
        if not isinstance(step, dict) or not valid_id(step.get("id")) or step["id"] in steps or "op" not in step:
            raise BridgeError("INVALID_REPORT", "invalid recorded step")
        steps[step["id"]] = step
    ids = [sid for sid, step in steps.items() if step["op"] == "gt.ports"]
    if port_events(report, bridge.events(task)) != ids or not isinstance(report.get("results"), dict):
        raise BridgeError("INVALID_REPORT", "incomplete gt.ports evidence")
    roles = {role: compare(spec, steps.get(spec["step"]), report["results"].get(spec["step"]))
             for role, spec in plan.items()}
    return dict(result, status=status(roles.values()), roles=roles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="MTB root containing runs/")
    parser.add_argument("--task", required=True, help="archived runId.requestId")
    parser.add_argument("--expect", type=Path, required=True, help="independently authored role expectations")
    args = parser.parse_args()
    try:
        result = audit(args.root, args.task, args.expect.read_bytes())
    except BridgeError as exc:
        result = dict(status="UNAVAILABLE", error=exc.as_dict())
    except OSError:
        result = dict(status="UNAVAILABLE", error={"code": "IO_ERROR"})
    print(json.dumps(result, allow_nan=False))
    return {"MATCH": 0, "MISMATCH": 1, "UNAVAILABLE": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
