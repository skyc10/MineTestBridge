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

    def observe(*steps):
        return change(["steps"], [{"id": "p", "op": "world.get", "at": [8,80,8]}, *steps])

    def series(**options):
        return {"op":"observe.series", "at":[8,80,8], "id":"a",
                "fields":["sample:slots","sample:burn_remaining"], "ticks":8, **options}

    def condition(**options):
        return {"id":"a","op":"wait.machine","at":[8,80,8],"field":"sample:slots",
                "ticks":8,"expected":3,"compare":"gte","stable":2, **options}

    def assertion(name, **options):
        return {"id":"test","op":"assert."+name,**options}

    window = {"op":"time.window","id":"gate","ticks":1,"rate":1,"holdMs":1000}
    for name, changes, result in [
            ("step",{}, "OK"), ("fast",dict(rate=10,ticks=200),"OK"),
            ("condition",dict(at=[8,80,8],untilBlock="minecraft:air"),"OK"),
            ("missing_at",dict(untilBlock="minecraft:air"),"REJECT"),
            ("missing_condition",dict(at=[8,80,8]),"REJECT"),
            ("charge",dict(at=[8,80,8],untilBlock="minecraft:air",ticks=17),"REJECT"),
            ("overflow",dict(rate=11),"REJECT"), ("boolean",dict(rate=True),"REJECT"),
            ("overhold",dict(holdMs=1001),"REJECT"), ("zero",dict(ticks=0),"REJECT"),
            ("late",dict(ticks=400),"REJECT"), ("negative",dict(holdMs=-1),"REJECT")]:
        yield "window_"+name, observe({**window,**changes}),result
    yield "window_total",observe(*[{**window,"id":f"g{i}"} for i in range(4)]),"REJECT"
    yield "window_actor",{**observe(window),"actor":{"id":"alice","kind":"fake_player"}},"REJECT"

    for length, positions, outcome in ((4,10,"OK"), (4,9,"REJECT"), (400,802,"REJECT"), (12001,25000,"REJECT")):
        story=observe(dict(id="wait", op="gt.waitFull", at=[8,80,8], ticks=length))
        story["limits"].update(maxBlocks=positions, ticks=13000 if length>400 else 400)
        yield "sampling_"+str(positions),story,outcome

    def clock(count, **options):
        return {"id":"clock","op":"observe.clock","ticks":count,**options}

    for label, step, verdict in [
        ("min",clock(2),"OK"), ("one",clock(1),"REJECT"), ("boolean",clock(True),"REJECT"),
        ("threshold",clock(2,stopAtGapMs=60000),"OK"), ("zero",clock(3,stopAtGapMs=0),"REJECT"),
        ("large",clock(2,stopAtGapMs=60001),"REJECT"), ("over",clock(1202),"REJECT"),
        ("max",clock(1201),"OK"), ("rate",clock(10,rate=4),"REJECT")]:
        story = observe(step)
        story["limits"]["ticks"] = 2000
        yield "clock_"+label, story, verdict
    for cap, length in [(400,201),(6000,1100)]:
        story = observe(*[{**clock(length),"id":f"t{i}"} for i in range(4)])
        story["limits"]["ticks"] = cap
        yield "clock_budget_"+str(cap), story, "REJECT"

    def exchange(**fields):
        return {"op":"player.swap", "id":"a", "box":"prepare.box", "slot":26, "hotbar":8, **fields}

    drop={"op":"fault.disconnect","id":"drop"}
    viewer={"id":"viewer","kind":"real_client"}
    for name,owner,others,steps,result in [
        ("drop",viewer,[],[drop],"OK"),
        ("drop_ack",viewer,[],[drop,assertion("equal",field="drop.server.confirmed",expected=True)],"OK"),
        ("drop_actor",box["actor"],[],[drop],"REJECT"),
        ("drop_extra",viewer,[box["actor"]],[drop],"REJECT"),
        ("drop_again",viewer,[],[drop,{**drop,"id":"second"}],"REJECT"),
        ("drop_target",viewer,[],[{**drop,"target":"alice"}],"REJECT"),
        ("drop_wait",viewer,[],[drop,{"op":"wait.ticks","id":"delay","ticks":1}],"REJECT"),
    ]:
        yield name,{**box,"actor":owner,"actors":others,"requires":["fault.disconnect"],"steps":steps},result

    for name,options,verdict in [
        ("swap",{},"OK"), ("swap_same_name",{"box":"alice"},"REJECT"),
        ("swap_later",{"box":"later.box"},"REJECT"), ("swap_self",{"box":"a.box"},"REJECT"),
        ("swap_slot",{"slot":27},"REJECT"), ("swap_negative",{"slot":-1},"REJECT"),
        ("swap_noninteger",{"hotbar":1.0},"REJECT"), ("swap_hotbar",{"hotbar":9},"REJECT"),
        ("swap_other",{"actor":"observer"},"REJECT"), ("swap_actor",{"actor":"unknown"},"REJECT"),
    ]:
        case=change(["steps"],[box["steps"][0],exchange(**options)])
        case["actors"]=[{"id":"observer","kind":"server_actor"}]
        yield name,case,verdict
    for name,options,verdict in [
        ("step_drop",{"maxStep":1,"maxDrop":3,"maxNodes":8192},"OK"),
        ("step_high",{"maxStep":2},"REJECT"),("drop_high",{"maxDrop":4},"REJECT"),
        ("drop_negative",{"maxDrop":-1},"REJECT"),("step_bool",{"maxStep":True},"REJECT"),
    ]:
        yield name,observe({"op":"world.reachable","id":"a","at":[8,80,8],"end":[9,81,8],**options}),verdict

    for name, step in [
        ("range", assertion("range",field="p.meta",min=-1.25,max=5)),
        ("delta", assertion("delta",before="p.xyz.0",after="p.xyz.2",expected=0)),
        ("total", assertion("total",fields=["p.xyz.0","p.xyz.1"],expected=88)),
        ("series",series()),("scalar",condition(compare="ne",expected="idle")),
        ("threshold",condition()),("exact_deadline",condition(stable=9)),
        ("waitblock",{"id":"a","op":"wait.block","at":[8,80,8],"block":"minecraft:stone","ticks":4,"stable":3}),
    ]:
        case=observe(step)
        case["actor"]["id"]="observer"
        yield name,case,"OK"
    for name, step in [
        ("inverted",assertion("range",field="p.meta",min=6,max=5)),
        ("bool_limit",assertion("range",field="p.meta",min=False,max=10)),
        ("bad_number",assertion("range",field="p.meta",min=0,max="1")),
        ("self_delta",assertion("delta",before="p.xyz.0",after="p.xyz.0",expected=0)),
        ("later_delta",assertion("delta",before="p.xyz.0",after="later.xyz.0",expected=0)),
        ("empty_delta",assertion("delta",before="p.",after="p.xyz.0",expected=0)),
        ("duplicate_total",assertion("total",fields=["p.xyz.0","p.xyz.0"],expected=16)),
        ("single_total",assertion("total",fields=["p.meta"],expected=0)),
        ("excess_total",assertion("total",fields=["p."+str(i) for i in range(33)],expected=0)),
        ("absent_column",series(fields=["missing:slots"])),
        ("duplicate_column",series(fields=["sample:slots"]*2)),
        ("column_invalid",series(fields=["world.get"])),
        ("no_columns",series(fields=[])),("too_many_ticks",series(ticks=201)),
        ("series_blocks",series(ticks=9)),("bad_condition",condition(compare="unknown")),
        ("nonnumeric_ordered",condition(expected=False)),("null_threshold",condition(expected=None,compare="eq")),
        ("array_threshold",condition(expected=[1],compare="eq")),("stable_zero",condition(stable=0)),
        ("stable_long",condition(stable=10)),
        ("stable_block_long",{"id":"a","op":"wait.block","at":[8,80,8],"block":"minecraft:stone","ticks":4,"stable":6}),
        ("route_nodes",{"id":"a","op":"world.reachable","at":[8,80,8],"end":[9,80,8],"maxNodes":8193}),
    ]:
        yield name,observe(step),"REJECT"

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
    status = {"protocol":"1.0","worldSession":"qa-session-01",
              "capabilities":[*actions,"sample:slots","sample:burn_remaining"],
              "actors":[{"id":key,"kinds":["server_actor"],"write":key!="observer"}
                        for key in ("alice","observer")]+[{"id":"viewer","kinds":["real_client"],"write":True}],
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
