"""One-shot ordered batches. The game still sees only ordinary protocol 1.0 requests."""
from __future__ import annotations

import re
import time

from .bridge import Bridge, POLL, _io
from .protocol import (ASSERTIONS, MAX_BYTES, MAX_LIMITS, BridgeError, _tree, canonical, digest,
                       integer, loads, valid_id, validate)
from .store import _guard, _new_file

MAX_CASES = 32
MAX_TIMEOUT = 7200
VOLATILE = {"tick", "heartbeatMs", "lastTickMs", "state", "currentTask", "ready", "heartbeatAgeMs"}


def _require(ok, message, code="INVALID_BATCH"):
    if not ok:
        raise BridgeError(code, message)


def _environment(info):
    return digest(canonical({k: v for k, v in info.items() if k not in VOLATILE}))


def _unused(store, task):
    _require(store.request(task) is None and not store.started(task)
             and store._read("inbox", task + ".ready", size=0) is None
             and store._read("cancel", task + ".cancel", size=0) is None,
             "batch requires unused task IDs", "REQUEST_CONFLICT")


def _prepare(bridge, cases):
    _require(type(cases) is list and 1 <= len(cases) <= MAX_CASES, "expected 1..32 cases")
    _tree(cases)
    raw = canonical(cases)
    _require(len(raw) <= MAX_BYTES, "batch exceeds 8 MiB", "TOO_LARGE")
    cases = loads(raw)  # freeze the caller's data before touching the queue
    info = bridge._active()
    _require(info.get("side") == "dedicated_server" and info.get("world") == "MTB_Test"
             and valid_id(info.get("instance")) and isinstance(info.get("bounds"), dict)
             and isinstance(info.get("actors"), list) and isinstance(info.get("limits"), dict),
             "expected dedicated test server and actor policy", "INVALID_STATUS")
    run = None
    ids, tasks = set(), []
    steps = 0
    totals = dict.fromkeys(MAX_LIMITS, 0)
    for index, case in enumerate(cases):
        try:
            _require(isinstance(case, dict) and {"scenario", "expected"} <= case.keys()
                     and case.keys() <= {"scenario", "expected", "code", "after"}, "invalid case fields")
            scene, expected, after = case["scenario"], case["expected"], case.get("after", [])
            identity = validate(scene, info, strict_capabilities=True)
            run = run or scene["runId"]
            key = scene["requestId"]
            _require(scene["runId"] == run and key.lower() not in {i.lower() for i in ids},
                     "use one runId and distinct request IDs")
            _require(isinstance(after, list) and all(valid_id(dep) and dep in ids for dep in after)
                     and len(set(after)) == len(after), "dependencies must name distinct earlier cases")
            ids.add(key)
            has_checks = any(step["op"] in ASSERTIONS for step in scene["steps"])
            if expected == "BLOCKED":
                _require(isinstance(case.get("code"), str) and re.fullmatch("[A-Z][A-Z_0-9]{0,63}", case["code"]),
                         "expected BLOCKED requires a specific error code")
            else:
                _require("code" not in case and expected == ("PASS" if has_checks else "OBSERVED"),
                         "expected verdict does not match the scenario's assertions")
            steps += len(scene["steps"])
            for name in totals:
                totals[name] += scene["limits"][name]
            _require(steps <= 4096 and totals["seconds"] <= MAX_TIMEOUT
                     and all(totals[k] <= MAX_LIMITS[k] * 8 for k in totals),
                     "combined scenario limits exceeded", "BUDGET_EXCEEDED")
            _unused(bridge._store, identity["taskId"])
            row = dict(taskId=identity["taskId"], sha256=identity["sha256"], expected=expected,
                       after=after, submitted=False, state="NOT_RUN", matched=False)
            if expected == "BLOCKED":
                row["expectedCode"] = case["code"]
            tasks.append(row)
        except BridgeError as exc:
            exc.details["caseIndex"] = index
            raise
    _require(bridge._store._read("batches", run.lower() + ".json", size=MAX_BYTES) is None,
             "batch runId already claimed", "BATCH_EXISTS")
    plan = dict(runId=run, worldSession=info["worldSession"], sha256=digest(raw), environmentSha256=_environment(info),
                tasks=tasks, limits=totals, steps=steps)
    return plan, cases, raw


@_io
def preflight_batch(bridge: Bridge, cases: list[dict]) -> dict:
    """Check all cases without reserving any ID or submitting a task."""
    return _prepare(bridge, cases)[0]


def _remaining(deadline, cancelled):
    if cancelled is not None and cancelled.is_set():
        raise BridgeError("CALL_CANCELLED", "no further cases will be submitted")
    left = deadline - time.monotonic()
    if left <= 0:
        raise BridgeError("WAIT_TIMEOUT", "batch deadline reached")
    return left


def _ready(bridge, plan, previous, deadline, cancelled):
    settle_until = time.monotonic() + 2
    while True:
        _remaining(deadline, cancelled)
        info = bridge._active()
        _require(info["worldSession"] == plan["worldSession"], "world session changed", "STALE_SESSION")
        _require(_environment(info) == plan["environmentSha256"], "game policy changed", "ENVIRONMENT_CHANGED")
        if info["state"] == "READY" and info.get("currentTask") is None:
            folder = bridge._store._file("inbox")
            _require(not _guard(folder, directory=True, missing=True) or not any(folder.iterdir()),
                     "another submission is pending", "BATCH_BUSY")
            return
        # The current task can remain in status.json briefly after publishing summary.json.
        current = info.get("currentTask")
        _require(time.monotonic() < settle_until and current and
                 (current == previous or (previous is None and
                  bridge._store.report(current, "summary.json", optional=True) is not None)),
                 "another task is active", "BATCH_BUSY")
        time.sleep(min(POLL, _remaining(deadline, cancelled)))


def _wait(bridge, task, deadline, cancelled):
    while True:
        try:
            seconds = _remaining(deadline, cancelled)
            return bridge.wait(task, timeout=min(seconds, 0.5) if cancelled is not None else seconds)
        except BridgeError as exc:
            if exc.code != "WAIT_TIMEOUT" or cancelled is None:
                raise
            _remaining(deadline, cancelled)


def _receipt(bridge, plan, scene, row, summary):
    task = row["taskId"]
    _require(summary.get("taskId") == task and summary.get("sha256") == row["sha256"]
             and canonical(bridge.export(task)) == canonical(scene)
             and _environment(bridge.report(task, "environment.json")) == plan["environmentSha256"],
             "task, scenario or environment mismatch", "INVALID_REPORT")
    steps = scene["steps"]
    mode = "controlled_ticks" if any(step["op"] == "time.window" for step in steps) else "real_ticks"
    state, verdict = summary["state"], summary["verdict"]
    error = summary.get("firstDifference")
    _require(integer(summary.get("assertions"), 0, len(steps)) and (error is None or isinstance(error, dict)),
             "invalid task evidence", "INVALID_REPORT")
    if state == "FINISHED":
        _require(summary.get("actor") == scene["actor"]["id"] and summary.get("actorKind") == scene["actor"]["kind"]
                 and summary.get("mode") == mode, "wrong actor or mode", "INVALID_REPORT")
    if verdict in ("PASS", "OBSERVED"):
        checks = [step["id"] for step in steps if step["op"] in ASSERTIONS]
        results = summary.get("results")
        _require(state == "FINISHED" and error is None and summary.get("completed") == len(steps)
                 and isinstance(results, dict) and results.keys() == {step["id"] for step in steps}
                 and summary["assertions"] == len(checks) and bool(checks) == (verdict == "PASS")
                 and all(isinstance(results[k], dict) and results[k].get("passed") is True for k in checks),
                 "unsubstantiated success", "INVALID_REPORT")
    matched = state == "FINISHED" and verdict == row["expected"]
    if matched and verdict == "BLOCKED":
        completed = summary.get("completed")
        results = summary.get("results")
        _require(integer(completed, 0, len(steps) - 1) and isinstance(results, dict)
                 and results.keys() == {s["id"] for s in steps[:completed]}
                 and error and error.get("step") == steps[completed]["id"],
                 "blocked task does not identify the first incomplete step", "INVALID_REPORT")
        checks = [s["id"] for s in steps[:completed] if s["op"] in ASSERTIONS]
        _require(steps[completed]["op"] not in ASSERTIONS and summary["assertions"] == len(checks)
                 and all(isinstance(results[k], dict) and results[k].get("passed") is True for k in checks),
                 "unsubstantiated checks before expected block", "INVALID_REPORT")
        matched = not error.get("pendingIntent") and error.get("code") == row["expectedCode"]
    row.update(state=state, verdict=verdict, assertions=summary["assertions"], matched=matched,
               elapsedMs=summary.get("elapsedMs"), mode=summary.get("mode"))
    if error:
        # Keep bounded diagnostics. The full report remains accessible by task ID.
        row["firstDifference"] = {k: v for k, v in error.items()
                                  if k in ("code", "step", "xyz", "field", "expected", "actual", "pendingIntent")
                                  and len(canonical(v)) <= 512}
    return matched


@_io
def run_batch(bridge: Bridge, cases: list[dict], *, timeout=300, cancelled=None) -> dict:
    """Run in order on one exclusive server. Never retry a write, roll back, or infer a PASS."""
    _require(type(timeout) in (float, int) and 0 < timeout <= MAX_TIMEOUT, "invalid batch timeout")
    deadline = time.monotonic() + timeout
    plan, cases, raw = _prepare(bridge, cases)
    store = bridge._store
    session = plan["worldSession"]
    run = plan["runId"].lower()
    lock = store._file("batches", session + ".lock", create=True)
    _require(_new_file(lock, plan["sha256"].encode("ascii")), "batch already active or unresolved", "BATCH_BUSY")
    release = True
    try:
        _require(store._read("batches", run + ".result.json", size=MAX_BYTES) is None,
                 "batch result already exists", "BATCH_EXISTS")
        _require(_new_file(store._file("batches", run + ".json"), raw), "batch already claimed", "BATCH_EXISTS")
        previous = None
        matched = set()
        plan.update(status="STOPPED", matched=False)
        for case, row in zip(cases, plan["tasks"]):
            task, scene = row["taskId"], case["scenario"]
            try:
                _require(set(row["after"]) <= matched, "prerequisite not satisfied", "DEPENDENCY_FAILED")
                _ready(bridge, plan, previous, deadline, cancelled)
                _unused(store, task)
                _remaining(deadline, cancelled)
                release = False  # no new batch in this session if publication or completion is uncertain
                row.update(submitted=None, state="UNVERIFIED")
                receipt = bridge.run(scene, strict_capabilities=True)
                _require(receipt.get("duplicate") is False and receipt.get("taskId") == task
                         and receipt.get("sha256") == row["sha256"], "unexpected submission", "REQUEST_CONFLICT")
                row.update(submitted=True, state="PENDING")
                summary = _wait(bridge, task, deadline, cancelled)
                row["state"] = "UNVERIFIED"
                ok = _receipt(bridge, plan, scene, row, summary)
                release = ok
                if not ok:
                    plan.update(stoppedAt=task, reason="UNEXPECTED_RESULT")
                    break
                previous = task
                matched.add(scene["requestId"])
            except (BridgeError, OSError) as exc:
                plan.update(stoppedAt=task, reason=exc.code if isinstance(exc, BridgeError) else "IO_ERROR")
                if not release:
                    plan["unresolved"] = task
                break
        else:
            plan.update(status="MATCHED", matched=True)
        plan["quarantined"] = not release
        _require(_new_file(store._file("batches", run + ".result.json"), canonical(plan)),
                 "batch result already exists", "BATCH_EXISTS")
        return plan
    finally:
        if release:
            lock.unlink()
