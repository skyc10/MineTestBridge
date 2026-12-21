"""Offline blueprint compilation and bounded MTB 1.0 scenario generation (Python 3.11+)."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
from typing import Iterator

# Unpacked source/release bundles include the SDK here. A wheel install works too.
_sdk = Path(__file__).resolve().parents[2] / "sdk-python"
if (_sdk / "mtb" / "blueprint.py").is_file():
    sys.path.insert(0, str(_sdk))

from mtb.blueprint import Placement, validate_plan
from mtb.protocol import MAX_BYTES, MAX_LIMITS, valid_id

V1_MANIFEST = "ac0347cd7c46375db3f79b653846f4678016ab143bbf3a7098295a2636142496"
_MODES = ("native", "verify", "preserve", "obstruct", "repair", "missing", "shortage")


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _members(pairs: list) -> dict:
    obj = {}
    for key, value in pairs:
        _check(key not in obj, f"duplicate key {key}")
        obj[key] = value
    return obj


def _json(data: bytes):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_members)


def _compact(value) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True,
                      allow_nan=False).encode("utf-8")


def _xyz(value, key: str, minimum: int = -2**31, maximum: int = 2**31 - 1) -> list[int]:
    _check(isinstance(value, (tuple, list)) and len(value) == 3 and
           all(type(v) is int and minimum <= v <= maximum for v in value), f"invalid {key} XYZ")
    return list(value)


def compile_model(model: dict, mapping: dict, *, source_sha256: str | None = None) -> dict:
    """Translate a local X-run model. Palette symbols are scoped to this one input."""
    palette, runs, indexes = [], [], {}
    counts = Counter()
    for y, z, x, length, symbol in model["runs"]:
        _check(isinstance(symbol, str) and symbol in mapping, f"unknown symbol {symbol}")
        _check(type(length) is int and length > 0, "invalid run length")
        entry = mapping[symbol]
        material = (entry["block"], entry["meta"])
        _check(isinstance(material[0], str) and type(material[1]) is int,
               f"invalid material type for symbol {symbol}")
        if material not in indexes:
            indexes[material] = len(palette)
            palette.append({"block": material[0], "meta": material[1]})
        runs.append([y, z, x, length, indexes[material]])
        counts[symbol] += length
    _check("counts" not in model or dict(counts) == model["counts"], "model material total mismatch")
    result = {"size": list(model["sizeXYZ"]), "palette": palette, "runs": runs}
    if source_sha256 is not None:
        result["sourceSha256"] = source_sha256
    validate_plan(result)
    return result


def fixture(root: Path | str, code: str) -> dict:
    """Verify local files against their manifest. The model, not PNG decoding, drives this adapter."""
    _check(valid_id(code), "invalid card ID")
    root = Path(root).resolve(strict=True)
    hashes = _json((root / "hashes.json").read_bytes())

    def checked(rel: str) -> bytes:
        path = (root / rel).resolve(strict=True)
        _check(root in path.parents, "fixture escaped root")
        data = path.read_bytes()
        _check(hashes.get(rel) == hashlib.sha256(data).hexdigest(), f"digest mismatch for {rel}")
        return data

    cards = [c for c in _json(checked("index.json")) if c["id"] == code]
    _check(len(cards) == 1, "unknown or ambiguous card ID")
    card = cards[0]
    checked(f"{code}/original.png")
    model = _json(checked(f"{code}/model.json"))
    layout = _json(checked(f"{code}/layout.json"))
    mapping = _json(checked(f"{code}/mapping.json"))
    verification = _json(checked(f"{code}/verification.json"))
    _check(card["sha256"] == hashes[f"{code}/original.png"] == verification["sha256"], "card SHA mismatch")
    _check(card["sizeXYZ"] == layout["sizeXYZ"] == model["sizeXYZ"], "size mismatch")
    _check(verification["materials"] == model["counts"] == layout["counts"], "materials mismatch")
    rows = csv.DictReader(io.StringIO(checked(f"{code}/materials.csv").decode("utf-8-sig")))
    inventory = {}
    for row in rows:
        _check(row["键"] not in inventory, "duplicate CSV material")
        inventory[row["键"]] = (row["注册名"], int(row["数据值"]), int(row["块数"]))
    expected = {key: (mapping[key]["block"], mapping[key]["meta"], n) for key, n in model["counts"].items()}
    _check(inventory == expected, "CSV materials mismatch")
    plan = compile_model(model, mapping, source_sha256=card["sha256"])
    summary = validate_plan(plan)
    _check(summary["solid"] == card["solid"] and summary["preserve"] == card["preserve"]
           == verification["preserve"], "geometry totals mismatch")
    return plan


def omit_box(plan: dict, offset, size) -> dict:
    """Leave a rectangular region untouched. Derived plans do not claim the original PNG identity."""
    validate_plan(plan)
    ox, oy, oz = _xyz(offset, "offset", 0, 4095)
    w, h, d = _xyz(size, "size", 1, 4096)
    _check(all(a + b <= limit for a, b, limit in zip(offset, size, plan["size"])), "box outside plan")
    runs = []
    for y, z, x, n, material in plan["runs"]:
        if oy <= y < oy + h and oz <= z < oz + d and x < ox + w and x + n > ox:
            if x < ox:
                runs.append([y, z, x, ox - x, material])
            if x + n > ox + w:
                runs.append([y, z, ox + w, x + n - ox - w, material])
        else:
            runs.append([y, z, x, n, material])
    ids = sorted({row[4] for row in runs})
    replacements = {old: new for new, old in enumerate(ids)}
    for row in runs:
        row[4] = replacements[row[4]]
    result = {"size": list(plan["size"]), "palette": [dict(plan["palette"][i]) for i in ids], "runs": runs}
    validate_plan(result)
    return result


def cells(plan: dict) -> Iterator[tuple[tuple[int, int, int], dict]]:
    """Expand only explicitly specified cells in stable local Y,Z,X order."""
    for y, z, x, n, material in plan["runs"]:
        for i in range(x, x + n):
            yield (i, y, z), plan["palette"][material]


def _first_preserve(plan: dict) -> list[int]:
    w, h, d = plan["size"]
    offset = 0
    for y, z, x, n, _ in plan["runs"]:
        if (y * d + z) * w + x > offset:
            break
        offset += n
    _check(offset < w * h * d, "no preserve position for marker")
    return [offset % w, offset // (w * d), offset // w % d]


def _oriented(entry: dict, p: Placement) -> dict:
    """Expected legacy material at a transformed cell. Unknown transforms fail closed in Forge."""
    name, meta = entry["block"], entry["meta"]
    if p.rotation % 180:
        if name == "minecraft:quartz_block" and meta in (3, 4):
            meta = 7 - meta
        if name in ("minecraft:log", "minecraft:log2", "minecraft:hay_block") and meta & 12 in (4, 8):
            meta ^= 12
    if name in {"minecraft:" + b for b in ("chest", "trapped_chest", "furnace", "lit_furnace",
                                           "ladder", "wall_sign")} and 2 <= meta <= 5:
        directions = {2: (0, -1), 3: (0, 1), 4: (-1, 0), 5: (1, 0)}
        x, z = directions[meta]
        x = -x if p.mirror == "x" else x
        z = -z if p.mirror == "z" else z
        for _ in range(p.rotation // 90):
            x, z = -z, x
        meta = next(key for key, direction in directions.items() if direction == (x, z))
    return {"block": name, "meta": meta}


def _witnesses(plan: dict, p: Placement) -> dict:
    """First and last non-air coordinates in RLE order, independent of server scan results."""
    points = {}
    for last in (False, True):
        rows = reversed(plan["runs"]) if last else plan["runs"]
        for y, z, x, n, material in rows:
            entry = plan["palette"][material]
            if entry["block"] != "minecraft:air":
                point = p.world([x + n - 1 if last else x, y, z])
                points[tuple(point)] = _oriented(entry, p)
                break
    return points


def scene(plan: dict, at, session: str, *, run_id="blueprint", request_id="native",
          actor="alice", rotation=0, mirror="none", anchor=None, mode="native") -> dict:
    """Create one executable request. No game connection, implicit submission or file paths in the scene."""
    _check(mode in _MODES, "invalid scene mode")
    info = validate_plan(plan)
    p = Placement(plan["size"], at, rotation=rotation, mirror=mirror, anchor=anchor)
    _check(p.chunks <= MAX_LIMITS["maxChunks"], "chunk budget exceeded")
    for value in (run_id, request_id, session, actor):
        _check(valid_id(value), "invalid ID")
    steps = []
    charged = 0

    def add(name: str, op: str, cost=0, **kwargs):
        nonlocal charged
        charged += cost
        steps.append({"id": name, "op": op, **kwargs})

    def check(field: str, expected):
        add(f"check{len(steps)}", "assert.equal", field=field, expected=expected)

    volume = info["volume"]
    marked = mode in ("preserve", "obstruct", "repair")
    if marked:
        marker = p.world(_first_preserve(plan))
        add("marker", "world.set", 1, at=marker, block="minecraft:stone", load=True)
        add("before", "blueprint.capture", volume, plan=plan, load=True, **p.fields())
        check("before.nonAir", 1)
    if mode != "verify":
        options = {"source": "before", "at": p.at} if marked else {"plan": plan, **p.fields()}
        if mode == "shortage":
            _check(info["solid"] > 0, "shortage requires a solid position")
            options["supply"] = [0] * len(plan["palette"])
        add("build", "blueprint.build", info["solid"] + info["explicitAir"], load=True, **options)
        check("build.placed", info["solid"])
        add("settle", "wait.ticks", ticks=2)
        options = {"source": "build", "at": p.at}
    else:
        options = {"plan": plan, **p.fields()}
    compare = {"baseline": "before"} if marked else {"clearance": True}
    add("scan", "blueprint.verify", volume, load=True, **options, **compare)
    check("scan.total", 0)
    check("scan.matched", volume)
    check("scan.size", p.size)
    check("scan.origin", p.origin)
    check("scan.nonAir", info["solid"] + int(marked))
    materials = Counter()
    for entry, count in zip(plan["palette"], info["supply"]):
        material = _oriented(entry, p)
        materials[f"{material['block']}@{material['meta']}"] += count
    if marked:
        materials["minecraft:stone@0"] += 1
    if info["preserve"] > int(marked):
        materials["minecraft:air@0"] += info["preserve"] - int(marked)
    check("scan.observedMaterials", dict(materials))
    # A shared placement error in Java's builder and scanner must not validate itself.
    witnesses = _witnesses(plan, p)
    for index, (point, block) in enumerate(witnesses.items()):
        add(f"probe{index}", "world.get", 1, at=list(point))
        check(f"probe{index}.block", block["block"])
        check(f"probe{index}.meta", block["meta"])
    if mode == "obstruct":
        add("blocked", "blueprint.verify", volume, at=p.at, source="build", clearance=True)
        check("blocked.total", 1)
        check("blocked.extra", 1)
        check("blocked.firstDifference.xyz", marker)
    if mode in ("missing", "repair"):
        _check(bool(witnesses), "fault test requires a solid position")
        first, block = next(iter(witnesses.items()))
        point = list(first)
        add("remove", "fault.remove", 1, at=point, **block)
        add("damaged", "blueprint.verify", volume, at=p.at, source="build", **compare)
        if mode == "missing":
            check("damaged.total", 0)  # Deliberate failure. The original observation and fault remain intact.
        else:
            check("damaged.total", 1)
            check("damaged.missing", 1)
            check("damaged.firstDifference.xyz", point)
            add("restore", "world.set", 1, at=point, **block)
    if marked:
        add("removeMarker", "fault.remove", 1, at=marker, block="minecraft:stone", meta=0)
        add("clean", "blueprint.verify", volume, at=p.at, source="build", clearance=True)
        check("clean.total", 0)
    _check(charged <= MAX_LIMITS["maxBlocks"], "combined cell budget exceeded, separate build and verification")
    ticks = min(MAX_LIMITS["ticks"], max(600, 256 + p.chunks * 64 + charged // 256))
    data = {"protocol": "1.0", "runId": run_id, "requestId": request_id, "worldSession": session,
            "actor": {"id": actor, "kind": "server_actor"},
            "limits": {"ticks": ticks, "seconds": min(MAX_LIMITS["seconds"], max(60, ticks // 10)),
                       "maxBlocks": charged, "maxChunks": p.chunks},
            "requires": sorted({s["op"] for s in steps}), "steps": steps}
    _check(len(_compact(data)) <= MAX_BYTES, "request exceeds 8 MiB")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("card", help="card ID, or ALL to summarize the whole manifest")
    parser.add_argument("--out", type=Path, help="new file, never overwritten")
    parser.add_argument("--scene", choices=_MODES)
    parser.add_argument("--session")
    parser.add_argument("--run-id", default="blueprint")
    parser.add_argument("--request-id")
    parser.add_argument("--actor", default="alice")
    parser.add_argument("--at", type=int, nargs=3)
    parser.add_argument("--anchor", type=int, nargs=3)
    parser.add_argument("--rotation", type=int, choices=(0, 90, 180, 270), default=0)
    parser.add_argument("--mirror", choices=("none", "x", "z"), default="none")
    parser.add_argument("--omit", type=int, nargs=6, help="local X Y Z sizeX sizeY sizeZ")
    args = parser.parse_args()
    if args.card == "ALL":
        if args.scene or args.omit:
            parser.error("ALL supports summaries only")
        data = []
        for card in _json((args.fixtures / "index.json").read_bytes()):
            plan = fixture(args.fixtures, card["id"])
            data.append({"id": card["id"], "sourceSha256": plan["sourceSha256"], **validate_plan(plan)})
    else:
        plan = fixture(args.fixtures, args.card)
        if args.omit:
            plan = omit_box(plan, args.omit[:3], args.omit[3:])
        if args.scene:
            if not args.at or not args.session:
                parser.error("--scene requires --at and --session")
            data = scene(plan, args.at, args.session, mode=args.scene, actor=args.actor,
                         rotation=args.rotation, mirror=args.mirror, anchor=args.anchor,
                         run_id=args.run_id, request_id=args.request_id or f"{args.card}-{args.scene}")
        else:
            data = plan
    if args.out:
        with args.out.open("xb") as stream:
            stream.write(_compact(data))
    else:
        sys.stdout.buffer.write(_compact(data) + b"\n")


if __name__ == "__main__":
    main()
