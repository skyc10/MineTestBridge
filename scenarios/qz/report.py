"""Read-only, shareable evidence matrix for Qz builds. No player names, paths, PNGs or geometry."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from audit import audit
from run import ROOT, fixture, validate_plan
from mtb.protocol import valid_id


def extract(folder, model):
    checked = audit(folder)
    summary = json.loads((folder / "summary.json").read_bytes())
    environment = json.loads((folder / "environment.json").read_bytes())
    results = summary["results"]
    png = results["png"]
    job = results["job"]
    expected = validate_plan(model)
    if (expected["volume"] != checked["cells"] or expected["solid"] != job["client"]["itemsUsed"]
            or model["sourceSha256"] != png["sha256"]
            or {f"{m['block']}@{m['meta']}": m["count"] for m in png["materials"]} != expected["materials"]):
        raise ValueError("Current fixture differs from this run")
    elapsed = summary["elapsedMs"]
    if "scan" not in results:
        for suffix in ("-before", "-after"):
            elapsed += json.loads((folder.with_name(folder.name + suffix) / "summary.json").read_bytes())["elapsedMs"]
    performance = {}
    for phase in ("empty", "projection", "complete"):
        if phase + "Frames" in results and phase + "Ticks" in results:
            f = results[phase + "Frames"]["client"]
            t = results[phase + "Ticks"]
            performance[phase] = {"ticks": t["samples"], "frames": f["frames"], "tickP95ms": t["p95Ms"],
                                  "frameP95ms": f["p95Ms"], "meanFps": round(f["meanFps"], 2)}
    return {"taskId": summary["taskId"], "assertions": checked["assertions"], "mode": summary["mode"],
            "batches": sum(name.startswith("stock") for name in results),
            "supplyMethod": results["supply"]["client"].get("method", "replenishMaterials"),
            "standby": "standby" in results, "returnedToView": "returnCamera" in results,
            "placed": job["client"]["placed"], "preserved": job["client"]["already"],
            "matched": checked["matched"], "constructionTicks": job["server"]["elapsedTicks"],
            "elapsedMs": elapsed, "performance": performance, "minecraft": environment["minecraft"],
            "forge": environment["forge"], "qz": environment["mods"]["qz_architect"],
            "adapter": environment["adapters"]["qz"], "sourceSha256": environment["build"]["sourceSha256"]}


def matrix(root, fixtures, runs, cards=None, additional_roots=()):
    if not all(valid_id(run) for run in runs):
        raise ValueError("Invalid run ID")
    catalog = [row["id"] for row in json.loads((fixtures / "index.json").read_bytes())]
    if cards is None:
        cards = catalog
    if len(set(cards)) != len(cards) or not cards or set(cards) - set(catalog):
        raise ValueError("Choose distinct card IDs from the local index")
    roots = [r.resolve(strict=True) for r in (root, *additional_roots)]
    if len(set(roots)) != len(roots) or not all((r / "runs").is_dir() for r in roots):
        raise ValueError("Choose distinct MTB exchange directories containing runs")
    rows = []
    for code in cards:
        model = fixture(fixtures, code)
        record = {"card": code, "verdict": "NOT_RUN"}
        rows.append(record)
        seen = False
        for folder in (base / "runs" / f"{run}.{code}-build" for base in roots for run in runs):
            if not folder.exists():
                continue
            if folder.resolve().parent != folder.parent:
                raise ValueError("Redirected task directory")
            if seen:
                raise ValueError(f"{code}: multiple builds selected. Use one run per card")
            seen = True
            if not (folder / "summary.json").is_file():
                record.update(verdict="BLOCKED", reason="NO_TERMINAL_RECORD")
                continue
            summary = json.loads((folder / "summary.json").read_bytes())
            if summary["verdict"] != "PASS":
                record.update(verdict=summary["verdict"], reason=(summary.get("firstDifference") or {}).get("code"))
                continue
            try:
                info = extract(folder, model)
                if info["taskId"] != folder.name:
                    raise ValueError("Wrong task")
                record.update(verdict="PASS", **info)
            except (ValueError, KeyError, TypeError, OSError):
                record.update(verdict="BLOCKED", reason="AUDIT_FAILED")
    passed = [row for row in rows if row["verdict"] == "PASS"]
    totals = {key: sum(row[key] for row in passed) for key in
              ("matched", "placed", "preserved", "batches", "assertions", "elapsedMs")}
    return {"selected": len(cards), "passed": len(passed), "totalsFromVerifiedRuns": totals, "cards": rows}


def markdown(data):
    lines = ["| 卡片 | 结果 | 任务 | 批次 | 放置 | 保留 | 匹配 | 断言 | 施工 tick | 总毫秒 |",
             "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in data["cards"]:
        fields = ("card", "verdict", "taskId", "batches", "placed", "preserved", "matched", "assertions",
                  "constructionTicks", "elapsedMs")
        lines.append("| " + " | ".join(str(row.get(key, "—")) for key in fields) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="MTB exchange directory")
    parser.add_argument("--additional-root", action="append", type=Path, default=[],
                        help="Another isolated exchange directory, repeatable")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--run-id", nargs="+", required=True, help="Choose one run per card")
    parser.add_argument("--cards", nargs="+", help="Defaults to all indexed cards")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    output = matrix(args.root, args.fixtures, args.run_id, args.cards, args.additional_root)
    print(markdown(output) if args.markdown else json.dumps(output, indent=2))
    if output["passed"] != output["selected"]:
        raise SystemExit(1)
