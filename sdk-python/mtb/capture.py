"""Verified client.capture evidence. No arbitrary image or desktop access."""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .protocol import DEVICE, BridgeError, canonical, digest, integer
from .store import CAPTURE_MAX, Store, _new_file


@dataclass(frozen=True)
class Capture:
    """Original PNG bytes and bounded fields suitable for returning to an MCP client."""

    data: bytes = field(repr=False)
    metadata: dict

    def save(self, destination: str | Path) -> None:
        """Operator-side export only. Atomically create a new PNG without replacing a file."""
        path = Path(destination).absolute()
        if path.suffix.lower() != ".png" or ":" in path.name or DEVICE.fullmatch(path.name.split(".")[0]):
            raise BridgeError("INVALID_OUTPUT", "choose a new .png file")
        if not _new_file(path, self.data):
            raise BridgeError("OUTPUT_EXISTS", "refusing to overwrite an existing file")


def _check(condition, reason):
    if not condition:
        raise BridgeError("INVALID_CAPTURE", reason)


def _png(data: bytes, width: int, height: int) -> None:
    """Accept only the non-interlaced RGB frame format emitted by the built-in Java writer."""
    _check(data.startswith(b"\x89PNG\r\n\x1a\n"), "invalid PNG signature")
    offset = 8
    stride = 1 + width * 3
    expected = stride * height
    received = 0
    inflater = zlib.decompressobj()
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        _check(end + 4 <= len(data), "truncated PNG chunk")
        checksum = struct.unpack_from(">I", data, end)[0]
        _check(checksum == zlib.crc32(memoryview(data)[offset + 4:end]), "invalid PNG chunk checksum")
        payload = memoryview(data)[offset + 8:end]
        if offset == 8:
            header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
            _check(kind == b"IHDR" and payload == header, "unexpected PNG dimensions or format")
        elif kind == b"IDAT":
            try:
                raw = inflater.decompress(payload, expected - received + 1)
            except zlib.error as exc:
                raise BridgeError("INVALID_CAPTURE", "invalid compressed PNG pixels") from exc
            _check(len(raw) <= expected - received and not inflater.unused_data
                   and not inflater.unconsumed_tail, "unexpected PNG pixel length")
            _check(all(value <= 4 for value in raw[(-received) % stride::stride]), "invalid PNG row filter")
            received += len(raw)
        elif kind == b"IEND":
            _check(size == 0 and end + 4 == len(data) and inflater.eof and received == expected,
                   "incomplete PNG or trailing data")
            return
        else:
            # Ancillary metadata might contain arbitrary text. The built-in writer adds none.
            raise BridgeError("INVALID_CAPTURE", "unexpected PNG chunk")
        offset = end + 4
    raise BridgeError("INVALID_CAPTURE", "missing PNG end")


def _confirmed(store: Store, summary: dict, scene: dict, step_id: str, result: dict) -> None:
    seen = []
    for row, _ in store.journal(summary["taskId"], terminal=True):
        if row.get("step") != step_id or row.get("type") == "PROGRESS":
            continue
        _check(row.get("runId") == scene["runId"] and row.get("requestId") == scene["requestId"]
               and row.get("actor") == scene["actor"]["id"] and row.get("actorKind") == "real_client"
               and row.get("op") == "client.capture", "capture event identity mismatch")
        if row.get("type") == "CONFIRMED":
            _check(canonical(row.get("data")) == canonical(result), "capture event differs from summary")
        seen.append(row.get("type"))
    _check(seen == ["INTENT", "CONFIRMED"], "missing or ambiguous capture confirmation")


def read_capture(store: Store, summary: dict, scene: dict, step_id: str) -> Capture:
    task = summary["taskId"]
    indexed = next(((i, step) for i, step in enumerate(scene["steps"]) if step["id"] == step_id), None)
    if (indexed is None or indexed[1]["op"] != "client.capture" or scene["actor"]["kind"] != "real_client"
            or summary.get("actorKind") != "real_client" or summary.get("actor") != scene["actor"]["id"]
            or summary.get("state") not in ("FINISHED", "CANCELLED", "TIMED_OUT")
            or not integer(summary.get("completed"), indexed[0] + 1, len(scene["steps"]))
            or not isinstance(summary.get("evidence"), list) or "visual" not in summary["evidence"]):
        raise BridgeError("CAPTURE_DENIED", "expected a completed real-client capture step")
    step = indexed[1]
    _check(all(summary.get(key) == scene[key] for key in ("runId", "requestId", "worldSession")),
           "capture session mismatch")
    env = store.report(task, "environment.json")
    _check(env.get("worldSession") == scene["worldSession"] and env.get("mode") == "real_ticks"
           and env.get("side") == "dedicated_server" and isinstance(env.get("adapters"), dict)
           and env["adapters"].get("client"), "missing paired-client evidence")
    results = summary.get("results")
    result = results.get(step_id) if isinstance(results, dict) else None
    _check(isinstance(result, dict) and result.get("source") == "network_client",
           "capture has no network confirmation")
    client, server = result.get("client"), result.get("server")
    _check(isinstance(client, dict) and isinstance(server, dict) and integer(client.get("clientTick"), 1)
           and integer(server.get("tick"), 0), "capture lacks client and server ticks")
    _confirmed(store, summary, scene, step_id, result)

    gui = step.get("gui", False)
    hidden = client.get("hudHidden")
    _check(client.get("gui", False) is gui and type(hidden) is bool and (gui or hidden),
           "unexpected capture mode")
    modern = "gui" in client
    if modern:
        _check(client.get("restored") is True and integer(client.get("settledFrames"), 2)
               and integer(client.get("windowId"), 0, 255), "unconfirmed render state")
    else:
        _check(not ({"gui", "thirdPerson", "fov"} & step.keys()), "missing capture mode confirmation")
    view, fov = client.get("thirdPerson"), client.get("fov")
    _check(integer(view, 0, 2) and integer(client.get("thirdPersonView", view), 0, 2)
           and client.get("thirdPersonView", view) == view
           and type(fov) in (float, int) and 0 < fov < 180, "invalid camera evidence")
    window = server.get("windowId")
    _check(integer(window, 0, 255), "invalid server window")
    if gui:
        _check(window > 0 and integer(client.get("windowId"), 1, 255) and window == client["windowId"]
               and isinstance(client.get("screenClass"), str)
               and re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]{0,127}", client["screenClass"]),
               "unconfirmed GUI capture")
        if "before" in client:
            before = client["before"]
            _check(isinstance(before, dict) and before.get("hudHidden") is hidden
                   and before.get("thirdPerson") == view and before.get("fov") == fov,
                   "GUI camera state changed")
    else:
        _check(window == client.get("windowId", 0) == 0 and view == step.get("thirdPerson", 0)
               and ("fov" not in step or step["fov"] == fov), "unconfirmed world camera")
    width, height = client.get("width"), client.get("height")
    _check(integer(width, 1) and integer(height, 1) and width * height <= 8388608,
           "framebuffer dimensions exceed the capture policy")
    image = client.get("image")
    _check(isinstance(image, dict) and image.get("path") == f"visual/{step_id}.png"
           and integer(image.get("bytes"), 1, CAPTURE_MAX), "invalid capture locator or size")
    raw = store.screenshot(task, step_id, image["bytes"])
    sha = digest(raw)
    _check(image.get("sha256") == sha, "capture SHA-256 mismatch")
    _png(raw, width, height)
    metadata = {"taskId": task, "stepId": step_id, "mimeType": "image/png", "sha256": sha,
                "width": width, "height": height, "bytes": len(raw), "gui": gui, "windowId": window,
                "hudHidden": hidden, "thirdPerson": view, "fov": fov,
                "clientTick": client["clientTick"], "serverTick": server["tick"]}
    if modern:
        metadata.update(restored=True, settledFrames=client["settledFrames"], thirdPersonView=view)
    if gui:
        metadata["screenClass"] = client["screenClass"]
    return Capture(raw, metadata)
