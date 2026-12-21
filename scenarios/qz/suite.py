"""Plan or serially execute isolated Qz experiments. Independent scans bracket oversized builds."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run import Bridge, Placement, ROOT, fixture, scenario, split_required, validate, validate_plan
from audit import audit, audit_read
from evidence import ERRORS, check, read_phase
from qz_site import account, check_chain, check_identity, require_pass
from progress import reason
from mtb.protocol import BridgeError, canonical, valid_id


def scan_task(build, plan, placement, *, before):
    """No materials and no Qz writes. Load then read one full volume under its own budget."""
    summary = validate_plan(plan)
    steps = [{"id": "scan", "op": "blueprint.capture" if before else "blueprint.verify",
              "plan": plan, "load": True, **placement.fields()}]
    if not before:
        steps[0]["clearance"] = True
    expected = {"nonAir": 0} if before else {"total": 0, "matched": summary["volume"], "nonAir": summary["solid"]}
    for key, value in expected.items():
        steps.append({"id": "expected" + key, "op": "assert.equal", "field": "scan." + key, "expected": value})
    task = {key: build[key] for key in ("protocol", "worldSession", "runId", "actor")}
    task["requestId"] = build["requestId"] + ("-before" if before else "-after")
    task["limits"] = {**build["limits"], "maxBlocks": summary["volume"]}
    task["requires"] = sorted({s["op"] for s in steps})
    task["steps"] = steps
    return task


def schedule(fixtures, session, run_id, *, cards=None, mode="build", origin=(704, 80, 800),
             rotation=0, mirror="none", samples=0, capture=False, actor="viewer", batch_items=None,
             supply_mode="auto", build_view="auto"):
    """Use a stable cell for each indexed card, even when resuming with a subset."""
    entries = json.loads((fixtures / "index.json").read_bytes())
    indexed = sorted(entries, key=lambda row: (row["solid"] + row["preserve"], row["id"]))
    selected = {row["id"] for row in indexed} if cards is None else set(cards)
    if not selected or (cards is not None and len(selected) != len(cards)) or selected - {r["id"] for r in indexed}:
        raise ValueError("Select distinct IDs from the local fixture index")
    if mode not in ("read", "project", "build") or not 0 <= samples <= 200:
        raise ValueError("Expected read/project/build and 0..200 samples")
    for slot, entry in enumerate(indexed):
        code = entry["id"]
        if code not in selected:
            continue
        if not valid_id(code):
            raise ValueError("Invalid fixture ID")
        plan = fixture(fixtures, code)
        stats = validate_plan(plan)
        w, h, d = plan["size"]
        # The 224-block spacing includes space for the camera and both lighting halos.
        if mode != "read" and (max(w, d) > 144 or h > 233):
            raise ValueError("Use run.py --at with an explicit site for this oversized card")
        at = [origin[0] + slot % 5 * 224, min(origin[1], 238 - h), origin[2] + slot // 5 * 224]
        large = mode == "build" and split_required(stats)
        build = scenario(fixtures, code, session, mode=mode, at=at, rotation=rotation, mirror=mirror,
                         samples=samples, capture=capture, run_id=run_id, actor=actor, batch_items=batch_items,
                         supply_mode=supply_mode, build_view=build_view, _split=large)
        if large:
            placement = Placement(plan["size"], at, rotation=rotation, mirror=mirror)
            tasks = [scan_task(build, plan, placement, before=True), build,
                     scan_task(build, plan, placement, before=False)]
        else:
            tasks = [build]
        for task in tasks:
            validate(task)
        yield {"card": code, "at": None if mode == "read" else at, "volume": stats["volume"],
               "batches": sum(s["op"] == "qz.provision" for s in build["steps"]),
               "verification": "separate_empty_and_clearance" if large else mode}, tasks


def execute(bridge, group, root, fixtures=None):
    """A failed or ambiguous task is never retried, skipped or implicitly acknowledged."""
    fixtures = fixtures or ROOT / "private/MTB-v1/fixtures"
    report = []
    for row, tasks in group:
        record = {**row, "tasks": [], "verdict": "NOT_RUN"}
        report.append(record)
        experiment = None
        split = row["verification"] == "separate_empty_and_clearance"
        phases = {}
        for index, data in enumerate(tasks):
            task_id = data["runId"] + "." + data["requestId"]
            try:
                receipt = bridge.run(data, strict_capabilities=True)
                print(json.dumps({"card": row["card"], **receipt}), file=sys.stderr, flush=True)
                if receipt["taskId"] != task_id:
                    raise BridgeError("INVALID_RECEIPT", "submitted task ID differs", taskId=task_id)
                if split and receipt.get("duplicate"):
                    raise BridgeError("EXISTING_PHASE", "Inspect the existing experiment with progress.py. "
                                      "Do not reuse an old site scan to authorize new work.", taskId=task_id)
                result = bridge.wait(receipt["taskId"], timeout=data["limits"]["seconds"] + 15)
            except BridgeError as exc:
                record["tasks"].append({"taskId": task_id, "error": exc.as_dict()})
                record["verdict"] = "UNSUPPORTED" if exc.code == "UNSUPPORTED" else "BLOCKED"
                return report
            task = {k: result.get(k) for k in ("taskId", "state", "verdict", "assertions", "elapsedMs", "firstDifference")}
            record["tasks"].append(task)
            values = result.get("results", {})
            if "project" in values:
                record["instance"] = values["project"]["instance"]
                experiment = task_id
            elif row["verification"] == "read":
                experiment = task_id
            if result["verdict"] != "PASS":
                record["verdict"] = result["verdict"]
                return report
            if split:
                # The next stage must never run on the strength of a summary flag alone.
                try:
                    name = ("before", "build", "after")[index]
                    phase = read_phase(root / "runs" / task_id)
                    require_pass(phase)
                    check(phase.scenario == data and receipt["sha256"] == phase.digest
                          and phase.summary == result, "SUBMISSION_MISMATCH")
                    phases[name] = phase
                    model = fixture(fixtures, row["card"])
                    check_chain(phases, model, row["card"])
                    if name == "build":
                        check_identity(fixtures, row["card"], phase.results["png"])
                        account(phase, validate_plan(model))
                except ERRORS as exc:
                    record.update(verdict="BLOCKED", audit={"audit": "BLOCKED", "reason": reason(exc)})
                    return report
        if not experiment:
            record["verdict"] = "BLOCKED"
            record["audit"] = {"audit": "BLOCKED", "reason": "Missing projection receipt"}
            return report
        try:
            folder = root / "runs" / experiment
            record["audit"] = audit_read(folder, fixtures) if row["verification"] == "read" else audit(folder, fixtures=fixtures)
        except ERRORS as exc:
            record["verdict"] = "BLOCKED"
            record["audit"] = {"audit": "BLOCKED", "reason": reason(exc)}
            return report
        record["verdict"] = "PASS"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--root", type=Path, help="MTB exchange directory")
    source.add_argument("--export", type=Path, help="Export offline to a new directory")
    parser.add_argument("--session", default="export-only", help="Target world session for offline export")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--mode", choices=["read", "project", "build"], default="build")
    parser.add_argument("--cards", nargs="+", help="Default: all cards ordered by volume")
    parser.add_argument("--origin", nargs=3, type=int, default=[704, 80, 800], metavar=("X", "Y", "Z"))
    parser.add_argument("--rotation", choices=[0, 90, 180, 270], type=int, default=0)
    parser.add_argument("--mirror", choices=["none", "x", "z"], default="none")
    parser.add_argument("--samples", type=int, default=0)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--batch-items", type=int)
    parser.add_argument("--supply-mode", choices=["auto", "slots", "replenish"], default="auto")
    parser.add_argument("--build-view", choices=["auto", "near", "standby"], default="auto")
    parser.add_argument("--actor", default="viewer")
    parser.add_argument("--run-id", help="Experiment prefix. Split builds require three fresh task IDs")
    args = parser.parse_args()
    bridge = Bridge(args.root) if args.root else None
    session = args.session if bridge is None else bridge.status()["worldSession"]
    run_id = args.run_id or f"qzs-{args.mode}-{session[:30]}"
    group = list(schedule(args.fixtures, session, run_id, cards=args.cards, mode=args.mode, origin=args.origin,
                          rotation=args.rotation, mirror=args.mirror, samples=args.samples, capture=args.capture,
                          actor=args.actor, batch_items=args.batch_items, supply_mode=args.supply_mode,
                          build_view=args.build_view))
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
        out = []
        for row, tasks in group:
            item = {**row, "tasks": []}
            for data in tasks:
                filename = data["requestId"] + ".json"
                with (args.export / filename).open("xb") as stream:
                    stream.write(canonical(data))
                item["tasks"].append({"file": filename, **validate(data)})
            out.append(item)
        with (args.export / "manifest.json").open("x", encoding="utf-8") as stream:
            json.dump(out, stream, indent=2)
        print(json.dumps({"cards": len(out), "tasks": sum(len(item["tasks"]) for item in out)}))
        return
    report = execute(bridge, group, args.root, args.fixtures)
    ok = len(report) == len(group) and all(row["verdict"] == "PASS" for row in report)
    print(json.dumps({"completed": ok, "runs": report, "notRun": [row["card"] for row, _ in group[len(report):]]}))
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
