"""Optional interop check with the official Python MCP client. Local synthetic records only."""

from __future__ import annotations

import argparse
import asyncio
import base64
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mtb_test_support import (
    BOX, TASK, FRAME, OBSERVATION, complete, echo_observation, environment, frame_evidence,
    observation_fixture, pixel_sample,
    reproduction_fixture, sample_status, setup_queue,
)
from mtb import canonical, loads

NAMES = {
    "mtb_status", "mtb_discover", "mtb_snapshot", "mtb_run",
    "mtb_cancel", "mtb_result", "mtb_report", "mtb_explore", "mtb_image",
}


def check(condition, message):
    if not condition:
        raise AssertionError(message)


async def verify(root: Path, installed_python: str | None):
    setup_queue(root)
    params = StdioServerParameters(command=installed_python or sys.executable,
                                   args=["-IB" if installed_python else "-B", "-m", "mtb_mcp", "--root", str(root)],
                                   env={} if installed_python else environment())
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            check(init.serverInfo.name == "MineTestBridge", "wrong server")
            catalog = await session.list_tools()
            check({t.name for t in catalog.tools} == NAMES, "unexpected tool names")

            async def tool(tool_name, *, failure=False, **args):
                result = await session.call_tool(tool_name, arguments=args)
                check(result.isError == failure, (tool_name, result))
                data = loads(result.content[0].text)
                check(data == result.structuredContent, "text/structuredContent mismatch")
                return data

            status = await tool("mtb_status")
            check(status["ready"], "status")
            plan = await tool("mtb_explore", namespace="minecraft", at=[8, 80, 8])
            check(plan["observationOnly"] and not (root / "requests").exists(), "no exploration writes")
            observation_fixture(root)
            follow = await tool("mtb_explore", sourceTask=OBSERVATION, follow=["tile:point:1", "next:blocks"])
            check(follow["source"]["verdict"] == "OBSERVED" and follow["observationOnly"]
                  and [s["op"] for s in follow["scenario"]["steps"]] == ["observe.tile", "discover"],
                  "verified observation follow-up")
            regression = await tool("mtb_explore", sourceTask=OBSERVATION, archived=True,
                                    expectations={"source": "fixture-v2", "checks": {"point.cells.1.meta": 3}})
            check(regression["expectations"]["origin"] == "external"
                  and regression["scenario"]["steps"][-1]["expected"] == 3, "external test oracle")
            rejected = await tool("mtb_explore", sourceTask=OBSERVATION, follow=["world.set"], failure=True)
            check(rejected["error"]["code"] == "INVALID_REFERENCE" and not (root / "inbox").exists(),
                  "follow-up scope and no automatic submission")
            request = loads(BOX.read_bytes())
            (root/"status.json").write_bytes(canonical(sample_status(
                world="MTB_Test",instance="fixture",side="dedicated_server")))
            invalid = [dict(scenario=request,expected="PASS"),
                       dict(scenario={**request,"requestId":"tail","worldSession":"stale"},expected="PASS")]
            preflight = await tool("mtb_run",batch=invalid,waitSeconds=120,failure=True)
            check(preflight["error"]["code"]=="STALE_SESSION" and preflight["error"]["caseIndex"]==1
                  and not (root/"inbox").exists(), "batch preflight must not submit prefix")
            receipt = await tool("mtb_run", scenario=request)
            check(not receipt["duplicate"] and receipt["taskId"] == TASK, "submit")
            duplicate = await tool("mtb_run", scenario=request)
            check(duplicate["duplicate"], "retry")
            request["steps"][0]["count"] = 2
            collision = await tool("mtb_run", scenario=request, failure=True)
            check(collision["error"]["code"] == "REQUEST_CONFLICT", "ID collision")
            pending = await tool("mtb_result", taskId=TASK)
            check(not pending["done"], "queued")
            cancelled = await tool("mtb_cancel", taskId=TASK)
            check(cancelled["requested"], "cancel")
            complete(root, state="CANCELLED", verdict="BLOCKED")
            first = await tool("mtb_result", taskId=TASK, cursor=0, limit=1)
            check(first["done"] and first["nextCursor"] == 1, "event cursor")
            second = await tool("mtb_result", taskId=TASK, cursor=first["nextCursor"])
            check(second["nextCursor"] == 3 and not second["hasMore"], "event tail")
            evidence = await tool("mtb_report", taskId=TASK, name="report.md")
            check("离线传输样例" in evidence["data"], "Unicode Markdown")
            directory = reproduction_fixture(root)
            prefix = await tool("mtb_report", taskId=directory.name, name="repro.json")
            check(len(prefix["data"]["steps"]) == 2 and prefix["reproduction"]["failureStep"] == "move",
                  "verified failure-prefix report")
            (directory / "repro.json").write_bytes(b"{}")
            damaged = await tool("mtb_report", taskId=directory.name, name="repro.json", failure=True)
            check(damaged["error"]["code"] == "INVALID_REPRO", "reject modified reproduction")
            with echo_observation(root):
                found = await tool("mtb_discover", kind="blocks", namespace="minecraft", limit=3)
            check(found["results"]["read"]["echo"]["kind"] == "blocks", "discover")
            with echo_observation(root):
                snap = await tool("mtb_snapshot", at=[8, 80, 8], size=[1, 1, 1])
            check(snap["results"]["read"]["echo"]["op"] == "world.scan", "snapshot")
            frame_evidence(root, gui=True)
            image = await session.call_tool("mtb_image", arguments={"taskId": FRAME, "stepId": "still"})
            check(not image.isError and len(image.content) == 2, "native capture response")
            png, text = image.content
            check(png.type == "image" and png.mimeType == "image/png"
                  and base64.b64decode(png.data, validate=True) == pixel_sample(), "PNG transfer")
            check(loads(text.text) == image.structuredContent and image.structuredContent["gui"]
                  and "privateText" not in text.text, "bounded capture metadata")
            bad = await tool("mtb_image", taskId=FRAME, stepId="other", failure=True)
            check(bad["error"]["code"] == "CAPTURE_DENIED", "unknown capture denied")
            print(f"MCP Python {version('mcp')} / {init.protocolVersion} / "
                  f"{len(catalog.tools)} tools OK (offline transport only)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-python", help="test a separate installation with this Python executable")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(asyncio.wait_for(verify(Path(directory), args.installed_python), timeout=45))
