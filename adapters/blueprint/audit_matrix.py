"""Audit native build and cold-readback archives. No server, submission, replay or world writes."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
import zipfile

if __package__:
    from . import run_matrix as matrix
else:
    import run_matrix as matrix
from mtb import Bridge, BridgeError, canonical, loads, validate
from mtb.protocol import digest, valid_id
from mtb.store import Store

bp = matrix.bp
sys.path.insert(0, str(matrix.ROOT / "tools"))
import instance as lab  # reuse the supervisor's link checks, tree hashes and world name

AIR = "minecraft:air@0"
STONE = "minecraft:stone@0"
COUNTS = ("missing", "extra", "wrong", "changed", "preservedChanged", "unloaded")
ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, BridgeError, zipfile.BadZipFile)


def require(ok, field):
    if not ok:
        raise ValueError(field)


def trusted_input(path):
    # Normalize ".." across independently chosen Windows roots, keeping symlinks visible.
    return lab.safe(Path(os.path.abspath(path)))


def match(record, expected, label):
    """Check selected fields, keeping JSON booleans distinct from integer counts."""
    for key, value in expected.items():
        field = f"{label}.{key}"
        require(isinstance(record, dict) and key in record and canonical(record[key]) == canonical(value), field)


def check_journal(bridge, summary, steps):
    task = summary["taskId"]
    stream = bridge.events(task)
    seq, tick = 0, summary["startedTick"]

    def take(kind, step=None):
        nonlocal seq, tick
        event = next(stream, None)
        seq += 1
        require(event is not None, f"missing event {seq}")
        actor = "" if seq == 1 else summary["actor"]
        match(event, {"seq": seq, "runId": summary["runId"], "requestId": summary["requestId"],
                      "actor": actor, "actorKind": "server_actor" if actor else ""}, f"event {seq}")
        require(type(event["tick"]) is int and tick <= event["tick"] <= summary["endedTick"], "event.tick")
        # Engine timestamps queued progress at publication, but CONFIRMED at the earlier
        # game-thread observation. Only intents and confirmations advance the observation clock.
        if event["type"] != "PROGRESS":
            tick = event["tick"]
        if step is not None:
            match(event, {"step": step["id"], "op": step["op"]}, f"event {seq}")
        else:
            require("step" not in event and "op" not in event, f"unexpected step at event {seq}")
        require(event["type"] in kind, f"unexpected event {seq}")
        return event

    first = take({"RECEIVED"})
    match(first, {"tick": summary["startedTick"], "data": {"sha256": summary["sha256"]}}, "received")
    for step in steps:
        action = step["op"]
        mode = {"assert.equal": "control", "wait.ticks": "control", "world.set": "fixture",
                "blueprint.build": "fixture", "fault.remove": "fault"}.get(action, "observe")
        match(take({"INTENT"}, step)["data"], {"at": step.get("at"), "mode": mode}, step["id"])
        intent_tick = tick
        while True:
            event = take({"CONFIRMED", "PROGRESS"}, step)
            if event["type"] == "CONFIRMED":
                result = summary["results"][step["id"]]
                match(event, {"data": result}, f"confirmed {step['id']}")
                require(intent_tick <= result.get("firstTick", tick) <= tick, "result outside intent window")
                if "tick" in result or "lastTick" in result:
                    require(result.get("tick", result.get("lastTick")) == tick, "result tick")
                break
    last = take({"FINISHED"})
    match(last, {"tick": summary["endedTick"], "data": {"verdict": "PASS", "firstDifference": None}}, "finished")
    require(next(stream, None) is None, "events after FINISHED")
    return seq


def check_results(details, scene, summary, diff):
    """Recompute geometry, materials and both intentional differences from the frozen input."""
    results = summary["results"]
    steps = {step["id"]: step for step in scene["steps"]}
    plan = next(s["plan"] for s in steps.values() if "plan" in s)
    g = bp.Placement(plan["size"], details["at"], rotation=details["rotation"], mirror=details["mirror"])
    info = bp.validate_plan(plan)
    volume = info["volume"]
    materials = Counter()
    for entry, count in zip(plan["palette"], info["supply"]):
        item = bp._oriented(entry, g)
        materials[f"{item['block']}@{item['meta']}"] += count
    base = {**g.fields(), "size": g.size, "origin": g.origin, "coordinateSystem": "world_xyz",
            "sourceSha256": plan["sourceSha256"], "chunkCount": g.chunks,
            "volume": volume, "solid": info["solid"], "preserve": info["preserve"],
            "explicitAir": 0, "otherObserved": 0, "materials": dict(materials)}
    expected_diff = {"coordinateSystem": "world_xyz", "total": 0, "scans": {}}
    require(results.keys() == steps.keys(), "result IDs")
    checks = 0
    for name, step in steps.items():
        row, op = results[name], step["op"]
        if op == "assert.equal":
            checks += 1
            actual = results
            for key in step["field"].split("."):
                actual = actual[key]
            require(canonical(actual) == canonical(step["expected"]), step["field"])
            match(row, {"passed": True, "field": step["field"], "expected": actual, "actual": actual}, name)
        elif op == "world.get":
            match(row, {"xyz": step["at"], "loaded": True, "tile": False}, name)
        elif op in ("fault.remove", "world.set"):
            block = {"block": step["block"], "meta": step.get("meta", 0)}
            air = {"block": "minecraft:air", "meta": 0}
            position = {"xyz": step["at"], "tile": False, "loaded": True}
            before, after = (block, air) if op == "fault.remove" else (air, block)
            match(row["before"], {**position, **before}, name + ".before")
            match(row, {**position, **after, "method": "native_fixture"}, name)
        elif op == "wait.ticks":
            require(row["elapsed"] >= step["ticks"], name)
        elif op.startswith("blueprint."):
            match(row, base, name)
            require(summary["startedTick"] <= row["firstTick"] <= row["lastTick"] <= summary["endedTick"],
                    name + ".tick")
            if name == "build":
                match(row, {"path": "native_fixture", "placed": info["solid"], "beforeAir": info["solid"],
                            "observedMaterials": dict(materials)}, name)
                continue
            seen = Counter(materials) if name != "before" else Counter()
            if "marker" in steps and name != "clean":
                seen[STONE] += 1
            fault = None
            if name == "damaged":
                remove = steps["remove"]
                lost = f"{remove['block']}@{remove['meta']}"
                seen[lost] -= 1
                fault = {"kind": "missing", "xyz": remove["at"], "local": list(next(bp.cells(plan))[0]),
                         "expected": lost, "actual": AIR}
            if name == "blocked":
                fault = {"kind": "extra", "xyz": steps["marker"]["at"], "local": bp._first_preserve(plan),
                         "expected": AIR, "actual": STONE}
            solid = seen.total()
            seen[AIR] = volume - solid
            match(row, {"scanned": volume, "nonAir": solid, "observedMaterials": dict(+seen)}, name)
            if op == "blueprint.capture":
                continue
            total = int(fault is not None)
            counts = {key: int(fault is not None and key == fault["kind"]) for key in COUNTS}
            chunks = []
            if fault:
                x, _, z = fault["xyz"]
                chunks = [{"chunk": [x // 16, z // 16], **counts, "total": 1, "firstDifference": fault}]
                expected_diff.update(total=1, firstDifference=fault)
            match(row, {**counts, "comparison": "clearance" if step.get("clearance") else "plan_and_baseline",
                        "matched": volume - total, "total": total, "ignoredPreserve": 0, "offset": 0,
                        "verified": not fault, "truncated": False, "chunks": chunks,
                        "differences": [fault] if fault else []}, name)
            require(row.get("firstDifference") == fault, name + ".firstDifference")
            expected_diff["scans"][name] = row
    match(summary, {"completed": len(steps), "assertions": checks,
                    "usage": {"blocks": scene["limits"]["maxBlocks"], "chunks": g.chunks}}, "summary")
    require(canonical(expected_diff) == canonical(diff), "world-diff.json")
    return volume


def check_matrix_row(row, details, summary):
    results = summary["results"]
    fields = ("state", "verdict", "sha256", "worldSession", "assertions", "usage", "elapsedMs", "firstDifference")
    match(row, {**details, **{k: summary[k] for k in fields},
                "witnesses": [results[n] for n in ("probe0", "probe1") if n in results],
                "timing": {k: v["timing"] for k, v in results.items() if "timing" in v},
                "scans": {k: {field: v.get(field) for field in ("total", "matched", "firstDifference")}
                          for k, v in results.items() if "verified" in v}}, "matrix")


def check_task(bridge, root, details, expected, summary, row, matrix_rows):
    task = details["taskId"]
    row.update(reported=summary["verdict"], state=summary["state"], sha256=summary.get("sha256"),
               firstDifference=summary.get("firstDifference"))
    require(summary["verdict"] == "PASS", "original task did not pass")
    match(summary, {"actor": expected["actor"]["id"], "actorKind": "server_actor", "mode": "real_ticks",
                    "firstDifference": None, "state": "FINISHED"}, "summary")
    recorded = bridge.export(task)  # checks the original scenario bytes, task ID and session
    expected["worldSession"] = summary["worldSession"]
    require(canonical(recorded) == canonical(expected), "scenario differs from frozen matrix")
    env = bridge.report(task, "environment.json")
    match(env, {"side": "dedicated_server", "mode": "real_ticks", "serverOnly": True,
                "world": lab.WORLD, "dimension": 0, "minecraft": "1.7.10", "forge": "10.13.4.1614",
                "worldSession": summary["worldSession"], "writes": True}, "environment")
    require(valid_id(env["instance"]) and type(env["seed"]) is int, "world identity")
    for value in (env["jarSha256"], env["build"]["sourceSha256"]):
        require(re.fullmatch("[a-f0-9]{64}", value), "build digest")
    match(env["build"], {"target": "1.7.10-10.13.4.1614", "version": env["mods"]["minetestbridge"]}, "build")
    receipt = validate(expected, env, strict_capabilities=True)
    match(summary, {"sha256": receipt["sha256"]}, "request")
    incoming = Store(root).request(task)
    require(incoming is None or digest(incoming) == receipt["sha256"], "queued request digest")
    evidence = {"environment.json", "scenario.json", "events.jsonl", "world-diff.json", "report.md"}
    require(evidence <= set(summary["evidence"]), "evidence inventory")
    text = bridge.report(task, "report.md")
    require(all(v in text for v in (task, summary["sha256"], summary["worldSession"], "**PASS**")), "report.md")
    diff = bridge.report(task, "world-diff.json")
    volume = check_results(details, expected, summary, diff)
    if "firstDifference" in diff:
        row["expectedFault"] = diff["firstDifference"]
    events = check_journal(bridge, summary, expected["steps"])
    if matrix_rows is not None:
        check_matrix_row(matrix_rows[details["card"]], details, summary)
    require(type(summary["elapsedMs"]) is int and summary["elapsedMs"] >= 0, "summary.elapsedMs")
    row.update(check="PASS", assertions=summary["assertions"], scanned=volume, events=events)
    return env


def failure(error):
    if isinstance(error, BridgeError):
        return error.code
    if isinstance(error, ValueError):
        return str(error)[:160]
    return type(error).__name__


def phase(root, requests, matrix_file):
    entries = []
    result = {"cards": entries, "verdict": "NOT_RUN", "passed": 0, "assertions": 0, "scanned": 0}
    matrix_rows = None
    if matrix_file:
        try:
            report = loads(trusted_input(matrix_file).read_bytes())
            rows = {r["card"]: r for r in report["cards"]}
            require(len(rows) == len(report["cards"]) and set(rows) <= set(matrix.ORDER), "matrix card IDs")
            match(report, {"execution": "dedicated_server", "verdict": "PASS", "passed": len(rows),
                           "expectedSolid": sum(r["expectedSolid"] for r in rows.values())}, "matrix")
            matrix_rows = rows
        except FileNotFoundError:
            result["issue"] = "MISSING_MATRIX_REPORT"
        except ERRORS as error:
            result.update(verdict="FAIL", issue=failure(error))
    environment = None
    for details, expected in requests:
        row = {"card": details["card"], "taskId": details["taskId"], "at": details["at"],
               "size": details["size"], "rotation": details["rotation"], "mirror": details["mirror"],
               "sourceSha256": details["sourceSha256"], "check": "NOT_RUN"}
        entries.append(row)
        if root is None:
            continue
        try:
            bridge = Bridge(root)
            summary = bridge.report(row["taskId"])
        except BridgeError as error:
            if error.code not in ("NOT_FOUND", "WAIT_TIMEOUT"):
                row["check"] = "FAIL"
            row["issue"] = error.code
            continue
        try:
            env = check_task(bridge, root, details, expected, summary, row, matrix_rows)
            require(environment is None or canonical(env) == canonical(environment), "mixed environments")
            start = summary["startedMs"]
            end = start + summary["elapsedMs"]
            require(type(start) is int and start > 0, "summary.startedMs")
            if environment is None:
                environment = env
                result.update({k: env[k] for k in ("worldSession", "instance", "jarSha256", "build")})
                result.update(firstMs=start, lastMs=end)
            result.update(firstMs=min(start, result["firstMs"]), lastMs=max(end, result["lastMs"]))
            result["passed"] += 1
            result["assertions"] += row["assertions"]
            result["scanned"] += row["scanned"]
        except ERRORS as error:
            row.update(check="FAIL", issue=failure(error))
    if any(row["check"] == "FAIL" for row in entries):
        result["verdict"] = "FAIL"
    elif result["passed"] == len(entries) and "issue" not in result:
        result["verdict"] = "PASS"
    return result, environment


def cold_restore(snapshot, verify_root, build, verify, before, after):
    require(before["worldSession"] != after["worldSession"], "reused world session")
    require(before["instance"] != after["instance"], "cold restore requires a new instance")
    require(before["seed"] == after["seed"], "seed changed")
    require(build["lastMs"] <= verify["firstMs"], "overlapping phases")
    if snapshot is None:
        return {"verdict": "NOT_RUN", "issue": "MISSING_SNAPSHOT"}
    root = trusted_input(snapshot)
    raw = lab.safe(root / "manifest.json").read_bytes()
    manifest = loads(raw)
    match(manifest, {"kind": "mtb-cold-snapshot-v1", "instance": before["instance"]}, "manifest")
    stop = manifest["lastStop"]
    match(stop, {"clean": True, "exitCode": 0, "instance": before["instance"]}, "lastStop")
    require(stop["startMs"] <= build["firstMs"] and build["lastMs"] <= stop["stopMs"] <= verify["firstMs"],
            "cold stop outside evidence window")
    files = lab.tree_hashes(root / lab.WORLD)
    require("level.dat" in files and files == manifest["files"], "snapshot file hashes")
    identity = lab.safe(root / lab.WORLD / ".mtb-isolated").read_text("ascii").strip()
    require(identity == before["instance"], "snapshot world identity")
    for row in build["cards"]:
        # Every selected structure must have its overworld region(s) in the cold copy.
        x, _, z = row["at"]
        w, _, d = row["size"]
        for rx in range(x // 512, (x + w - 1) // 512 + 1):
            for rz in range(z // 512, (z + d - 1) // 512 + 1):
                require(f"region/r.{rx}.{rz}.mca" in files, "snapshot region missing")
    require(before["jarSha256"] in manifest["mods"].values(), "snapshot build JAR missing")
    policy = loads(trusted_input(Path(verify_root) / "policy.json").read_bytes())
    match(policy, {"snapshot": digest(raw), "profile": manifest["profile"], "instance": after["instance"]},
          "restore policy")
    for env in before, after:
        if "profile" in env:
            match(env, {"profile": manifest["profile"]}, "profile")
    if "snapshot" in after:
        match(after, {"snapshot": digest(raw)}, "restore environment")
    if "packSha256" in after:
        match(policy, {"packSha256": after["packSha256"]}, "pack identity")
    return {"verdict": "PASS", "snapshotSha256": digest(raw), "files": len(files),
            "binding": "environment_and_policy" if "snapshot" in after else "legacy_policy_only"}


def artifact(before, after, jar, cold):
    changes = [f for f in ("jarSha256", "packSha256", "profile", "mods", "adapters")
               if before.get(f) != after.get(f)]
    changes += ["build." + key for key in sorted(before["build"].keys() | after["build"].keys())
                if before["build"].get(key) != after["build"].get(key)]
    result = {"sameJar": before["jarSha256"] == after["jarSha256"], "changes": changes, "issues": []}
    issues = result["issues"]
    if changes:
        issues.append("ARTIFACT_CHANGED")
    if any(env["build"].get("sourceDirty") is not False or
           not re.fullmatch("[0-9a-f]{40}", env["build"].get("sourceCommit", "")) for env in (before, after)):
        issues.append("CLEAN_BUILD_UNPROVEN")
    if cold.get("binding") == "legacy_policy_only" or any(
            env.get("profile") not in ("forge", "gtnh") or not re.fullmatch("[0-9a-f]{64}", env.get("packSha256", ""))
            for env in (before, after)):
        issues.append("LEGACY_PROVENANCE")
    if jar is not None:
        candidate = trusted_input(jar)
        result["targetJarSha256"] = lab.sha(candidate)
        with zipfile.ZipFile(candidate) as z:
            key = "mtb/build.json"
            require(z.namelist().count(key) == 1 and z.getinfo(key).file_size <= 65536, "bad build metadata")
            metadata = loads(z.read(key))
        if any(result["targetJarSha256"] != env["jarSha256"] or canonical(metadata) != canonical(env["build"])
               for env in (before, after)):
            issues.append("TARGET_JAR_MISMATCH")
    result["verdict"] = "BLOCKED" if issues else ("PASS" if jar else "NOT_RUN")
    if jar is None:
        issues.append("NO_TARGET_JAR")
    return result


def verdict(*states):
    return next(s for s in ("FAIL", "NOT_RUN", "BLOCKED", "PASS") if s in states)


def audit(fixtures, build_root, verify_root=None, *, run_id="native-v1", verify_run_id=None,
          cards=matrix.ORDER, at=(960, 24, 960), actor="alice", snapshot=None, jar=None,
          build_report=None, verify_report=None):
    fixtures = trusted_input(fixtures)
    require(lab.sha(lab.safe(fixtures / "hashes.json")) == bp.V1_MANIFEST, "unexpected v1 manifest digest")
    planned = matrix.prepare(fixtures, cards, at, run_id, actor=actor)
    build, before = phase(build_root, planned, build_report)
    reads = matrix.prepare(fixtures, cards, at, verify_run_id or run_id, verify=True, actor=actor)
    verify, after = phase(verify_root, reads, verify_report)
    content = verdict(build["verdict"], verify["verdict"])
    cold, binary = {"verdict": "NOT_RUN"}, {"verdict": "NOT_RUN"}
    if content == "PASS":
        try:
            cold = cold_restore(snapshot, verify_root, build, verify, before, after)
        except ERRORS as error:
            cold = {"verdict": "FAIL", "issue": failure(error)}
        try:
            binary = artifact(before, after, jar, cold)
        except ERRORS as error:
            binary = {"verdict": "FAIL", "issue": failure(error)}
    return {"execution": "offline_archive_audit", "v1ManifestSha256": bp.V1_MANIFEST,
            "selected": len(cards), "allCards": set(cards) == set(matrix.ORDER),
            "expectedSolid": sum(d["expectedSolid"] for d, _ in planned),
            "build": build, "verify": verify, "contentVerdict": content,
            "coldRestore": cold, "artifact": binary, "verdict": verdict(content, cold["verdict"], binary["verdict"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=matrix.ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--build-root", type=Path, required=True, help="first archive's mtb directory")
    parser.add_argument("--verify-root", type=Path, help="restored archive's mtb directory")
    parser.add_argument("--run-id", default="native-v1", help="build run ID")
    parser.add_argument("--verify-run-id", help="defaults to --run-id")
    parser.add_argument("--cards", choices=matrix.ORDER, nargs="+", default=matrix.ORDER)
    parser.add_argument("--at", type=int, nargs=3, default=[960, 24, 960])
    parser.add_argument("--actor", default="alice")
    parser.add_argument("--build-report", type=Path, help="also check a saved run_matrix.py report")
    parser.add_argument("--verify-report", type=Path, help="also check the verification report")
    parser.add_argument("--snapshot", type=Path, help="cold snapshot directory with manifest.json")
    parser.add_argument("--jar", type=Path, help="designated main JAR for exact release verification")
    parser.add_argument("--out", type=Path, help="new audit report outside the archives")
    opts = vars(parser.parse_args())
    out = opts.pop("out")
    if out:
        for key in ("fixtures", "build_root", "verify_root", "snapshot"):
            if opts[key] and out.resolve().is_relative_to(opts[key].resolve()):
                parser.error("--out must be outside inputs")
    report = audit(**opts)
    body = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
    if out:
        with out.open("xb") as stream:
            stream.write(body)
    else:
        sys.stdout.buffer.write(body)
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ERRORS as error:
        print(json.dumps({"error": "AUDIT_INPUT", "issue": failure(error)}), file=sys.stderr)
        raise SystemExit(2)
