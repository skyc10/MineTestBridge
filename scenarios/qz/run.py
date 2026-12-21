"""Submit a bounded Qz ToolSession experiment or export its self-contained scenario."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sdk-python"), str(ROOT / "adapters/blueprint")]

from mtb import Bridge
from mtb.blueprint import Placement, validate_plan
from mtb.protocol import MAX_LIMITS, validate
from mtb_blueprint import cells, fixture


def split_required(stats):
    """Reserve room for fixtures, two player views, optional return and supply batches."""
    return 5 * stats["volume"] + stats["solid"] + 32 > MAX_LIMITS["maxBlocks"]


def build_budget(steps, placement, stats):
    """Additional Qz costs are not part of the platform-independent SDK's generic preflight."""
    blocks = 0
    chunks = set()
    for step in steps:
        op = step["op"]
        if "at" in step:
            x, _, z = step["at"]
            chunks.add((x >> 4, z >> 4))
        if op in ("blueprint.capture", "blueprint.verify", "qz.construct", "qz.inspect"):
            blocks += stats["volume"]
        if op in ("world.set", "world.get", "fault.remove"):
            blocks += 1
        if op == "client.view":
            blocks += 3
        if op == "qz.project":
            w, _, d = placement.dimensions
            chunks.add(((placement.origin[0] + w - 1) >> 4, (placement.origin[2] + d - 1) >> 4))
    if any(s["op"] == "qz.provision" for s in steps):
        blocks += stats["solid"] - sum(s.get("deficit", 0) for s in steps if s["op"] == "qz.provision")
    halo = 2 if any(s["op"] in ("qz.construct", "qz.inspect") for s in steps) else 0
    for x in range((placement.origin[0] >> 4) - halo, (placement.end[0] >> 4) + halo + 1):
        for z in range((placement.origin[2] >> 4) - halo, (placement.end[2] >> 4) + halo + 1):
            chunks.add((x, z))
    return {"maxBlocks": blocks, "maxChunks": len(chunks)}


def first_preserve(plan):
    occupied = {xyz for xyz, _ in cells(plan)}
    w, h, length = plan["size"]
    return next([x, y, z] for y in range(h) for z in range(length) for x in range(w)
                if (x, y, z) not in occupied)


def scenario(fixtures, code, session, *, mode="build", at=None, rotation=None, mirror="none",
             anchor=None, instance=None, capture=False, samples=0, run_id="qz", actor="viewer",
             batch_items=None, supply_mode="auto", build_view="auto", _split=False):
    plan = fixture(fixtures, code)
    stats = validate_plan(plan)
    steps = []
    is_read = mode == "read"
    project_only = mode == "project"
    max_blocks = stats["volume"] if is_read else 65536
    max_chunks = 1 if is_read else 96
    extended = stats["volume"] > 65536 and not is_read

    if _split and mode != "build":
        raise ValueError("Only complete builds can use separate preflight and verification tasks")
    if supply_mode not in ("auto", "replenish", "slots"):
        raise ValueError("Unknown supply mode")
    if build_view not in ("auto", "near", "standby"):
        raise ValueError("Unknown build view")

    def finish():
        if len(steps) > 512:
            raise ValueError("Too many steps for this site and batch size. Increase --batch-items")
        blocks, chunks = max_blocks, max_chunks
        if not is_read:
            costs = build_budget(steps, p, stats)
            blocks, chunks = max(blocks, costs["maxBlocks"]), max(chunks, costs["maxChunks"])
            if blocks > MAX_LIMITS["maxBlocks"] or chunks > MAX_LIMITS["maxChunks"]:
                raise ValueError("Single-task budget exceeded. Separate scanning requires suite.py")
        return {"protocol": "1.0", "worldSession": session, "runId": run_id,
                "requestId": code + "-" + mode,
                "actor": {"kind": "server_actor" if is_read else "real_client", "id": "alice" if is_read else actor},
                "limits": {"ticks": 72000 if extended else 12000, "seconds": 3600 if extended else 720,
                           "maxBlocks": blocks, "maxChunks": chunks},
                "requires": sorted({row["op"] for row in steps}), "steps": steps}

    def step(name, op, **fields):
        steps.append({"id": name, "op": op, **fields})

    def eq(field, expected):
        step(f"check{len(steps)}", "assert.equal", field=field, expected=expected)

    def measure(name):
        if samples:
            step(name + "Ticks", "observe.performance", ticks=samples)
            step(name + "Frames", "client.frames", frames=samples)
        if capture:
            step(name + "Image", "client.capture")

    def supply(deficit):
        manual = supply_mode == "slots" or (supply_mode == "auto" and stats["volume"] >= 400000 and not deficit)
        params = {"bySlot": True} if manual else {}
        size = batch_items
        if size is None and sum((n+63)//64 for n in stats["supply"]) > 36:
            # At most one partial stack per material. Reserve 4 slots for incidental items.
            size = 64 * (33 - len(plan["palette"]))
        total = stats["solid"] - deficit
        if size is None:
            step("stock", "qz.provision", deficit=deficit)
            eq("stock.server.fixture.issued", total)
            step("supply", "qz.prepare", **params)
            eq("supply.server.moved", total)
            return
        if type(size) is not int or not 1 <= size <= 2304:
            raise ValueError("Batch size must be in [1,2304]")
        batches = max(1, math.ceil(total / size))
        if batches > 200:
            raise ValueError("More than 200 batches. Increase --batch-items or choose a smaller card")
        for i in range(1, batches+1):
            suffix = str(i) if i < batches else ""
            step("stock" + suffix, "qz.provision", deficit=deficit if i == 1 else 0, batchItems=size)
            step("supply" + suffix, "qz.prepare", **params)
        eq("stock.server.fixture.totalIssued", total)
        eq("supply.server.totalMoved", total)
        eq("supply.server.reconciled", True)
        eq("supply.server.remaining", 0)

    step("png", "qz.read", card=code, sha256=plan["sourceSha256"])
    eq("png.solid", stats["solid"])
    eq("png.preserve", stats["preserve"])
    eq("png.sizeXYZ", plan["size"])
    eq("png.kinds", len(plan["palette"]))

    if not is_read:
        if code not in ("T01", "T02") and at is None:
            raise ValueError("Specify --at in a fresh test area for this card")
        if not project_only and len(plan["palette"]) > 32:
            raise ValueError("Too many materials for the Qz usage receipt")
        if rotation is None:
            rotation = 90 if code == "T01" else 0
        if at is None:
            at = [128 if code == "T01" else 208, 80, 128]
        p = Placement(plan["size"], at, rotation=rotation, mirror=mirror, anchor=anchor)
        if code in ("T01", "T02"):
            distance, pitch = (14 if code == "T01" else 8), 23
        else:
            distance = max(8, min(42, math.ceil(max(p.size[0] * .55, p.size[1] * .7))))
            pitch = round(math.degrees(math.atan2(p.size[1] / 2 + 4, distance + p.size[2] / 2)))
        cam = [p.origin[0] + p.size[0] // 2, p.end[1] + 3, p.end[2] + distance]
        floor = [cam[0], cam[1] - 1, cam[2]]
        reload = mode == "reload"
        standby = (not project_only and not reload
                   and (build_view == "standby" or (build_view == "auto" and stats["volume"] >= 400000)))
        separate_scans = split_required(stats)
        place_marker = not project_only and not _split and not (reload and separate_scans)
        marker = p.world(first_preserve(plan)) if stats["preserve"] and place_marker else None
        # A project-only experiment never stocks an instance. A09 exceeds the cost of two
        # complete scans in a single task. Assert a fully empty final volume in that case.
        single_scan = project_only and 2 * stats["volume"] + 16 > MAX_LIMITS["maxBlocks"]
        if project_only:
            max_blocks = min(MAX_LIMITS["maxBlocks"], 2 * stats["volume"] + 16)
            max_chunks = max(max_chunks, p.chunks + 2)
        else:
            passes = 1 if _split else (4 if mode == "reload" else 5) + int(mode == "damage") + int(code == "T02")
            max_blocks = max(max_blocks, passes * stats["volume"] + stats["solid"] + (32 if standby else 16))
            halo_chunks = math.prod((p.end[d] >> 4) - (p.origin[d] >> 4) + 5 for d in (0, 2))
            max_chunks = max(max_chunks, halo_chunks + 2)
        if max_blocks > MAX_LIMITS["maxBlocks"] or max_chunks > MAX_LIMITS["maxChunks"]:
            raise ValueError("Single-task budget exceeded. Use suite.py --mode build for separate scans")
        if reload:
            if not instance:
                raise ValueError("Reload needs --instance from the previous project receipt")
            uuid.UUID(instance)
        elif instance is not None:
            raise ValueError("--instance applies only to reload")
        step("cameraChunk", "world.load", at=floor)
        if not reload:
            if code not in ("T01", "T02"):
                step("supportCheck", "world.get", at=floor)
                eq("supportCheck.block", "minecraft:air")
            step("cameraFloor", "world.set", at=floor, block="minecraft:stone")
        step("camera", "client.view", at=cam, yaw=180, pitch=pitch)
        step("settleCamera", "wait.ticks", ticks=20)
        if _split:
            for x in range(p.origin[0] >> 4, (p.end[0] >> 4) + 1):
                for z in range(p.origin[2] >> 4, (p.end[2] >> 4) + 1):
                    point = [max(p.origin[0], x << 4), p.origin[1], max(p.origin[2], z << 4)]
                    step("lease" + str(len(steps)), "world.load", at=point)
        if not reload:
            measure("empty")
            if marker is not None:
                if code not in ("T01", "T02"):
                    step("markerChunk", "world.load", at=marker)
                    step("markerCheck", "world.get", at=marker)
                    eq("markerCheck.block", "minecraft:air")
                step("marker", "world.set", at=marker, load=True, block="minecraft:stone")
        if not single_scan and not _split:
            step("before", "blueprint.capture", plan=plan, load=True, **p.fields())
            eq("before.nonAir", (stats["solid"] if reload else 0) + int(marker is not None))
        if reload:
            step("project", "qz.reopen", instance=instance, **p.fields())
            eq("project.instance", instance)
        else:
            step("project", "qz.project", **p.fields())
        eq("project.client.placed", True)
        eq("project.server.sizeXYZ", p.size)
        eq("project.client.previewFailed", False)
        eq("project.client.projectionActive", True)
        eq("project.client.sampled", True)
        if single_scan:
            step("postProjection", "blueprint.capture", plan=plan, load=True, **p.fields())
            eq("postProjection.nonAir", 0)
        elif not _split:
            step("still", "blueprint.verify", at=p.at, source="before", baseline="before", unchanged=True)
            eq("still.total", 0)
        if not reload:
            measure("projection")
            if project_only:
                step("release", "qz.remove")
                eq("release.client.removed", True)
                return finish()
            if standby:
                # The same logged-in survival player issues all official commands. During dense
                # writes keep it outside the streaming range; server-side task leases hold the site.
                north = p.origin[2] >= 0
                away = [cam[0], cam[1], p.origin[2] - 192 if north else p.end[2] + 192]
                support = [away[0], away[1] - 1, away[2]]
                step("standbyChunk", "world.load", at=support)
                step("standbyCheck", "world.get", at=support)
                eq("standbyCheck.block", "minecraft:air")
                step("standbyFloor", "world.set", at=support, block="minecraft:stone")
                step("standby", "client.view", at=away, yaw=180 if north else 0, pitch=0)
                step("settleStandby", "wait.ticks", ticks=40)
            deficit = int(mode == "shortage")
            supply(deficit)
            step("job", "qz.construct")
            step("settleBuild", "wait.ticks", ticks=5)
        if not _split:
            step("scan", "blueprint.verify", at=p.at, source="before", baseline="before")
        if marker is not None:
            step("checkMarker", "world.get", at=marker)
            eq("checkMarker.block", "minecraft:stone")
        if mode == "shortage":
            eq("scan.total", 1)
            eq("scan.missing", 1)
            eq("job.client.missing", 1)
        elif not _split:
            eq("scan.total", 0)
            eq("scan.matched", stats["volume"])
            eq("scan.nonAir", stats["solid"] + int(marker is not None))
        if not reload:
            eq("job.client.mode", "SURVIVAL")
            eq("job.client.errors", 0)
            eq("job.client.unsupported", 0)
            eq("job.client.conflicts", 0)
            eq("job.client.placed", stats["solid"] - deficit)
            eq("job.client.usageComplete", True)
            eq("job.client.itemsUsed", stats["solid"] - deficit)
            eq("job.client.itemsUncertain", 0)
            if not deficit:
                eq("job.client.state", "COMPLETE")
                eq("job.client.missing", 0)
        if not standby:
            measure("complete")
        if not _split:
            step("review", "qz.inspect")
            eq("review.client.processed", stats["volume"])
        if standby and (samples or capture):
            step("returnCamera", "client.view", at=cam, yaw=180, pitch=pitch)
            step("settleReturn", "wait.ticks", ticks=80)
            measure("complete")
        if _split:
            return finish()
        if mode != "shortage" and code == "T02":
            step("clearance", "blueprint.verify", at=p.at, source="before", clearance=True)
            eq("clearance.total", 1)
            eq("clearance.extra", 1)
            eq("clearance.firstDifference.xyz", marker)
        if mode == "damage":
            local, block = next(cells(plan))
            point = p.world(local)
            step("removeOne", "fault.remove", at=point, **block)
            step("damaged", "blueprint.verify", at=p.at, source="before", baseline="before")
            eq("damaged.total", 1)
            eq("damaged.missing", 1)
            eq("damaged.firstDifference.xyz", point)
            # Intentionally retain the damaged site. Never turn a native fixture repair into Qz evidence.
    return finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code")
    parser.add_argument("--root", type=Path, help="MTB exchange directory (defaults to MTB_ROOT)")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--mode", choices=["read", "project", "build", "damage", "reload", "shortage"],
                        default="build")
    parser.add_argument("--at", nargs=3, type=int)
    parser.add_argument("--anchor", nargs=3, type=int)
    parser.add_argument("--rotation", type=int, choices=[0, 90, 180, 270])
    parser.add_argument("--mirror", choices=["none", "x", "z"], default="none")
    parser.add_argument("--actor", default="viewer")
    parser.add_argument("--batch-items", type=int, help="Override automatic per-backpack batch size")
    parser.add_argument("--supply-mode", choices=["auto", "slots", "replenish"], default="auto")
    parser.add_argument("--build-view", choices=["auto", "near", "standby"], default="auto",
                        help="Use a distant temporary viewpoint during dense construction")
    parser.add_argument("--run-id", help="Reuse this exact ID for a transport retry")
    parser.add_argument("--instance", help="UUID from project receipt, required for --mode reload")
    parser.add_argument("--capture", action="store_true", help="Optional explicitly enabled visual checkpoints")
    parser.add_argument("--samples", type=int, default=0, help="Frames and ticks at each checkpoint (0..200)")
    parser.add_argument("--export", type=Path, help="Export instead of running (file must be new)")
    parser.add_argument("--session", default="export-only", help="Optional offline world session for --export")
    args = parser.parse_args()
    if not 0 <= args.samples <= 200:
        parser.error("--samples is in [0,200]")
    bridge = None if args.export else Bridge(args.root)
    session = args.session if bridge is None else bridge.status()["worldSession"]
    run_id = args.run_id or ("qz-" + session[:30])
    data = scenario(args.fixtures, args.code, session, mode=args.mode, at=args.at, rotation=args.rotation,
                    mirror=args.mirror, anchor=args.anchor, instance=args.instance, capture=args.capture,
                    samples=args.samples, run_id=run_id, actor=args.actor, batch_items=args.batch_items,
                    supply_mode=args.supply_mode, build_view=args.build_view)
    validate(data)
    if args.export:
        with args.export.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
        return
    receipt = bridge.run(data)
    print(json.dumps(receipt), flush=True)
    result = bridge.wait(receipt["taskId"], timeout=data["limits"]["seconds"] + 15)
    print(json.dumps({key: result.get(key) for key in ("taskId", "state", "verdict", "assertions", "firstDifference")}
                     | {"instance": result.get("results", {}).get("project", {}).get("instance")}))
    if result["verdict"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
