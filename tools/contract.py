"""Assemble the versioned operation table and JSON Schema from small, owned fragments."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "protocol"


def dump(name, data, check):
    target = P / name
    body = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if check:
        if not target.is_file() or target.read_text(encoding="utf-8") != body:
            raise SystemExit(f"Out of date {target}. Run python tools/contract.py")
    else:
        target.write_text(body, encoding="utf-8", newline="\n")


def shape(required, optional=None):
    return {"type": "object", "additionalProperties": False, "required": list(required),
            "properties": {**required, **(optional or {})}}


def ref(name):
    return {"$ref": "#/$defs/" + name}


def generate(check=False):
    limits = {"ticks": 72000, "seconds": 3600, "maxBlocks": 4194304, "maxChunks": 256}
    defs = {
        "int": {"type": "integer", "minimum": -2147483648, "maximum": 2147483647},
        "nat": {"type": "integer", "minimum": 0, "maximum": 2147483647},
        "positive": {"type": "integer", "minimum": 1, "maximum": 2147483647},
        "meta": {"type": "integer", "minimum": 0, "maximum": 15},
        "pos": {"type": "array", "items": ref("int"), "minItems": 3, "maxItems": 3},
        "str": {"type": "string", "minLength": 1}, "number": {"type":"number"},
        "id": {"type": "string", "pattern": "^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$",
               "not": {"pattern": "^([Cc][Oo][Nn]|[Pp][Rr][Nn]|[Aa][Uu][Xx]|[Nn][Uu][Ll]|[Cc][Oo][Mm][0-9]|[Ll][Pp][Tt][0-9])$"}},
        "key": {"type": "string", "pattern": "^[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+$"},
        "strings": {"type": "array", "items": ref("str")}, "object": {"type": "object"},
        "array": {"type": "array"}, "any": {}, "bool": {"type": "boolean"},
        "actor": shape({"id": ref("id"), "kind": {"enum": ["server_actor", "fake_player", "real_client"]}}),
        "limits": shape({k: {"type": "integer", "minimum": 1, "maximum": v} for k, v in limits.items()}),
    }
    actions, steps = {}, []
    for module in ["base", "time", "actors", "blueprint", "gt", "client", "qz", "gtclient", "biotech", "sample"]:
        fragment = P / f"{module}.json"
        if not fragment.is_file():
            continue
        for op, spec in json.loads(fragment.read_text(encoding="utf-8")).items():
            if op in actions or spec["mode"] not in ("observe", "fixture", "interact", "control", "fault"):
                raise ValueError(op)
            actions[op] = spec
            required = {"id": ref("id"), "op": {"const": op}}
            for kind in ("required", "optional"):
                for key, typ in spec[kind].items():
                    if typ not in defs or key in required:
                        raise ValueError((op, key, typ))
                    if kind == "required":
                        required[key] = ref(typ)
            steps.append(shape(required, {k: ref(t) for k, t in spec["optional"].items()}))
            props = steps[-1]["properties"]
            if op == "world.reachable":
                for field,low,high in (("maxNodes",1,8192),("maxStep",0,1),("maxDrop",0,3)):
                    if field in props:
                        props[field] = {"type":"integer","minimum":low,"maximum":high}
            if op == "player.swap":
                props.update(slot={"type":"integer","minimum":0,"maximum":26},
                             hotbar={"type":"integer","minimum":0,"maximum":8},
                             box={"type":"string","pattern":r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.box$"})
            if "exclusiveTrue" in spec:
                keys = spec["exclusiveTrue"]
                if len(keys) != 2 or any(spec["optional"].get(k)!="bool" for k in keys):
                    raise ValueError(op)
                steps[-1]["not"] = {"required":keys, "properties":{k:{"const":True} for k in keys}}
            if "sampling" in spec:
                props["ticks"] = {"type":"integer","minimum":1,"maximum":spec["sampling"]["maxTicks"]}
            if op == "time.window":
                steps[-1]["dependentRequired"] = {"at":["untilBlock"], "untilBlock":["at"]}
                props.update(ticks={"type":"integer","minimum":1,"maximum":1200},
                             rate={"type":"integer","minimum":1,"maximum":10},
                             holdMs={"type":"integer","minimum":0,"maximum":1000})
            if op == "observe.clock":
                props.update(ticks={"type":"integer","minimum":2,"maximum":1201},
                             stopAtGapMs={"type":"integer","minimum":1,"maximum":60000})
            if op == "observe.series":
                props.update(fields={"type":"array","minItems":1,"maxItems":8,"uniqueItems":True,
                                     "items":ref("key")},ticks={"type":"integer","minimum":1,"maximum":200})
            if op == "wait.machine":
                props.update(compare={"enum":["eq","ne","gt","gte","lt","lte"]},
                             expected={"type":["string","boolean","number"]})
                steps[-1].update({"if":{"properties":{"compare":{"enum":["gt","gte","lt","lte"]}},
                                         "required":["compare"]},
                                  "then":{"properties":{"expected":ref("number")}}})
            if op == "assert.total":
                props["fields"]={"type":"array","minItems":2,"maxItems":32,"uniqueItems":True,"items":ref("str")}
            if op == "client.parallel":
                steps[-1]["properties"]["frames"] = {"type":"integer","minimum":1,"maximum":1800}
            if op == "client.capture":
                capture = steps[-1]
                capture["properties"].update(
                    thirdPerson={"type":"integer","minimum":0,"maximum":2},
                    fov={"type":"integer","minimum":30,"maximum":110})
                capture.update({"if":{"properties":{"gui":{"const":True}},"required":["gui"]},
                                "then":{"not":{"anyOf":[{"required":["thirdPerson"]},{"required":["fov"]}]}}})
    defs["step"] = {"oneOf": steps}
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "MTB 1.0 scenario",
              "$defs": defs, **shape(
                  {"protocol": {"const": "1.0"}, "runId": ref("id"), "requestId": ref("id"),
                   "worldSession": ref("id"), "actor": ref("actor"), "limits": ref("limits"),
                   "steps": {"type": "array", "minItems": 1, "maxItems": 512, "items": ref("step")}},
                  {"actors": {"type": "array", "maxItems": 15, "items": ref("actor")},
                   "requires": {"type": "array", "uniqueItems": True, "items": {
                       "type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_.:-]{0,127}$"}}})}
    if "fault.disconnect" in actions:
        schema.update({"if":{"properties":{"steps":{"contains":{"properties":{"op":{"const":"fault.disconnect"}}},
                                                     "minContains":1}}},
                       "then":{"properties":{"actor":{"properties":{"kind":{"const":"real_client"}}},
                                             "actors":{"maxItems":0},
                                             "steps":{"contains":{"properties":{"op":{"const":"fault.disconnect"}}},
                                                      "maxContains":1}}}})
    dump("actions.json", actions, check)
    dump("scenario.schema.json", schema, check)
    print(f"MTB 1.0 contract: {len(actions)} operations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    generate(parser.parse_args().check)
