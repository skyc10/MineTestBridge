"""Export frozen v1 B3 coordinates and a B5 empty-bay native fixture. Never connects to a server."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import io
from itertools import product
import json
from pathlib import Path
import sys

if __package__:
    from . import mtb_blueprint as bp
else:
    import mtb_blueprint as bp

from mtb import BridgeError, canonical, validate

DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "private/MTB-v1/fixtures"
V1_MANIFEST = "ac0347cd7c46375db3f79b653846f4678016ab143bbf3a7098295a2636142496"
ROTATION = {"south": 0, "west": 90, "north": 180, "east": 270}
BODY = [5, 5, 5]
LOCAL_K = [2, 0, 4]
OFFSET = [5, 1, 20]
BENCH_K = [7, 1, 24]


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _plus(a, b):
    return [x + y for x, y in zip(a, b)]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read(root, name, digest):
    source = (root / name).resolve(strict=True)
    _require(root in source.parents, f"source outside snapshot: {name}")
    raw = source.read_bytes()
    _require(_sha(raw) == digest, f"unexpected v1 digest for {name}")
    return raw


def _parts(root, layout, cards, bench):
    """Compare every cell, including empty cells, before deriving a functional variant."""
    manifest = {c["slug"]: c for c in cards}
    measured = []
    seen = set()
    for spec in layout["placements"]:
        slug, offset, size = spec["slug"], spec["offset"], spec["sizeXYZ"]
        record = manifest[slug]
        plan = bp.fixture(root, record["id"])
        _require(size == plan["size"], f"subassembly size differs: {slug}")
        local = dict(bp.cells(plan))
        checked = 0
        for xyz in product(*(range(v) for v in size)):
            combined = tuple(_plus(xyz, offset))
            _require(combined not in seen and all(0 <= v < n for v, n in zip(combined, layout["sizeXYZ"])),
                     f"overlap or out-of-range placement: {slug} {xyz}")
            seen.add(combined)
            _require(bench.get(combined) == local.get(xyz), f"T00 vs {slug} differs at {combined}")
            checked += 1
        measured.append({"card": record["id"], "slug": slug, "offset": offset, "size": size,
                         "sourceSha256": record["sha256"], "solid": len(local), "checked": checked})
    _require(len({item["slug"] for item in measured}) == len(measured) == 12, "expected 12 subassemblies")
    _require(sum(item["solid"] for item in measured) == 4577, "unexpected combined part totals")
    target = next(item for item in measured if item["card"] == "T02")
    _require(target["offset"] == OFFSET and target["size"] == BODY, "T02 bay geometry changed")
    return measured


def _rows(raw, model):
    """Bind the CSV to the model's actual symbols. Reconcile all 500 explicit orientation deltas."""
    expected = {(x, y, z): key for y, z, x0, n, key in model["runs"] for x in range(x0, x0 + n)}
    table = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    roles = {}
    for row in table:
        point = tuple(int(row[k]) for k in "xyz")
        symbol = row["symbol"]
        _require(point not in roles and all(0 <= v < 5 for v in point), f"duplicate/outside T02: {point}")
        _require(expected.get(point, ".") == symbol, f"role mismatch at {point}")
        _require(row["must_be_air"] == str(int(symbol == ".")), f"air mismatch at {point}")
        x, y, z = [v - a for v, a in zip(point, LOCAL_K)]
        offsets = {}
        for face in ROTATION:
            given = [int(row[f"{face}_d{k}"]) for k in "xyz"]
            _require(given == [x, y, z], f"{face} delta mismatch at {point}")
            offsets[face] = given
            x, z = -z, x
        roles[point] = {"symbol": symbol, "role": row["role"], "mustBeAir": symbol == ".",
                        "t02Local": list(point), "t00Local": _plus(point, OFFSET), "offsets": offsets}
    _require(len(roles) == 125 and roles[tuple(LOCAL_K)]["symbol"] == "K", "missing T02 positions")
    _require(Counter(r["symbol"] for r in roles.values()) == {**model["counts"], ".": 72},
             "unexpected role counts")
    return list(roles.values())


def _empty_bay(bench):
    """Explicit air is a constraint. Neither preflight nor native placement clears occupied cells."""
    plan = bp.omit_box(bench, OFFSET, BODY)
    air = len(plan["palette"])
    plan["palette"].append({"block": "minecraft:air", "meta": 0})
    ox, oy, oz = OFFSET
    w, h, d = BODY
    plan["runs"].extend([oy + y, oz + z, ox, w, air] for y in range(h) for z in range(d))
    plan["runs"].sort()
    info = bp.validate_plan(plan)
    _require((info["solid"], info["explicitAir"], info["preserve"]) == (6770, 125, 74875),
             "unexpected derived material totals")
    return plan


def _view(rows, target, face, layout, parts):
    rotation = ROTATION[face]
    bench = bp.Placement(layout["sizeXYZ"], target, rotation=rotation, anchor=BENCH_K)
    bay = bp.Placement(BODY, target, rotation=rotation, anchor=LOCAL_K)
    cells = []
    for item in rows:
        offset = item["offsets"][face]
        xyz = _plus(target, offset)
        _require(xyz == bench.world(item["t00Local"]) == bay.world(item["t02Local"]),
                 f"{face} inconsistent anchored placement at {item['t02Local']}")
        cells.append({**{k: v for k, v in item.items() if k != "offsets"}, "delta": offset, "world": xyz})
    _require(len({tuple(c["world"]) for c in cells}) == 125, "overlapping role coordinates")
    locations = []
    for part in parts:
        one = bench.world(part["offset"])
        other = bench.world([a + b - 1 for a, b in zip(part["offset"], part["size"])])
        low = [min(a, b) for a, b in zip(one, other)]
        high = [max(a, b) for a, b in zip(one, other)]
        locations.append({"card": part["card"], "origin": low, "end": high,
                          "mode": "required_empty" if part["card"] == "T02" else "appearance"})
    return {"facing": face, "rotation": rotation, "controller": list(target),
            "bay": {"origin": bay.origin, "end": bay.end, "size": bay.size},
            "bench": {"origin": bench.origin, "end": bench.end, "size": bench.size,
                      "entry": bench.world(layout["start"]), "parts": locations},
            "cells": cells}


def inputs(root, target):
    """Return all four B3 role views around the same K, plus the single derived B5 plan."""
    root = Path(root).resolve(strict=True)
    hashes = bp._json(_read(root, "hashes.json", V1_MANIFEST))

    def checked(name):
        return _read(root, name, hashes[name])

    bench = bp.fixture(root, "T00")
    layout = bp._json(checked("T00/layout.json"))
    parts = _parts(root, layout, bp._json(checked("index.json")), dict(bp.cells(bench)))
    model = bp._json(checked("T02/model.json"))
    _require(model["controller"] == LOCAL_K and _plus(OFFSET, LOCAL_K) == BENCH_K, "K anchor mismatch")
    rows = _rows(checked("T02/roles.csv"), model)
    views = {face: _view(rows, target, face, layout, parts) for face in ROTATION}
    plan = _empty_bay(bench)
    return {
        "format": "mtb-biotech-inputs-v1", "coordinateSystem": "world_xyz", "units": "blocks",
        "verification": "offline_geometry_only", "controller": list(target),
        "t02Anchor": LOCAL_K, "t00Anchor": BENCH_K, "t02Offset": OFFSET,
        "roleCounts": dict(Counter(item["role"] for item in rows)),
        "sources": {"v1ManifestSha256": V1_MANIFEST, "t00CardSha256": bench["sourceSha256"],
                    "t02CardSha256": hashes["T02/original.png"], "rolesSha256": hashes["T02/roles.csv"],
                    "t00LayoutSha256": hashes["T00/layout.json"], "t02ModelSha256": hashes["T02/model.json"]},
        "derivedPlanSha256": _sha(canonical(plan)), "parts": parts, "views": views,
    }, plan


def _clearance(view, name):
    return [{"id": name, "op": "world.clearance", "at": view["bay"]["origin"], "size": BODY},
            {"id": name + "Check", "op": "assert.equal", "field": name + ".total", "expected": 0},
            {"id": name + "Volume", "op": "assert.equal", "field": name + ".volume", "expected": 125}]


def _preflight(view):
    air = {"size": BODY, "palette": [{"block": "minecraft:air", "meta": 0}],
           "runs": [[y, z, 0, 5, 0] for y in range(5) for z in range(5)]}
    return [
        {"id": "space", "op": "blueprint.verify", "plan": air, "at": view["controller"],
         "anchor": LOCAL_K, "rotation": view["rotation"], "load": True},
        {"id": "spaceCheck", "op": "assert.equal", "field": "space.total", "expected": 0},
        {"id": "spaceCount", "op": "assert.equal", "field": "space.matched", "expected": 125},
        *_clearance(view, "emptyBefore"),
    ]


def scenario(view, plan, mode, *, session, run_id, actor):
    """Produce a data-only task. All writes in B5-build are native test-fixture placement."""
    face = view["facing"]
    if mode == "preflight":
        p = bp.Placement(BODY, view["controller"], anchor=LOCAL_K, rotation=view["rotation"])
        scene = {"protocol": "1.0", "worldSession": session, "runId": run_id,
                 "requestId": f"B3-{face}", "actor": {"id": actor, "kind": "server_actor"},
                 "limits": {"ticks": 600, "seconds": 60, "maxBlocks": 250, "maxChunks": p.chunks},
                 "steps": _preflight(view)}
    else:
        _require(mode in ("build", "verify"), "invalid input mode")
        scene = bp.scene(plan, view["controller"], session, run_id=run_id, request_id=f"B5-{face}-{mode}",
                         actor=actor, anchor=BENCH_K, rotation=view["rotation"],
                         mode="native" if mode == "build" else "verify")
        if mode == "build":
            scene["steps"] = _preflight(view) + scene["steps"]
            scene["limits"]["maxBlocks"] += 250
        scene["steps"].extend([
            {"id": "airCount", "op": "assert.equal", "field": "scan.explicitAir", "expected": 125},
            {"id": "solidCount", "op": "assert.equal", "field": "scan.solid", "expected": 6770},
            *_clearance(view, "emptyAfter"),
        ])
        scene["limits"]["maxBlocks"] += 125
    scene["requires"] = sorted({s["op"] for s in scene["steps"]})
    validate(scene)
    return scene


def _csv(roles):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["facing", "symbol", "role", "must_be_air", "local_x", "local_y", "local_z",
                     "dx", "dy", "dz", "world_x", "world_y", "world_z", "bench_x", "bench_y", "bench_z"])
    for face, view in roles["views"].items():
        for cell in view["cells"]:
            writer.writerow([face, cell["symbol"], cell["role"], int(cell["mustBeAir"]), *cell["t02Local"],
                             *cell["delta"], *cell["world"], *cell["t00Local"]])
    return out.getvalue().encode("utf-8")


def export(root, out, controller, facing, *, session="qa-session-01", run_id="b3-b5", actor="alice"):
    """Write a new private bundle only. No overwrite of the source snapshot or a previous export."""
    root = Path(root).resolve(strict=True)
    out = Path(out)
    frozen = root.parent if root.name == "fixtures" and (root.parent / "check_inputs.py").is_file() else root
    _require(not out.resolve().is_relative_to(frozen), "output inside frozen fixtures")
    roles, plan = inputs(root, controller)
    files = {"roles.json": canonical(roles), "roles.csv": _csv(roles), "B5-plan.json": canonical(plan)}
    kwargs = {"session": session, "run_id": run_id, "actor": actor}
    for face, view in roles["views"].items():
        files[f"B3-{face}-preflight.json"] = canonical(scenario(view, plan, "preflight", **kwargs))
    selected = roles["views"][facing]
    for mode in ("build", "verify"):
        files[f"B5-{mode}.json"] = canonical(scenario(selected, plan, mode, **kwargs))
    manifest = {"format": roles["format"], "execution": "NOT_RUN", "facing": facing,
                "controller": selected["controller"], "bench": selected["bench"], "bay": selected["bay"],
                "sources": roles["sources"], "files": {name: _sha(data) for name, data in files.items()}}
    out.mkdir(parents=True, exist_ok=False)
    files["manifest.json"] = canonical(manifest)
    for name, data in files.items():
        with (out / name).open("xb") as stream:
            stream.write(data)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--controller", nargs=3, type=int, required=True, metavar=("X", "Y", "Z"),
                        help="absolute T02 K target, including when placed inside T00")
    parser.add_argument("--facing", choices=ROTATION, default="south", help="B5 orientation")
    parser.add_argument("--session", default="qa-session-01", help="use mtb run --fresh for a placeholder")
    parser.add_argument("--run-id", default="b3-b5")
    parser.add_argument("--actor", default="alice")
    parser.add_argument("--out", required=True, type=Path, help="new private directory")
    args = parser.parse_args()
    manifest = export(args.fixtures, args.out, args.controller, args.facing,
                      session=args.session, run_id=args.run_id, actor=args.actor)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, BridgeError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2)
