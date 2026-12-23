"""Official Python MCP client -> stdio MTB -> live isolated dedicated server. No emulator."""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


async def verify(args, audit):
    input_scene = json.loads((ROOT/"scenarios/acceptance.json").read_bytes())
    params = StdioServerParameters(command=args.server_python, args=["-IB" if args.installed else "-B","-m","mtb_mcp","--root",str(args.root.resolve())],
                                  env={"PYTHONUTF8":"1", **({} if args.installed else {
                                      "PYTHONPATH":os.pathsep.join(map(str,[ROOT/"sdk-python",ROOT/"mcp-server"]))})})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read,write) as session:
            init = await session.initialize()
            check(init.serverInfo.name == "MineTestBridge" and init.serverInfo.version == "1.0.0","Unexpected server")
            audit["bridgeVersion"] = init.serverInfo.version
            audit["mcpVersion"] = init.protocolVersion
            audit["catalog"] = sorted(t.name for t in (await session.list_tools()).tools)

            async def tool(tool_name, *, failure=False, **fields):
                start = time.monotonic()
                audit["inFlight"] = {"name":tool_name}
                if "batch" in fields:
                    audit["inFlight"]["taskIds"] = [c["scenario"]["runId"] + "." + c["scenario"]["requestId"]
                                                    for c in fields["batch"]]
                elif tool_name == "mtb_run":
                    body = fields["scenario"]
                    audit["inFlight"]["taskId"] = body["runId"] + "." + body["requestId"]
                response = await session.call_tool(tool_name, arguments=fields)
                data = json.loads(response.content[0].text)
                check(data == response.structuredContent, "MCP JSON and structured result disagree")
                audit["calls"].append({"name":tool_name, "elapsedMs":round((time.monotonic()-start)*1000),
                                       "taskId":data.get("taskId"), "verdict":data.get("verdict"),
                                       "error":data.get("error")})
                if "batch" in fields and "tasks" in data:
                    audit.setdefault("batches", []).append(data)
                check(response.isError == failure, (tool_name,str(data)[:500]))
                del audit["inFlight"]
                return data

            status = await tool("mtb_status")
            check(status["ready"] and status["writes"] and status["world"] == "MTB_Test", "No live isolated server")
            check(status["mods"]["minetestbridge"] == init.serverInfo.version, "Mismatched bridge versions")
            audit["environment"] = {k:status[k] for k in ("worldSession","minecraft","forge","java","jarSha256","adapters")}
            scene = {**input_scene,"worldSession":status["worldSession"],"runId":args.run_id}
            result = await tool("mtb_run",scenario=scene,waitSeconds=60,strictCapabilities=True)
            task = result["taskId"]
            if not result["done"]:
                result = await tool("mtb_result",taskId=task,waitSeconds=60)
            check(result["done"] and result["verdict"]=="PASS",str(result.get("firstDifference"))[:500])
            check(result["assertions"]==10, "Expected 10 independent assertions")
            check(result["results"]["disk"]["counts"] == [0,1],"Inventory mismatch")
            audit["scenario"] = {k:result[k] for k in ("taskId","assertions","verdict","sha256","elapsedMs")}
            audit["scenario"]["callsThroughResult"] = len(audit["calls"])
            audit["scenario"]["errorXYZ"] = result["results"]["damaged"]["firstDifference"]["xyz"]
            duplicate = await tool("mtb_run",scenario=scene)
            check(duplicate["duplicate"] and duplicate["sha256"] == result["sha256"],"Request identity")
            conflict = await tool("mtb_run",failure=True,scenario={**scene, "steps":scene["steps"][:3]})
            check(conflict["error"]["code"]=="REQUEST_CONFLICT","Modified request accepted")
            page = await tool("mtb_result",taskId=task,cursor=0,limit=1)
            check(page["done"] and page["hasMore"] and page["nextCursor"]==1,"Event cursor")
            all_events = []
            cursor = 0
            while True:
                page = await tool("mtb_result",taskId=task,cursor=cursor,limit=100)
                all_events.extend(page["events"])
                if not page["hasMore"]:
                    break
                cursor = page["nextCursor"]
            check(sum(e.get("step")=="transfer" and e["type"]=="CONFIRMED" for e in all_events)==1,
                  "Expected exactly one confirmed transfer")
            report = await tool("mtb_report",taskId=task,name="world-diff.json")
            check(report["data"]["scans"]["damaged"]["firstDifference"]["xyz"] == [707,80,709],
                  "Missing precise fault location")
            saved = await tool("mtb_report",taskId=task,name="scenario.json")
            check(saved["data"]==scene,"Cannot replay exact scene")
            note = await tool("mtb_report",taskId=task,name="report.md")
            check("PASS" in note["data"],"Missing Markdown result")
            denial = await tool("mtb_image",failure=True,taskId=task,stepId="transfer")
            check(denial.get("error"),"An inventory operation cannot yield a framebuffer")
            if args.image_task:
                await verify_image(session,args.root,args.image_task,args.step,audit)
            watch = await tool("mtb_snapshot",at=[712,80,712],size=[1,1,1],timeoutSeconds=30)
            check(watch["verdict"]=="OBSERVED" and watch["results"]["read"]["cells"][0]["block"]=="minecraft:chest",
                  "Expected a real loaded chest")
            # The chest and its expected inventory are specified by the independent acceptance fixture.
            follow = await tool("mtb_explore",sourceTask=watch["taskId"],follow=["tile:read:0"])
            check(not follow["automaticSubmission"] and follow["observationOnly"],"Unexpected automatic submission")
            tile = await tool("mtb_run",scenario=follow["scenario"],waitSeconds=60,strictCapabilities=True)
            check(tile["verdict"]=="OBSERVED" and not tile["assertions"],"Observed tile is not a test oracle")
            tile_id = follow["scenario"]["steps"][0]["id"]
            checks = {tile_id+".size":27,tile_id+".block":"minecraft:chest",
                      tile_id+".slots.0.item":"minecraft:stone",tile_id+".slots.0.count":1}
            repeat = await tool("mtb_explore",sourceTask=tile["taskId"],
                                expectations={"source":"acceptance-v1","checks":checks})
            checked = await tool("mtb_run",scenario=repeat["scenario"],waitSeconds=60,strictCapabilities=True)
            check(checked["verdict"]=="PASS" and checked["assertions"]==4,"Independent chest contract failed")
            audit["exploration"]={"snapshot":watch["taskId"],"tile":tile["taskId"],"checked":checked["taskId"],
                                  "expected":repeat["expectations"],"assertions":checked["assertions"]}
            found = await tool("mtb_discover",namespace="minecraft",kind="items",limit=4,timeoutSeconds=30)
            check(found["verdict"]=="OBSERVED" and len(found["results"]["read"]["items"])==4, "Live registry")
            plan = await tool("mtb_explore",namespace="minecraft",at=[712,80,712],limit=3)
            observe = await tool("mtb_run",scenario=plan["scenario"],waitSeconds=60)
            check(observe["verdict"]=="OBSERVED" and not observe["assertions"], "Observation judged as a test")
            cancel = {**scene,"requestId":"cancel","steps":[{"id":"hold","op":"wait.ticks","ticks":400}]}
            pending = await tool("mtb_run",scenario=cancel)
            await tool("mtb_cancel",taskId=pending["taskId"])
            await tool("mtb_cancel",taskId=pending["taskId"])
            stopped = await tool("mtb_result",taskId=pending["taskId"],waitSeconds=30)
            check(stopped["state"]=="CANCELLED" and stopped["verdict"]=="BLOCKED","Cancellation ineffective")
            await verify_batches(tool, args, scene)
            check({c["name"] for c in audit["calls"]} == set(audit["catalog"]),"Untested advertised MCP tool")
    audit["verdict"]="PASS"
    print(json.dumps(audit["scenario"],ensure_ascii=False),len(audit["catalog"]),"live MCP tools PASS")


async def verify_batches(tool, args, scene):
    # Re-read the same acceptance chest, with predeclared requirements independent of observations.
    prefix = "batch-" + hashlib.sha256(args.run_id.encode()).hexdigest()[:32]
    read = dict(id="box", op="observe.tile", at=[712,80,712])
    def cases(run):
        first = {**scene, "runId":run, "actor":{"id":"observer","kind":"server_actor"},
                 "requires":["observe.tile"], "requestId":"inspect", "steps":[read]}
        second = {**first, "requestId":"check", "steps":[read,
                  dict(id="item",op="assert.equal",field="box.slots.0.item",expected="minecraft:stone"),
                  dict(id="count",op="assert.equal",field="box.slots.0.count",expected=1)]}
        return [dict(scenario=first,expected="OBSERVED"),
                dict(scenario=second,expected="PASS",after=["inspect"])]
    normal = cases(prefix)
    result = await tool("mtb_run", batch=normal, waitSeconds=30)
    check(result["status"]=="MATCHED" and result["matched"] and not result["quarantined"]
          and [(t["verdict"],t["assertions"]) for t in result["tasks"]]==[("OBSERVED",0),("PASS",2)],
          "Dependent batch mismatch: " + str(result)[:1000])
    # Deliberately mismatch a read-only verdict. The second ID must never reach the queue.
    negative = cases(prefix+"-stop")
    negative[0].update(expected="BLOCKED",code="CHUNK_NOT_LOADED")
    result = await tool("mtb_run", batch=negative, waitSeconds=30)
    attempt, skipped = result["tasks"]
    check(result["status"]=="STOPPED" and result["reason"]=="UNEXPECTED_RESULT"
          and result["quarantined"] and not result["matched"] and attempt["verdict"]=="OBSERVED"
          and result["stoppedAt"]==attempt["taskId"] and skipped["state"]=="NOT_RUN"
          and skipped["submitted"] is False and "verdict" not in skipped
          and not (args.root/"requests"/(skipped["taskId"]+".json")).exists()
          and not (args.root/"runs"/skipped["taskId"]).exists(), "Batch failed to stop")


async def verify_image(session, root, task, step, audit):
    start = time.monotonic()
    result = await session.call_tool("mtb_image",arguments={"taskId":task,"stepId":step})
    check(not result.isError and result.content[0].type == "image", "Native MCP image expected")
    meta = result.structuredContent
    check(meta == json.loads(result.content[1].text) and meta["taskId"] == task and meta["stepId"] == step,
          "MCP image metadata mismatch")
    raw = base64.b64decode(result.content[0].data,validate=True)
    check(result.content[0].mimeType == "image/png" and hashlib.sha256(raw).hexdigest()==meta["sha256"]
          and raw == (root/"runs"/task/"visual"/(step+".png")).read_bytes(), "MCP image bytes mismatch")
    audit["calls"].append({"name":"mtb_image","elapsedMs":round(1000*(time.monotonic()-start)),"metadata":meta})
    audit["screenshots"] += 1


async def verify_archived(args, audit):
    """Interop with a stopped instance using only the signed-off report files."""
    params = StdioServerParameters(command=args.server_python, args=["-IB" if args.installed else "-B","-m","mtb_mcp","--root",str(args.root.resolve())],
                                   env={"PYTHONUTF8":"1",**({} if args.installed else {
                                       "PYTHONPATH":os.pathsep.join(map(str,[ROOT/"sdk-python",ROOT/"mcp-server"]))})})
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            init = await session.initialize()
            check(init.serverInfo.name=="MineTestBridge", "Unexpected server")
            audit["bridgeVersion"] = init.serverInfo.version
            audit["mcpVersion"] = init.protocolVersion
            for step in args.step.split(","):
                await verify_image(session,args.root,args.image_task,step,audit)
    audit["verdict"]="PASS"
    print(args.image_task,audit["screenshots"],"native MCP images PASS")


async def execute(args):
    """Reserve evidence before starting. Never repeat a game action after a transport failure."""
    audit = {"client":"mcp", "sdkVersion":version("mcp"), "calls":[], "screenshots":0, "verdict":"NOT_RUN",
             "installed":args.installed, "startedMs":int(time.time()*1000)}
    with args.output.open("x", encoding="utf-8") as out:
        try:
            action = verify_archived if args.images_only else verify
            await asyncio.wait_for(action(args, audit), timeout=240)
        except BaseException as exc:
            audit.update(verdict="BLOCKED", error=type(exc).__name__)
            raise
        finally:
            audit["endedMs"] = int(time.time()*1000)
            json.dump(audit,out,ensure_ascii=False,indent=2)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--run-id",default="mcp-live")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--server-python",default=sys.executable)
    parser.add_argument("--installed",action="store_true",help="Use installed wheels instead of source paths")
    parser.add_argument("--image-task",help="Completed camera task in the same root")
    parser.add_argument("--step",default="gui",help="Image ID, or comma-separated image IDs for --images-only")
    parser.add_argument("--images-only",action="store_true")
    args=parser.parse_args()
    if args.images_only and not args.image_task:
        parser.error("--images-only needs --image-task")
    asyncio.run(execute(args))
