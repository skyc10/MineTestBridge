"""Compile a first-person camera survey for prepared stations. Never connect, submit or build."""

from __future__ import annotations

import math

from .bridge import scenario
from .protocol import BridgeError, integer, position, valid_id, validate


def _point(xyz, *, feet=False):
    if not position(xyz):
        raise BridgeError("INVALID_ARGUMENT", "expected integer XYZ coordinates")
    x, y, z = xyz
    # The 1.7.10 client accepts Y 0..255. A camera also checks its floor and head.
    if abs(x) > 30000000 or abs(z) > 30000000 or not (1 <= y <= 254 if feet else 0 <= y <= 255):
        raise BridgeError("OUT_OF_BOUNDS", "position exceeds the 1.7.10 build area", xyz=xyz)


def camera_angles(feet: list[int], target: list[int]) -> tuple[int, int]:
    """Return integral Minecraft yaw and pitch from a standing player's eyes to a block centre."""
    _point(feet, feet=True)
    _point(target)
    dx, dy, dz = (end - start for start, end in zip(feet, target))
    if dx == dz == 0 and dy in (0, 1):
        raise BridgeError("INVALID_ARGUMENT", "target overlaps the camera's feet or head", xyz=target)
    # Both X/Z origins are centred. Y starts at foot level, then rises by the standing eye height.
    yaw = math.degrees(math.atan2(-dx, dz)) if dx or dz else 0
    pitch = math.degrees(math.atan2(1.62 - (dy + 0.5), math.hypot(dx, dz)))
    return round(yaw), round(pitch)


def camera_scenario(world_session: str, run_id: str, request_id: str, target: list[int],
                    viewpoints: dict[str, list[int]], *, actor_id: str = "viewer",
                    fovs: list[int] | tuple[int, ...] = (70,), settle_ticks: int = 40,
                    frames: int = 20, status: dict | None = None) -> dict:
    """Generate an assertion-free MTB scene in the order of the named foot positions and FOVs.

    client.view is an authorized teleport fixture. Each station requires a solid top and two
    air cells. Visibility, renderer readiness and the final visual review remain external.
    """
    _point(target)
    if not isinstance(viewpoints, dict) or not viewpoints:
        raise BridgeError("INVALID_ARGUMENT", "provide a mapping of station names to foot positions")
    if not isinstance(fovs, (list, tuple)) or not fovs:
        raise BridgeError("INVALID_ARGUMENT", "provide a nonempty sequence of integer FOVs")
    if len(viewpoints) > 8 or len(fovs) > 6 or len(viewpoints) * len(fovs) > 24:
        raise BridgeError("BUDGET_EXCEEDED", "at most 8 stations, 6 FOVs and 24 captures per scene")
    if not all(integer(value, 30, 110) for value in fovs) or len(set(fovs)) != len(fovs):
        raise BridgeError("INVALID_ARGUMENT", "use distinct integer FOVs from 30 to 110")
    if not integer(settle_ticks, 1, 200) or not integer(frames, 1, 240):
        raise BridgeError("INVALID_ARGUMENT", "expected 1..200 settling ticks and 1..240 frame intervals")
    if status is not None and (not isinstance(status, dict) or not isinstance(status.get("actors"), list)
                               or not isinstance(status.get("bounds"), dict)
                               or not all(position(status["bounds"].get(k)) for k in ("min", "max"))):
        raise BridgeError("INVALID_STATUS", "expected client actor policy and test bounds")

    names, positions = set(), set()
    chunks = {(target[0] // 16, target[2] // 16)}
    steps = [{"id": "online", "op": "client.pose"}]
    for name, feet in viewpoints.items():
        if not valid_id(name) or len(name) > 40 or name.lower() in names:
            raise BridgeError("INVALID_ARGUMENT", "use unique station IDs of at most 40 characters")
        names.add(name.lower())
        yaw, pitch = camera_angles(feet, target)
        if tuple(feet) in positions:
            raise BridgeError("INVALID_ARGUMENT", "duplicate camera location", xyz=feet)
        positions.add(tuple(feet))
        x, y, z = feet
        if status is not None:
            bounds = status["bounds"]
            for height in (y - 1, y + 1):
                if not bounds["min"][1] <= height <= bounds["max"][1]:
                    raise BridgeError("OUT_OF_BOUNDS", "camera floor or head outside test area", xyz=[x, height, z])
        chunks.add((x // 16, z // 16))
        steps.extend([
            {"id": f"view-{name}", "op": "client.view", "at": feet, "yaw": yaw, "pitch": pitch},
            {"id": f"wait-{name}", "op": "wait.ticks", "ticks": settle_ticks},
            {"id": f"frames-{name}", "op": "client.frames", "frames": frames},
            {"id": f"target-{name}", "op": "world.get", "at": target},
            {"id": f"pose-{name}", "op": "client.pose"},
        ])
        for fov in fovs:
            steps.append({"id": f"shot-{name}-{fov}", "op": "client.capture", "thirdPerson": 0, "fov": fov})
    steps.append({"id": "after", "op": "client.pose"})

    # Allow for paired client round trips and PNG exports. Tick and wall limits are independent.
    count = len(viewpoints)
    ticks = 100 + count * (settle_ticks + frames + 200 + 100 * len(fovs))
    limits = {"ticks": ticks, "seconds": math.ceil(ticks / 20) + 30,
              "maxBlocks": count * 4, "maxChunks": len(chunks)}
    scene = scenario(world_session, run_id, request_id, steps, actor_id=actor_id, actor_kind="real_client",
                     limits=limits, requires=sorted({step["op"] for step in steps}))
    if status is not None:
        validate(scene, status, strict_capabilities=True)
    return scene
