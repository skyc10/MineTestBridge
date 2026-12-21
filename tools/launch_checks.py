"""Bounded local prerequisites. Never listen, connect to a game or install dependencies."""
from __future__ import annotations

import argparse
import errno
import json
import os
import re
import socket
import subprocess
import sys
import time


PORT_EXITS = {"PORT_BUSY": 75, "PORT_BIND_FAILED": 76}
DEFAULT_PORT_WAIT = 75
REFERENCE_MCP = "1.30.0"


class Blocked(ValueError):
    def __init__(self, check, receipt, code, message):
        self.check, self.receipt, self.code = check, receipt, code
        receipt.update(status="BLOCKED", code=code)
        super().__init__(f"{code}: {message}")


def port_option(parser):
    def bounded(value):
        seconds = int(value)
        if not 0 <= seconds <= 120:
            raise argparse.ArgumentTypeError("expected 0..120 seconds")
        return seconds

    parser.add_argument("--port-wait", type=bounded, default=DEFAULT_PORT_WAIT, metavar="SECONDS",
                        help="Wait for the loopback port on EADDRINUSE only (0..120, default %(default)s)")


def port_check(port, seconds, notify=None):
    """Test the designated IPv4 loopback address without SO_REUSEADDR or a listener."""
    if type(port) is not int or not 1024 <= port <= 65535 or type(seconds) is not int or not 0 <= seconds <= 120:
        raise ValueError("Invalid loopback port or wait budget")
    host = "127.0.0.1"
    result = {"host": host, "port": port, "waitSeconds": seconds, "attempts": 0}
    start = time.monotonic()
    while True:
        result["attempts"] += 1
        binding = False
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                binding = True
                probe.bind((host, port))
                binding = False
        except OSError as exc:
            elapsed = time.monotonic() - start
            result.update(waitMs=round(elapsed * 1000), errno=getattr(exc, "winerror", None) or exc.errno)
            if not binding or result["errno"] not in (errno.EADDRINUSE, 10048):
                raise Blocked("portCheck", result, "PORT_BIND_FAILED",
                              f"cannot bind {host}:{port}, check local port policy (errno {result['errno']})") from None
            remaining = seconds - elapsed
            if remaining <= 0 or result["attempts"] > seconds:
                raise Blocked("portCheck", result, "PORT_BUSY",
                              f"{host}:{port} still in use, retry the same instance later with a new run ID") from None
            if notify and result["attempts"] == 1:
                notify({**result, "status": "WAITING"})
            time.sleep(max(0, min(1, start + seconds - time.monotonic())))
        else:
            result.pop("errno", None)
            return {**result, "status": "AVAILABLE", "waitMs": round((time.monotonic() - start) * 1000)}


# Run these imports in the actual interpreters. lab.py itself has modified sys.path and loaded
# the source SDK, which cannot establish that the isolated wheel interpreter can import it.
_CLIENT = """
import sys
if sys.path and sys.path[0] == "":
    sys.path[0] = sys.argv[1]
import json
from importlib.metadata import version
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult
if not (callable(stdio_client) and callable(StdioServerParameters)
        and all(callable(getattr(ClientSession, k, None)) for k in ("initialize", "list_tools", "call_tool"))
        and CallToolResult(content=[], structuredContent={"ok": True}).structuredContent == {"ok": True}):
    raise SystemExit(2)
print(json.dumps({"sdkVersion": version("mcp")}))
"""
_SERVER = """
import json, sys, tomllib
from importlib.metadata import version
from pathlib import Path
import mtb
from mtb_mcp.__main__ import main, TOOLS
from mtb.protocol import _actions
required = {"mtb_status", "mtb_run", "mtb_result", "mtb_cancel", "mtb_explore", "mtb_snapshot",
            "mtb_discover", "mtb_report", "mtb_image"}
if not callable(main) or not _actions() or not required <= {t["name"] for t in TOOLS}:
    raise SystemExit(2)
if sys.flags.isolated:
    sdk, endpoint = version("minetestbridge"), version("minetestbridge-mcp")
else:
    sdk, endpoint = (tomllib.loads((Path(sys.argv[1])/d/"pyproject.toml").read_text(encoding="utf-8"))
                     ["project"]["version"] for d in ("sdk-python", "mcp-server"))
print(json.dumps({"bridgeVersion": mtb.__version__, "packageVersion": sdk, "serverVersion": endpoint}))
"""


def mcp_check(base, installed, expected):
    result = {"installed": installed is not None, "expectedVersion": expected}
    client_help = ("export PYTHONPATH to the official MCP SDK directory for the outer lab interpreter "
                   f"or use an environment with the official SDK (tested with mcp {REFERENCE_MCP})")
    server_help = (f"use --installed with a Python environment containing both MTB {expected} wheels "
                   "and verify it with -IB -m mtb --version" if installed is not None else
                   f"check the matching {expected} sdk-python, mcp-server and protocol sources")

    def probe(role, cmd, fields, hint, env=None):
        try:
            child = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
            data = json.loads(child.stdout) if child.returncode == 0 else None
            if (not isinstance(data, dict) or set(data) != set(fields)
                    or not all(isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,63}", v)
                               for v in data.values())):
                raise ValueError("invalid version receipt")
            result.update(data)
        except subprocess.TimeoutExpired:
            raise Blocked("mcpPreflight", result, f"MCP_{role}_TIMEOUT", hint) from None
        except (OSError, ValueError):
            # Child stderr can contain local paths. Preserve just the action and diagnostic code.
            raise Blocked("mcpPreflight", result, f"MCP_{role}_UNAVAILABLE", hint) from None

    probe("CLIENT", [sys.executable, "-B", "-c", _CLIENT, str(base/"tests/live")],
          ("sdkVersion",), client_help)
    if result["sdkVersion"] != REFERENCE_MCP:
        result.update(warning="MCP_SDK_NOT_REFERENCE", referenceVersion=REFERENCE_MCP)
    env = {**os.environ, "PYTHONUTF8": "1"}
    if installed is None:
        env["PYTHONPATH"] = os.pathsep.join(map(str, (base/"sdk-python", base/"mcp-server")))
    fields = ("bridgeVersion", "packageVersion", "serverVersion")
    probe("SERVER", [sys.executable if installed is None else str(installed),
                     "-B" if installed is None else "-IB", "-c", _SERVER, str(base)], fields, server_help, env)
    if any(result[key] != expected for key in fields):
        raise Blocked("mcpPreflight", result, "MCP_SERVER_VERSION", server_help)
    return {**result, "status": "READY"}
