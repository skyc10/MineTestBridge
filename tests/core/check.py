"""Build and exercise just the JVM core and Python wire contracts. No game, Mod, or Forge jar."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))
from mtb import BridgeError, canonical, loads, validate


def vectors():
    box = loads((ROOT / "scenarios/box.json").read_bytes())
    yield "handoff", box, "OK"

    def change(field, value):
        case = deepcopy(box)
        target = case
        for key in field[:-1]:
            target = target[key]
        target[field[-1]] = value
        return case

    for name, keys, value in [
        ("foreign", ["worldSession"], "other"),
        ("devices", ["runId"], "cOn"),
        ("unknown", ["path"], "world.dat"),
        ("anonymous", ["actor", "id"], "unknown"),
        ("readonly", ["actor", "id"], "observer"),
        ("bounds", ["steps", 0, "at"], [-33, 80, 8]),
        ("vertical", ["steps", 0, "at"], [8, 0, 8]),
        ("old", ["protocol"], "2.0"),
        ("duplicate", ["steps", 2, "id"], "prepare"),
        ("cycle", ["steps", 1, "to"], "later.box"),
        ("bad_ref", ["steps", 3, "field"], "check.ok"),
        ("overflow", ["steps", 0, "at"], [2**31, 80, 8]),
        ("negative", ["steps", 0, "count"], -1),
        ("decimal", ["steps", 0, "count"], 1.0),
        ("bool", ["steps", 0, "count"], True),
        ("budget", ["limits", "ticks"], 72001),
        ("zero", ["limits", "seconds"], 0),
        ("absent", ["requires"], ["absent:field"]),
        ("control", ["steps", 0, "op"], "runtime.shell"),
        ("devices2", ["requestId"], "Lpt9"),
        ("file", ["steps", 0, "file"], "outside.png"),
        ("nested", ["steps", 0, "at"], [{"value":1}, 80, 8]),
        ("unrelated", ["steps", 0, "actor"], "sam"),
        ("empty", ["steps"], []),
        ("dot", ["steps", 3, "field"], "read..counts"),
        ("case", ["steps", 0, "item"], "missing_namespace"),
        ("outofrange", ["steps"], [{"id":"test","op":"world.scan","at":[30,5,0],"size":[3,1,1]}]),
        ("chunk", ["steps"], [{"id":"test","op":"world.scan","at":[-1,5,0],"size":[2,1,1]}]),
        ("gui", ["steps"], [{"id":"test","op":"client.capture","gui":True,"thirdPerson":0}]),
        ("fov", ["steps"], [{"id":"test","op":"client.capture","fov":111}]),
        ("perspective", ["steps"], [{"id":"test","op":"client.capture","thirdPerson":3}]),
    ]:
        yield name, change(keys,value), "REJECT"
    for name, value in [
        ("text", "🌿\n实验方块"),
        ("maximum", 2**63-1),
        ("fraction", 0.125),
        ("null", None),
        ("array", [False, {}, [1,2]]),
    ]:
        yield name, change(["steps",3,"expected"],value), "OK"
    for name, actor, op, extra in [
        ("restricted_transfer", "alice", "player.transfer", {"from":"observer","to":"prepare.box",
                                                               "item":"minecraft:stone","count":1}),
        ("readonly_as", "observer", "player.disconnect", {"actor":"alice"}),
        ("actor_denied", "alice", "player.teleport", {"actor":"observer","at":[8,80,8]}),
    ]:
        scene = change(["actor","id"],actor)
        scene["actors"] = [{"id":"observer" if actor == "alice" else "alice","kind":"server_actor"}]
        scene["steps"] = ([scene["steps"][0]] if op == "player.transfer" else []) + [
            {"id":"attempt","op":op,**extra}]
        yield name, scene, "REJECT"


def run(gson, jdk):
    deps = loads((ROOT / "tools/deps.lock.json").read_bytes())
    if hashlib.sha256(gson.read_bytes()).hexdigest() != deps["gson-2.2.4.jar"]:
        raise ValueError("Unexpected Gson 2.2.4")
    actions = loads((ROOT / "protocol/actions.json").read_bytes())
    bounds = {"min":[-32,5,-32],"max":[31,245,31]}
    status = {"protocol":"1.0","worldSession":"qa-session-01","capabilities":list(actions),
              "actors":[{"id":key,"kinds":["server_actor"],"write":key!="observer"}
                        for key in ("alice","observer")],
              "writable":["minecraft:stone"],"writes":True,"bounds":bounds,
              "limits":{"ticks":72000,"seconds":3600,"maxBlocks":4194304,"maxChunks":256}}
    cases = []
    for name, case, expected in vectors():
        try:
            actual = validate(case,status,strict_capabilities=True)
        except BridgeError as exc:
            if expected != "REJECT":
                raise
            actual = {"error":exc.code}
        if ("error" in actual) != (expected == "REJECT"):
            raise AssertionError((name,expected,actual))
        cases.append({"name":name,"input":canonical(case).decode(),"expected":expected,"sdk":actual})
    sources = sorted((ROOT / "core/src/main/java").rglob("*.java"))
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        tmp = Path(tmp)
        (tmp/"vectors.json").write_bytes(canonical({"status":status,"cases":cases}))
        binpath = Path(jdk)/"bin" if jdk else None
        def command(name):
            return str(binpath/name) if binpath else shutil.which(name)
        subprocess.run([command("javac"),"--release","8","-proc:none","-encoding","UTF-8","-d",str(tmp),
                        "-cp",str(gson),*map(str,sources),str(ROOT/"tests/core/CoreCheck.java")],check=True)
        import os
        subprocess.run([command("java"),"-cp",os.pathsep.join(map(str,[tmp,gson])),"mtb.core.CoreCheck",str(tmp),
                        str(ROOT/"protocol/actions.json")],check=True,timeout=90)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gson",type=Path,default=ROOT/".local/deps/gson-2.2.4.jar")
    p.add_argument("--jdk",type=Path)
    args=p.parse_args()
    run(args.gson.resolve(),args.jdk)
