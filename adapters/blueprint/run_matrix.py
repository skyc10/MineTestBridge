"""Plan or sequentially run the v1 native matrix. Without --execute this never contacts the bridge."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__:
    from . import mtb_blueprint as bp
else:
    import mtb_blueprint as bp
from mtb import Bridge, BridgeError, validate

ROOT = Path(__file__).resolve().parents[2]
ORDER = ("T01", "T02", "T00", "T03", "T04", *(f"T05-{i:02}" for i in range(1, 9)),
         "T06", "T07", "A02", "C01", "C02", "A09")


def prepare(fixtures, cards, at, run_id, *, session="offline", status=None, verify=False, actor="alice"):
    """Reserve stable, non-overlapping slots even when the caller selects only a subset."""
    if len(set(cards)) != len(cards) or not cards or not set(cards) <= set(ORDER):
        raise ValueError("select one or more distinct v1 cards")
    if status is not None and (not status["ready"] or not status["writes"]):
        raise ValueError("need a ready isolated instance with explicit chunk loading permission")
    requests = []
    for code in cards:
        slot = ORDER.index(code)
        origin = [at[0] + (slot % 5) * 160, at[1], at[2] + (slot // 5) * 160]
        plan = bp.fixture(fixtures, code)
        rotation = 90 if code == "T01" else 0
        mirror = {"T03": "x", "T04": "z"}.get(code, "none")
        geometry = bp.Placement(plan["size"], origin, rotation=rotation, mirror=mirror)
        if max(geometry.size[0], geometry.size[2]) > 160:
            raise ValueError(f"{code} footprint exceeds the v1 slot size")
        mode = "verify" if verify else {"T01": "repair", "T02": "obstruct"}.get(code, "native")
        request = bp.scene(plan, origin, session, actor=actor, mode=mode, rotation=rotation, mirror=mirror,
                           run_id=run_id, request_id=f"{code}-{mode}")
        receipt = validate(request, status, strict_capabilities=True)
        if status is not None:
            for point in (geometry.origin, geometry.end):
                for v, lo, hi in zip(point, status["bounds"]["min"], status["bounds"]["max"]):
                    if v < lo or v > hi:
                        raise ValueError(f"{code} exceeds the permitted test volume")
            if not verify:
                needed = {entry["block"] for entry in plan["palette"]} - {"minecraft:air"}
                if mode in ("repair", "obstruct"):
                    needed.add("minecraft:stone")
                missing = sorted(needed - set(status["writable"]))
                if missing:
                    raise ValueError(f"{code} materials outside operator policy: {missing}")
        details = {"card": code, "at": origin, "size": geometry.size, "rotation": rotation, "mirror": mirror,
                   "mode": mode, "taskId": receipt["taskId"], "sourceSha256": plan["sourceSha256"],
                   "limits": request["limits"], "expectedSolid": bp.validate_plan(plan)["solid"],
                   "verdict": "NOT_RUN"}
        requests.append((details, request))
    return requests


def run(requests, bridge: Bridge | None):
    matrix = {"execution": "offline" if bridge is None else "dedicated_server",
              "cards": [details for details, _ in requests], "passed": 0, "verdict": "NOT_RUN",
              "expectedSolid": sum(details["expectedSolid"] for details, _ in requests)}
    if bridge is None:
        return matrix
    for details, request in requests:
        print(f"MTB {details['taskId']} {details['mode']} {details['at']}", file=sys.stderr, flush=True)
        try:
            receipt = bridge.run(request, strict_capabilities=True)
            details.update(duplicate=receipt["duplicate"], sha256=receipt["sha256"])
            summary = bridge.wait(receipt["taskId"], timeout=request["limits"]["seconds"] + 30)
            if (summary["worldSession"] != request["worldSession"] or
                    summary["sha256"] != receipt["sha256"]):
                raise BridgeError("REPORT_MISMATCH", "World session or scenario digest mismatch")
            results = summary["results"]
            details.update(state=summary["state"], verdict=summary["verdict"], assertions=summary["assertions"],
                           elapsedMs=summary["elapsedMs"], firstDifference=summary["firstDifference"],
                           usage=summary["usage"], worldSession=summary["worldSession"],
                           timing={key: item["timing"] for key, item in results.items() if "timing" in item},
                           scans={key: {"total": item["total"], "matched": item["matched"],
                                       "firstDifference": item.get("firstDifference")}
                                  for key, item in results.items() if "verified" in item and "total" in item})
            if summary["verdict"] != "PASS":
                matrix["verdict"] = summary["verdict"]
                return matrix
            if (results["scan"]["total"] != 0 or results["scan"]["solid"] != details["expectedSolid"]
                    or results["scan"]["sourceSha256"] != details["sourceSha256"]):
                raise BridgeError("REPORT_MISMATCH", "Unexpected full-world scan evidence")
            details["witnesses"] = [results[name] for name in ("probe0", "probe1") if name in results]
        except BridgeError as error:
            details.update(verdict="BLOCKED", error=error.as_dict())
            matrix["verdict"] = "BLOCKED"
            return matrix
        except (KeyError, TypeError) as error:
            details.update(verdict="BLOCKED", error={"code": "INVALID_REPORT", "message": str(error)})
            matrix["verdict"] = "BLOCKED"
            return matrix
        matrix["passed"] += 1
    matrix["verdict"] = "PASS"
    return matrix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--root", type=Path, help="trusted MTB queue root, defaults to MTB_ROOT")
    parser.add_argument("--at", type=int, nargs=3, default=[960, 24, 960], help="minimum corner of the first slot")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--cards", choices=ORDER, nargs="+", default=["T01", "T02"])
    group.add_argument("--all", action="store_true", help="all v1 cards, largest last")
    parser.add_argument("--actor", default="alice")
    parser.add_argument("--run-id", default="native-v1", help="use a unique run for each new workspace")
    parser.add_argument("--verify", action="store_true", help="scan previous positions instead of rebuilding")
    parser.add_argument("--execute", action="store_true", help="submit the validated matrix to the isolated server")
    parser.add_argument("--out", type=Path, help="write the matrix report to a new file")
    args = parser.parse_args()
    bridge = Bridge(args.root) if args.execute else None
    status = bridge.status() if bridge is not None else None
    requests = prepare(args.fixtures, ORDER if args.all else args.cards, args.at, args.run_id,
                       session=status["worldSession"] if status else "offline",
                       status=status, verify=args.verify, actor=args.actor)
    output = args.out.open("x", encoding="utf-8", newline="\n") if args.out else sys.stdout
    try:
        report = run(requests, bridge)
        json.dump(report, output, ensure_ascii=False, indent=2)
        print(file=output)
    finally:
        if args.out:
            output.close()
    if args.execute and report["verdict"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except (BridgeError, OSError, ValueError, KeyError) as error:
        detail = error.as_dict() if isinstance(error, BridgeError) else {
            "code": "MATRIX_ERROR", "message": str(error)}
        print(json.dumps({"error": detail}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
