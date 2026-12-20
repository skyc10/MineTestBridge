"""MTB 1.0 sparse voxel plans and integer-coordinate Y rotations."""

from __future__ import annotations

import re
from math import prod

_MAX_CELLS = 4_194_304
_MAX_RUNS = 131_072
_KEY = re.compile(r"[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+")


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _xyz(value, key: str, minimum: int = -2**31, maximum: int = 2**31 - 1) -> list[int]:
    _check(isinstance(value, (tuple, list)) and len(value) == 3 and
           all(type(v) is int and minimum <= v <= maximum for v in value), f"invalid {key} XYZ")
    return list(value)


def validate_plan(plan: dict) -> dict:
    """Check all segments without allocating a dense volume. Return expected properties."""
    _check(isinstance(plan, dict) and {"size", "palette", "runs"} <= plan.keys() <=
           {"size", "palette", "runs", "sourceSha256"}, "invalid plan fields")
    if "sourceSha256" in plan:
        _check(isinstance(plan["sourceSha256"], str)
               and re.fullmatch("[0-9a-f]{64}", plan["sourceSha256"]), "invalid sourceSha256")
    w, h, d = _xyz(plan["size"], "size", 1, 4096)
    volume = w * h * d
    _check(volume <= _MAX_CELLS, "plan volume exceeds protocol budget")
    palette = plan["palette"]
    _check(isinstance(palette, list) and 1 <= len(palette) <= 256, "invalid palette size")
    names = []
    for value in palette:
        _check(isinstance(value, dict) and value.keys() == {"block", "meta"}, "invalid palette fields")
        block, meta = value["block"], value["meta"]
        _check(isinstance(block, str) and len(block) <= 160 and _KEY.fullmatch(block), "invalid material key")
        _check(type(meta) is int and 0 <= meta <= 15, "invalid metadata")
        _check(block != "minecraft:air" or meta == 0, "air requires metadata 0")
        names.append(f"{block}@{meta}")
    _check(len(set(names)) == len(names), "duplicate material")
    runs = plan["runs"]
    _check(isinstance(runs, list) and 1 <= len(runs) <= min(volume, _MAX_RUNS), "invalid run count")
    supplies = [0] * len(palette)
    end = 0
    for i, row in enumerate(runs):
        _check(isinstance(row, list) and len(row) == 5 and all(type(v) is int for v in row), f"invalid run {i}")
        y, z, x, n, index = row
        _check(0 <= y < h and 0 <= z < d and 0 <= x < x + n <= w and 0 <= index < len(palette),
               f"run outside plan at index {i}")
        start = (y * d + z) * w + x
        _check(start >= end, f"overlap or unordered run at index {i}")
        end = start + n
        supplies[index] += n
    _check(all(supplies), "unused palette entry")
    materials = dict(zip(names, supplies))
    air = materials.pop("minecraft:air@0", 0)
    return {"size": [w, h, d], "volume": volume, "solid": sum(materials.values()),
            "explicitAir": air, "preserve": volume - sum(supplies), "materials": materials,
            "supply": supplies, "runs": len(runs)}


class Placement:
    """Translate via four transformed corners, independently of the Java matrix implementation."""
    def __init__(self, size, at, *, rotation=0, mirror="none", anchor=None):
        self.dimensions = _xyz(size, "size", 1, 4096)
        self.at = _xyz(at, "at")
        _check(type(rotation) is int and rotation in (0, 90, 180, 270), "invalid rotation")
        _check(mirror in ("none", "x", "z"), "invalid mirror")
        self.rotation, self.mirror = rotation, mirror
        self.anchor = None if anchor is None else self._local(anchor)
        w, h, d = self.dimensions
        corners = [self._rotate([x, y, z]) for y in (0, h - 1) for x in (0, w - 1) for z in (0, d - 1)]
        low = [min(axis) for axis in zip(*corners)]
        high = [max(axis) for axis in zip(*corners)]
        ref = low if self.anchor is None else self._rotate(self.anchor)
        self.delta = [a - b for a, b in zip(self.at, ref)]
        self.origin = _xyz([a + b for a, b in zip(self.delta, low)], "minimum")
        self.end = _xyz([a + b for a, b in zip(self.delta, high)], "maximum")
        self.size = [b - a + 1 for a, b in zip(low, high)]
        self.chunks = prod((self.end[i] >> 4) - (self.origin[i] >> 4) + 1 for i in (0, 2))

    def _local(self, xyz) -> list[int]:
        value = _xyz(xyz, "local", 0, 4095)
        _check(all(c < size for c, size in zip(value, self.dimensions)), "local coordinate outside plan")
        return value

    def _rotate(self, local) -> list[int]:
        x, y, z = local
        if self.mirror == "x":
            x = -x
        if self.mirror == "z":
            z = -z
        for _ in range(self.rotation // 90):
            x, z = -z, x
        return [x, y, z]

    def world(self, local) -> list[int]:
        return [a + b for a, b in zip(self._rotate(self._local(local)), self.delta)]

    def fields(self) -> dict:
        return {"at": self.at, "rotation": self.rotation, "mirror": self.mirror,
                **({} if self.anchor is None else {"anchor": self.anchor})}


class Footprints:
    """Track one scene's sources, captures and charged cells. Do not copy large run arrays."""

    def __init__(self):
        self._plans = {}
        self._captures = {}
        self.charged = 0

    def add(self, step: dict) -> Placement:
        _check(("plan" in step) != ("source" in step), "supply exactly one plan or source")
        previous = None
        if "plan" in step:
            info = validate_plan(step["plan"])
        else:
            _check(step["source"] in self._plans, "unknown blueprint source")
            info, previous = self._plans[step["source"]]
        placement = Placement(
            info["size"], step["at"],
            rotation=step.get("rotation", previous.rotation if previous else 0),
            mirror=step.get("mirror", previous.mirror if previous else "none"),
            anchor=step.get("anchor", previous.anchor if previous else None),
        )
        if "supply" in step:
            supply = step["supply"]
            _check(len(supply) == len(info["supply"]) and
                   all(type(n) is int and 0 <= n < 2**31 for n in supply), "invalid material supply")
        _check(0 <= step.get("offset", 0) <= info["volume"], "offset exceeds plan volume")
        _check(not step.get("unchanged") or ("baseline" in step and not step.get("clearance")),
               "unchanged requires baseline and excludes clearance")
        # A baseline belongs to this exact plan lineage and transformed set of coordinates.
        signature = (id(info), placement.delta, placement.rotation, placement.mirror)
        if "baseline" in step:
            _check(self._captures.get(step["baseline"]) == signature,
                   "baseline must capture the same source, position and transform")
        if step["op"] == "blueprint.capture":
            self._captures[step["id"]] = signature
        self._plans[step["id"]] = (info, placement)
        self.charged += sum(info["supply"]) if step["op"] == "blueprint.build" else info["volume"]
        return placement
