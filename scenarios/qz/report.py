"""Read-only, shareable evidence matrix for Qz builds. No player names, paths, PNGs or geometry."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from evidence import ERRORS, check, check_hash, fingerprint, regular
from progress import inspect_build, reason
from run import ROOT, fixture
from mtb.protocol import loads, valid_id


def extract(snapshot, phases):
    """Export a whitelisted subset of a *single* validated snapshot, without reading files again."""
    checked = snapshot["audit"]
    summary = phases["build"].summary
    results = summary["results"]
    job = results["job"]
    elapsed = sum(phase.summary["elapsedMs"] for phase in phases.values())
    method = results["supply"]["client"].get("method", "replenishMaterials")
    check(method in ("fillMaterial", "replenishMaterials"), "UNSUPPORTED_DEPOSIT_METHOD")
    check(type(job["server"]["elapsedTicks"]) is int and job["server"]["elapsedTicks"] >= 0,
          "INVALID_CONSTRUCTION_TIME")
    performance = {}
    for phase in ("empty", "projection", "complete"):
        if phase + "Frames" in results and phase + "Ticks" in results:
            f = results[phase + "Frames"]["client"]
            t = results[phase + "Ticks"]
            performance[phase] = {"ticks": t["samples"], "frames": f["frames"], "tickP95ms": t["p95Ms"],
                                  "frameP95ms": f["p95Ms"], "meanFps": round(f["meanFps"], 2)}
            check(all(type(n) in (float, int) and n >= 0 for n in performance[phase].values()),
                  "INVALID_SAMPLING")
    return {"taskId": summary["taskId"], "assertions": checked["assertions"], "mode": summary["mode"],
            "batches": sum(name.startswith("stock") for name in results),
            "supplyMethod": method,
            "checkedSourceSlots": snapshot["materials"]["checkedSourceSlots"],
            "confirmedManualSlots": snapshot["materials"]["confirmedSlots"],
            "standby": "standby" in results, "returnedToView": "returnCamera" in results,
            "placed": job["client"]["placed"], "preserved": job["client"]["already"],
            "matched": checked["matched"], "constructionTicks": job["server"]["elapsedTicks"],
            "elapsedMs": elapsed, "performance": performance, **snapshot["build"]}


def matrix(root, fixtures, runs, cards=None, additional_roots=(), *, historical=False, require_clean=False,
           expected_commit=None, expected_source_sha256=None, expected_jar_sha256=None):
    expected = {key: value for key, value in (("sourceCommit", expected_commit),
                ("sourceSha256", expected_source_sha256), ("jarSha256", expected_jar_sha256)) if value is not None}
    for key, value in expected.items():
        check_hash(key, value)
    if (expected or require_clean) and historical:
        raise ValueError("A historical summary cannot be a pinned candidate")
    if not runs or not all(valid_id(run) for run in runs) or len(set(runs)) != len(runs):
        raise ValueError("Invalid run ID")
    catalog = [row["id"] for row in loads((fixtures / "index.json").read_bytes())]
    if not all(valid_id(code) for code in catalog) or len(set(catalog)) != len(catalog):
        raise ValueError("Invalid card IDs in index")
    if cards is None:
        cards = catalog
    if len(set(cards)) != len(cards) or not cards or set(cards) - set(catalog):
        raise ValueError("Choose distinct card IDs from the local index")
    roots = [root, *additional_roots]
    if not all(regular(r, directory=True) and regular(r / "runs", directory=True) for r in roots):
        raise ValueError("Choose local MTB exchange directories containing runs")
    if len(set(r.resolve(strict=True) for r in roots)) != len(roots):
        raise ValueError("Choose distinct MTB exchange directories containing runs")
    rows = []
    builds = []
    missing_identity = False
    for code in cards:
        model = fixture(fixtures, code)
        record = {"card": code, "verdict": "NOT_RUN"}
        rows.append(record)
        seen = False
        for folder in (base / "runs" / f"{run}.{code}-build" for base in roots for run in runs):
            if not any(regular(folder.with_name(folder.name + suffix), directory=True)
                       for suffix in ("", "-before", "-after")):
                continue
            if seen:
                raise ValueError(f"{code}: multiple builds selected. Use one run per card")
            seen = True
            try:
                snapshot, phases = inspect_build(folder, fixtures, model)
                if any(info.get("reason") == "MISSING_BUILD_IDENTITY" for info in snapshot["phases"].values()):
                    missing_identity = True
                for phase in phases.values():
                    # Different stages of the same experiment may themselves be a rejected mixture.
                    identity = fingerprint(phase.env)
                    if identity not in builds:
                        builds.append(identity)
                if "build" in snapshot:
                    record["buildIndex"] = builds.index(snapshot["build"]) + 1
                if snapshot["verdict"] == "PASS":
                    record.update(verdict="PASS", **extract(snapshot, phases))
                else:
                    record.update({k: snapshot[k] for k in ("taskId", "reason", "verdict", "missingPhases",
                                  "stoppedPhase", "nextAction") if k in snapshot})
                    if "materials" in snapshot:
                        record["progress"] = {k: snapshot["materials"][k] for k in
                                              ("confirmedBatches", "plannedBatches", "checkedSourceSlots", "issuedUnconfirmed",
                                               "confirmedTransferred", "itemsUsed")}
            except ERRORS as exc:
                record.update(verdict="BLOCKED", reason=reason(exc))
    passed = [row for row in rows if row["verdict"] == "PASS"]
    totals = {key: sum(row[key] for row in passed) for key in
              ("matched", "placed", "preserved", "batches", "assertions", "elapsedMs")}
    if historical:
        scope = "HISTORICAL_MIXED" if len(builds) > 1 else "HISTORICAL"
    elif len(builds) > 1:
        scope = "REJECTED_MIXED_BUILD"
    elif missing_identity:
        scope = "REJECTED_MISSING_BUILD"
    elif not builds:
        scope = "NO_VERIFIED_BUILD"
    elif builds[0]["sourceDirty"] is True or (require_clean and builds[0]["sourceDirty"] is not False):
        scope = "REJECTED_UNCLEAN_BUILD"
    elif any(builds[0][key] != value for key, value in expected.items()):
        scope = "REJECTED_UNEXPECTED_BUILD"
    else:
        scope = "CANDIDATE"
    accepted = len(passed) if scope == "CANDIDATE" else 0
    return {"scope": scope, "selected": len(cards), "passed": len(passed) if historical else accepted,
            "candidatePassed": accepted, "individuallyVerified": len(passed),
            "expectedBuild": expected, "requireClean": require_clean, "builds": builds,
            "totalsFromVerifiedRuns": totals, "cards": rows}


def markdown(data):
    lines = [f"**{data['scope']}**　单卡复核 {data['individuallyVerified']}/{data['selected']}，"
             f"同一候选通过 {data['candidatePassed']}/{data['selected']}", ""]
    for i, b in enumerate(data["builds"], 1):
        status = {True: "有本地修改", False: "干净", None: "未记录"}[b["sourceDirty"]]
        lines.append(f"- 构建 {i}　提交 `{b['sourceCommit']}`，源码 `{b['sourceSha256']}`，"
                     f"JAR `{b['jarSha256']}`，工作树{status}")
    lines += ["", "| 卡片 | 单卡结果 | 原因 | 构建 | 任务 | 批次 | 放置 | 保留 | 匹配 | 断言 | 施工 tick | 总毫秒 |",
              "| --- | --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in data["cards"]:
        fields = ("card", "verdict", "reason", "buildIndex", "taskId", "batches", "placed", "preserved", "matched", "assertions",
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
    parser.add_argument("--historical", action="store_true", help="Summarize individually verified history only")
    parser.add_argument("--require-clean", action="store_true", help="Require a recorded clean build")
    parser.add_argument("--expected-commit", help="Pin a 40-digit Git commit")
    parser.add_argument("--expected-source-sha256", help="Pin a source tree SHA-256")
    parser.add_argument("--expected-jar-sha256", help="Pin the main server JAR SHA-256")
    args = parser.parse_args()
    try:
        output = matrix(args.root, args.fixtures, args.run_id, args.cards, args.additional_root,
                        historical=args.historical, require_clean=args.require_clean, expected_commit=args.expected_commit,
                        expected_source_sha256=args.expected_source_sha256, expected_jar_sha256=args.expected_jar_sha256)
    except ERRORS as exc:
        parser.exit(1, json.dumps({"scope": "BLOCKED", "reason": reason(exc)}) + "\n")
    print(markdown(output) if args.markdown else json.dumps(output, indent=2))
    if output["passed"] != output["selected"]:
        raise SystemExit(1)
