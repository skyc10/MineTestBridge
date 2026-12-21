"""Exercise actual dedicated-server behavior with a fresh MTB queue, without desktop automation."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"sdk-python"))
from mtb import Bridge, BridgeError, canonical, loads
from mtb.store import Store
from mtb.protocol import ASSERTIONS, valid_id


def check(ok, *message):
    if not ok:
        raise AssertionError(message)


def summary(bridge,case,verdict,code=None,state="FINISHED"):
    ticket=bridge.run(case)
    second=bridge.run(case)
    task=ticket["taskId"]
    check(not ticket["duplicate"] and second["duplicate"] and second["sha256"]==ticket["sha256"],task,"duplicate")
    result=bridge.wait(task,timeout=case["limits"]["seconds"]+30)
    diff=result["firstDifference"] or {}
    print(task,result["state"],result["verdict"],result["assertions"],diff.get("code",""),flush=True)
    check(result["sha256"]==ticket["sha256"] and result["worldSession"]==case["worldSession"],task,"identity")
    check(result["state"]==state and result["verdict"]==verdict and (not code or diff.get("code")==code),
          task,diff)
    if verdict=="PASS":
        assertions=[s["id"] for s in case["steps"] if s["op"] in ASSERTIONS]
        check(assertions and result["assertions"]==len(assertions) and
              all(result["results"][key]["passed"] is True for key in assertions), task,"assertion receipts")
    if verdict in ("PASS", "OBSERVED"):
        check(result["firstDifference"] is None and result["completed"]==len(case["steps"])
              and set(result["results"])=={s["id"] for s in case["steps"]},task,"incomplete execution")
        if verdict=="OBSERVED":
            check(result["assertions"]==0 and not any(s["op"] in ASSERTIONS for s in case["steps"]),
                  task,"observation cannot include assertions")
    if state=="FINISHED":
        check(bridge.export(task)==case, task,"recording")
    if state=="FINISHED" and code:
        prefix=bridge.reproduction(task)
        check(prefix.scenario["steps"][-1]["id"]==diff["step"],task,"failed prefix")
    events=list(bridge.events(task))
    check(events[-1]["type"]==state,task,"terminal event")
    if case["requestId"] in ("transfer-001","box-reload","conservation"):
        check(sum(e.get("op")=="player.transfer" and e["type"]=="CONFIRMED" for e in events)==1,
              task,"duplicate transfer")
    if case["requestId"]=="walk-and-power":
        for key in ("unpowered","powered","lost"):
            samples=result["results"][key]["samples"]
            check(all(b["tick"]==a["tick"]+1 for a,b in zip(samples,samples[1:])),key,"dropped timeline tick")
    if case["requestId"]=="swap":
        for key,expected in (("first",3),("second",3),("take",1),("put",1)):
            step=result["results"][key]
            check(step["verifiedAfterClose"] and len(step["receipts"])==expected and
                  all(row["mode"]==2 and row["accepted"] is True for row in step["receipts"]),key,"number-key receipts")
        check(sum(e.get("op")=="player.swap" and e["type"]=="CONFIRMED" for e in events)==4,task,"swap count")
    if case["requestId"]=="swap-no-change":
        evidence=diff["evidence"]
        check(diff.get("step")=="stop" and diff.get("xyz")==[776,80,520]
              and evidence["before"]==evidence["after"] and evidence["transaction"]["receipts"]==[],
              task,"ambiguous exchange was not refused before the first click")
    if case["requestId"]=="negative":
        check(diff.get("xyz")==[872,80,872] and diff["actual"]=="minecraft:air",task,diff)
        check(len(prefix.scenario["steps"])+1 == len(case["steps"]),task,"unexecuted suffix retained")
    if case["requestId"]=="discovery":
        check(all(value["items"] for value in result["results"].values()),task,"empty registry")
    return {k:result[k] for k in ("taskId","state","verdict","sha256","assertions","elapsedMs","firstDifference")}


def bypass(bridge,root,session,run):
    """Fixed negative vectors verify enforcement by the mod even without the SDK."""
    store=Store(root)
    safe=[896,80,896]
    case=loads((ROOT/"scenarios/box.json").read_bytes())
    owner=case["actor"]
    case.update(runId=run,worldSession=session,requires=[],limits={**case["limits"],"maxChunks":2})
    write={"id":"place","op":"world.set","at":safe,"block":"minecraft:stone","load":True}
    items=[]
    for request,code,extras,last in [
        ("foreign","STALE_SESSION",{"worldSession":"qa-session-01"},[]),
        ("bounds","OUT_OF_BOUNDS",{},[{**write,"id":"outside","at":[2048,80,897]}]),
        ("path","INVALID_SCENARIO",{"file":"local.txt"},[]),
        ("denied","PERMISSION_DENIED",{"actor":{**owner,"id":"observer"}},[]),
        ("malformed","INVALID_SCENARIO",{},[{"op":"world.get","at":safe,"id":"obs","unexpected":19}]),
        ("unavailable","UNSUPPORTED",{"requires":["absent:field"]},[]),
        ("badop","UNSUPPORTED",{},[{"op":"example.unavailable","id":"absent"}]),
    ]:
        task=run+"."+request
        data=canonical({**case,"requestId":request,"steps":[write,*last],**extras})
        check(store.publish(task,data),task,"pre-existing request")
        store.marker(task)
        result=bridge.wait(task,timeout=20)
        check(result["state"]=="REJECTED" and result["verdict"]==("UNSUPPORTED" if code=="UNSUPPORTED" else "BLOCKED")
              and result["firstDifference"]["code"]==code and result["completed"]==0 and
              result["sha256"]==hashlib.sha256(data).hexdigest(),task,result)
        check(not any(e["type"]=="INTENT" for e in bridge.events(task)),task,"intent before rejection")
        print(task,result["state"],code,flush=True)
        items.append({"taskId":task,"state":"REJECTED","code":code,"sha256":result["sha256"]})
    read={**case,"requestId":"untouched","steps":[{"id":"load","op":"world.load","at":safe},
            {"id":"cell","op":"world.get","at":safe},
            {"id":"clear","op":"assert.equal","field":"cell.block","expected":"minecraft:air"}]}
    items.append(summary(bridge,read,"PASS"))
    return items


def run(args, audit):
    bridge=Bridge(args.root)
    status=bridge.status()
    check(status["ready"] and status["writes"] and status["world"]=="MTB_Test", "No active test world")
    session=status["worldSession"]
    audit.update(worldSession=session,jarSha256=status["jarSha256"],adapters=status["adapters"])
    def execute(name, verdict="PASS", code=None):
        data=loads((ROOT/"scenarios"/(name+".json")).read_bytes())
        data.update(worldSession=session,runId=args.run_id)
        audit["cases"].append(summary(bridge,data,verdict,code))
    if args.restore_from:
        execute("actors/box-readback")
        execute("world/readback")
        origin=Bridge(args.restore_from)
        target=bridge.replay(args.original_id+".negative",args.run_id,"reproduced",world_session=session,
                             through_failure=True,source=origin)
        after=bridge.wait(target["taskId"],timeout=60)
        before=origin.report(args.original_id+".negative")
        check(after["verdict"]==before["verdict"]=="FAIL" and
              after["firstDifference"]==before["firstDifference"],"Failure did not reproduce")
        audit["replayed"]={"taskId":target["taskId"],"sameDifference":True,"verdict":after["verdict"],
                           "source":before["taskId"],"sourceSession":before["worldSession"]}
    else:
        for name in ("box","actors/box-reload","actors/box-readback","actors/race","actors/race-denied",
                     "actors/partial-reconnect","actors/teams","actors/teams-after","actors/tool-use",
                     "actors/fake-box","actors/deny-interaction","blueprint/small","blueprint/wrong-state",
                     "world/readback","world/walk-and-power","world/conservation","actors/swap",
                     "blueprint/walk-heights"):
            execute(name)
        if all(key in status["capabilities"] for key in ("sample:slots","sample:burn_remaining","sample:cooking")):
            execute("sample/series")
            execute("sample/series-timeout","BLOCKED","CONDITION_TIMEOUT")
            last=audit["cases"][-1]
            diff=last["firstDifference"]
            check(diff["xyz"]==[824,80,808] and diff["observed"]["value"] is False
                  and diff["window"]["samples"]==5 and diff["window"]["longest"]==0,
                  "unexpected timeout evidence",diff)
        else:
            audit["series"]="UNSUPPORTED"
        execute("world/discovery","OBSERVED")
        for name,code in (("actors/insufficient","INSUFFICIENT_ITEMS"),("actors/obstructed","NO_LINE_OF_SIGHT"),
                          ("actors/swap-no-change","NO_CHANGE"),("blueprint/walk-limit","SEARCH_LIMIT"),
                          ("blueprint/walk-unloaded","CHUNK_UNLOADED"),
                          ("blueprint/shortage","MATERIAL_SHORTAGE"),("world/unloaded","CHUNK_UNLOADED"),
                          ("world/unknown","UNKNOWN_BLOCK"),("world/timeout","CONDITION_TIMEOUT")):
            execute(name,"BLOCKED",code)
        execute("world/negative","FAIL","ASSERTION_FAILED")
        execute("world/check-failure")
        audit["rejected"]=bypass(bridge,args.root,session,args.run_id)
        command=[sys.executable,"-B",str(ROOT/"tests/actors/live_guards.py"),"--submit",str(args.root),
                 "--run-id",args.run_id+"-guards"]
        process=subprocess.run(command,capture_output=True,text=True,timeout=240)
        print(process.stdout,flush=True)
        if process.stderr:
            print(process.stderr,file=sys.stderr)
        process.check_returncode()
        audit["guards"]=[json.loads(line) for line in process.stdout.splitlines()]
        check(len(audit["guards"])==7,"missing actor guard")
    audit["matched"]=True


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--restore-from",type=Path)
    parser.add_argument("--original-id",default="baseline")
    args=parser.parse_args()
    if not valid_id(args.run_id) or not args.restore_from and not valid_id(args.run_id+"-guards"):
        parser.error("Use a valid run ID with space for the -guards suffix")
    audit={"startedMs":int(time.time()*1000),"cases":[],"matched":False}
    with args.out.open("x",encoding="utf-8") as output:
        try:
            run(args,audit)
        finally:
            audit["endedMs"]=int(time.time()*1000)
            json.dump(audit,output,indent=2,ensure_ascii=False)
