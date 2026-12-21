"""Private temporary queues for protocol tests only. Never starts or simulates a game."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = [str(REPO / folder) for folder in ("sdk-python", "mcp-server")]
sys.path[:0] = SOURCE

from mtb import Bridge, BridgeError, canonical, loads
from mtb.protocol import MAX_LIMITS, digest

BOX = REPO / "scenarios/box.json"
TASK = "box-001.transfer-001"
FRAME = "screens.capture"
OBSERVATION = "offline.observation"


def sample_status(**fields):
    return {
        "protocol": "1.0", "worldSession": "qa-session-01", "state": "READY", "writes": True,
        "actors": [{"id": "alice", "kinds": ["server_actor", "fake_player"], "write": True},
                   {"id": "bob", "kinds": ["server_actor"], "write": True},
                   {"id": "viewer", "kinds": ["real_client"], "write": True},
                   {"id": "observer", "kinds": ["server_actor"], "write": False}],
        "bounds": {"min": [-64, 0, -64], "max": [1023, 255, 1023]}, "limits": MAX_LIMITS.copy(),
        "heartbeatMs": int(time.time() * 1000), "tick": 100, "currentTask": None,
        "capabilities": list(loads((REPO / "protocol/actions.json").read_bytes())),
        "adapters": {}, "mods": {}, "source": "offline-transport", **fields,
    }


def setup_queue(root):
    (root / "status.json").write_bytes(canonical(sample_status()))


def complete(root: Path, task=TASK, **fields) -> Path:
    req = loads((root / "requests" / (task + ".json")).read_bytes())
    directory = root / "runs" / task
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "scenario.json").write_bytes(canonical(req))
    (directory / "environment.json").write_bytes(canonical({"source": "offline-transport"}))
    (directory / "world-diff.json").write_bytes(canonical({"differences": 0}))
    (directory / "report.md").write_text("# 离线传输样例\n", encoding="utf-8")
    (directory / "events.jsonl").write_bytes(b"".join(
        canonical({"seq": i, "tick": i, "type": "sample"}) + b"\n" for i in range(1, 4)
    ))
    summary = {"protocol": "1.0", "taskId": task, "runId": req["runId"], "requestId": req["requestId"],
               "worldSession": req["worldSession"], "state": "FINISHED", "verdict": "OBSERVED",
               "assertions": 0, "source": "offline-transport", "results": {}, "sha256": digest(canonical(req)),
               "firstDifference": None, **fields}
    marker = directory / "temporary"
    marker.write_bytes(canonical(summary))
    marker.replace(directory / "summary.json")
    return directory


def pixel_sample(*, pixels=b"\0\xff\0\0\0\xff\0", extra=b""):
    """Two RGB pixels for transport tests. No game image, account or display access."""
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    header = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def frame_evidence(root: Path, *, gui=False, legacy=False, raw=None, client_extra=None,
                   server_extra=None, image_extra=None, summary_extra=None, step_extra=None):
    """Temporary protocol fixture, deliberately OBSERVED. Values do not assert gameplay."""
    raw = pixel_sample() if raw is None else raw
    request = loads(BOX.read_bytes())
    actor = {"id": "viewer", "kind": "real_client"}
    options = {} if legacy else ({"gui": True} if gui else {"thirdPerson": 1, "fov": 40})
    step = {"id": "still", "op": "client.capture", **options, **(step_extra or {})}
    request.update(runId="screens", requestId="capture", actor=actor, requires=["client.capture"], steps=[step])
    (root / "requests").mkdir(exist_ok=True)
    (root / "requests" / (FRAME + ".json")).write_bytes(canonical(request))
    window = 3 if gui else 0
    view, fov = options.get("thirdPerson", 0), options.get("fov", 70)
    image = {"path": "visual/still.png", "bytes": len(raw), "sha256": digest(raw), **(image_extra or {})}
    client = {"image": image, "clientTick": 30, "width": 2, "height": 1, "hudHidden": not gui,
              "thirdPerson": view, "fov": fov, "privateText": "excluded"}
    if not legacy:
        client.update(gui=gui, restored=True, settledFrames=2, thirdPersonView=view, windowId=window)
    if gui:
        client.update(screenClass="GuiChest", before={"hudHidden": False, "thirdPerson": view, "fov": fov})
    client.update(client_extra or {})
    server = {"tick": 100, "windowId": window, **(server_extra or {})}
    result = {"source": "network_client", "client": client, "server": server}
    fields = {"actor": "viewer", "actorKind": "real_client", "mode": "real_ticks", "completed": 1,
              "evidence": ["visual", "scenario.json", "events.jsonl", "environment.json"],
              "results": {"still": result}, **(summary_extra or {})}
    directory = complete(root, FRAME, **fields)
    (directory / "visual").mkdir(exist_ok=True)
    (directory / "visual/still.png").write_bytes(raw)
    env = {"source": "offline-transport", "mode": "real_ticks", "side": "dedicated_server",
           "worldSession": request["worldSession"], "adapters": {"client": "0.1.0"}}
    (directory / "environment.json").write_bytes(canonical(env))
    base = {"runId": "screens", "requestId": "capture", "actor": "viewer", "actorKind": "real_client",
            "step": "still", "op": step["op"], "tick": 100}
    (directory / "events.jsonl").write_bytes(
        canonical({**base, "type": "INTENT", "seq": 1, "data": {"mode": "observe"}}) + b"\n" +
        canonical({**base, "type": "CONFIRMED", "seq": 2, "data": result}) + b"\n"
    )
    return directory


def reproduction_fixture(root: Path, *, task="offline.failure", change=None, summary_extra=None):
    """A synthetic, terminal application error with a two-step prefix and omitted later steps."""
    scene = loads(BOX.read_bytes())
    scene["runId"], scene["requestId"] = task.split(".")
    (root / "requests").mkdir(exist_ok=True)
    (root / "requests" / (task + ".json")).write_bytes(canonical(scene))
    prefix = {**scene, "steps": scene["steps"][:2]}
    if change:
        change(prefix)
    raw = canonical(prefix) + b"\n"
    fields = {"verdict": "BLOCKED", "firstDifference": {"step": "move", "code": "NO_LINE_OF_SIGHT"},
              "completed": 1, "evidence": ["scenario.json", "repro.json", "events.jsonl"],
              "reproSha256": digest(raw), **(summary_extra or {})}
    directory = complete(root, task, **fields)
    (directory / "repro.json").write_bytes(raw)
    return directory


def observation_fixture(root: Path, *, steps=None, results=None, status=None):
    """Synthetic RunLog/Engine evidence only. The reader may have writes enabled."""
    env = {**(status or sample_status()), "mode": "real_ticks", "side": "dedicated_server"}
    steps = steps or [
        {"id": "blocks", "op": "discover", "kind": "blocks", "namespace": "minecraft", "limit": 1},
        {"id": "point", "op": "world.scan", "at": [15, 80, 8], "size": [2, 1, 1]},
    ]
    results = results or {
        "blocks": {"source": "server_registry", "kind": "blocks", "namespace": "minecraft",
                   "items": [{"key": "minecraft:stone"}], "offset": 0, "limit": 1, "total": 2, "nextOffset": 1},
        "point": {"source": "server_world", "origin": [15, 80, 8], "size": [2, 1, 1], "volume": 2,
                  "order": "YZX", "unloaded": 1, "complete": False, "firstDifference": None,
                  "cells": [{"xyz": [15, 80, 8], "loaded": False, "kind": "unloaded"},
                            {"xyz": [16, 80, 8], "loaded": True, "tile": True, "block": "minecraft:chest",
                             "meta": 2, "arbitrary": "never include this game string"}]},
    }
    request = loads(BOX.read_bytes())
    request.update(runId="offline", requestId="observation", requires=[], steps=steps,
                   worldSession=env["worldSession"], limits=MAX_LIMITS.copy())
    (root / "requests").mkdir(exist_ok=True)
    raw = canonical(request)
    (root / "requests" / (OBSERVATION + ".json")).write_bytes(raw)
    directory = complete(root, OBSERVATION, evidence=["scenario.json", "events.jsonl", "environment.json"],
                         results=results, completed=len(results), mode="real_ticks", actor="alice",
                         actorKind="server_actor")
    (directory / "environment.json").write_bytes(canonical(env))
    base = {"runId": "offline", "requestId": "observation", "actor": "alice", "actorKind": "server_actor"}
    records = [{**base, "type": "RECEIVED", "data": {"sha256": digest(raw)}}]
    for step in steps:
        info = {**base, "step": step["id"], "op": step["op"]}
        records.extend([
            {**info, "type": "INTENT", "data": {"mode": "observe", "at": step.get("at")}},
            {**info, "type": "PROGRESS", "data": {"processed": 1}},
            {**info, "type": "CONFIRMED", "data": results[step["id"]]},
        ])
    records.append({**base, "type": "FINISHED", "data": {"verdict": "OBSERVED", "firstDifference": None}})
    (directory / "events.jsonl").write_bytes(
        b"".join(canonical({**row, "seq": i, "tick": i}) + b"\n" for i, row in enumerate(records, 1)))
    return directory


@contextmanager
def echo_observation(root: Path):
    """Echo a read-only request as its own test receipt. Does not provide a game result."""
    def worker():
        end = time.monotonic() + 8
        while time.monotonic() < end:
            ready = next((root / "inbox").glob("observe.*.ready"), None)
            if ready:
                task = ready.stem
                request = loads((root / "requests" / (task + ".json")).read_bytes())
                ready.unlink()
                complete(root, task, results={"read": {"echo": request["steps"][0]}})
                return
            time.sleep(0.01)
        raise AssertionError("no query submitted")

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker)
        yield
        future.result(timeout=10)


def environment():
    return {"PYTHONPATH": os.pathsep.join(SOURCE), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}


def cli(root, *args, data=b""):
    return subprocess.run([sys.executable, "-B", "-m", "mtb", "--root", str(root), *args],
                          input=data, capture_output=True, env={**os.environ, **environment()}, timeout=15)


class QueueTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        setup_queue(self.root)
        self.bridge = Bridge(self.root)
        self.box = loads(BOX.read_bytes())

    def status(self, **fields):
        (self.root / "status.json").write_bytes(canonical(sample_status(**fields)))

    def error(self, code, call, *args, **kwargs):
        with self.assertRaises(BridgeError) as caught:
            call(*args, **kwargs)
        self.assertEqual(code, caught.exception.code, caught.exception.as_dict())
        return caught.exception.as_dict()
