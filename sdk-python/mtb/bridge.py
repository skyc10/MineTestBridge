"""High-level bridge operations over the protocol 1.0 file exchange."""

from __future__ import annotations

import math
import os
import time
import uuid
from copy import deepcopy
from functools import wraps
from typing import Iterator

from .capture import Capture, read_capture
from .explore import candidates, check_page, read_actor
from .followup import followup
from .observation import verify_observation
from .protocol import (
    DEFAULT_LIMITS, PROTOCOL, BridgeError, canonical, check_task_id, digest, integer,
    loads, position, valid_id, validate,
)
from .reproduction import Reproduction, verified
from .store import REPORTS, Store

TERMINAL = frozenset({"FINISHED", "REJECTED", "CANCELLED", "TIMED_OUT", "INDETERMINATE"})
VERDICTS = frozenset({"PASS", "FAIL", "BLOCKED", "UNSUPPORTED", "NOT_RUN", "OBSERVED"})
POLL = 0.075


def _io(method):
    @wraps(method)
    def call(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except OSError as exc:
            raise BridgeError("IO_ERROR", "cannot access the private queue", errno=exc.errno) from exc
    return call


def _seconds(value, maximum=86400):
    if type(value) not in (int, float) or not 0 <= value <= maximum or not math.isfinite(value):
        raise BridgeError("INVALID_ARGUMENT", f"timeout must be in [0, {maximum}] seconds")
    return value


def scenario(world_session: str, run_id: str, request_id: str, steps: list[dict], *,
             actor_id="alice", actor_kind="server_actor", actors=None, limits=None, requires=None) -> dict:
    """Compile data, never Python source, to a standalone replayable protocol request."""
    data = {
        "protocol": PROTOCOL, "worldSession": world_session, "runId": run_id, "requestId": request_id,
        "actor": {"id": actor_id, "kind": actor_kind}, "steps": deepcopy(steps),
        "limits": {**DEFAULT_LIMITS, **({} if limits is None else limits)},
    }
    if actors is not None:
        data["actors"] = deepcopy(actors)
    if requires is not None:
        data["requires"] = deepcopy(requires)
    validate(data)
    return data


class Bridge:
    """One trusted test instance. No implicit default to the current working directory."""

    @_io
    def __init__(self, root: os.PathLike | str | None = None):
        root = root or os.environ.get("MTB_ROOT")
        if not root:
            raise BridgeError("NO_ROOT", "set MTB_ROOT or provide a private queue directory")
        self._store = Store(root)

    @_io
    def status(self) -> dict:
        info = self._store.status()
        if not isinstance(info, dict) or info.get("protocol") != PROTOCOL:
            raise BridgeError("PROTOCOL_MISMATCH", "expected protocol 1.0")
        if not valid_id(info.get("worldSession")) or type(info.get("heartbeatMs")) is not int:
            raise BridgeError("INVALID_STATUS", "invalid world session or heartbeat")
        age = int(time.time() * 1000) - info["heartbeatMs"]
        info["heartbeatAgeMs"] = age
        info["ready"] = info.get("state") in ("READY", "RUNNING") and -5000 <= age <= 30000
        return info

    def _active(self) -> dict:
        info = self.status()
        if not info["ready"]:
            raise BridgeError("OFFLINE", "no fresh READY or RUNNING game handshake",
                              state=info.get("state"), heartbeatAgeMs=info["heartbeatAgeMs"])
        return info

    @_io
    def run(self, scenario: dict, *, strict_capabilities=False) -> dict:
        """Submit once. Repeating identical input returns the task already queued or archived."""
        receipt = validate(scenario)
        task = receipt["taskId"]
        body = canonical(scenario)
        if digest(body) != receipt["sha256"]:
            raise BridgeError("INVALID_SCENARIO", "scenario changed during validation")
        existing = self._store.request(task)
        if existing is None and self._store.started(task):
            existing = self._store.recording(task)
            if existing is None:
                raise BridgeError("INDETERMINATE", "existing task has no request evidence", taskId=task)
        if existing is not None:
            if existing != body:
                raise BridgeError("REQUEST_CONFLICT", "task ID already has different data", taskId=task)
            if self._store.started(task):
                return {**receipt, "duplicate": True}
        info = self._active()
        receipt = validate(scenario, info, strict_capabilities=strict_capabilities)
        if digest(body) != receipt["sha256"]:
            raise BridgeError("INVALID_SCENARIO", "scenario changed during preflight")
        created = existing is None and self._store.publish(task, body)
        if not created and self._store.request(task) != body:
            raise BridgeError("REQUEST_CONFLICT", "task ID already has different data", taskId=task)
        # Re-publishing a missing marker closes the crash window between the two creations.
        # The server also checks its durable journal before claiming the request.
        if not self._store.started(task):
            self._store.marker(task)
        return {**receipt, "duplicate": not created}

    def _known(self, task_id: str) -> None:
        check_task_id(task_id)
        if not self._store.started(task_id) and self._store.request(task_id) is None:
            raise BridgeError("NOT_FOUND", "unknown task", taskId=task_id)

    def _summary(self, task_id: str, wait_seconds: float) -> dict | None:
        deadline = time.monotonic() + _seconds(wait_seconds)
        self._known(task_id)
        while True:
            result = self._store.report(task_id, "summary.json", optional=True)
            if result is not None:
                if (not isinstance(result.get("state"), str) or not isinstance(result.get("verdict"), str)
                        or result["state"] not in TERMINAL or result["verdict"] not in VERDICTS
                        or result.get("protocol") != PROTOCOL or result.get("taskId") != task_id):
                    raise BridgeError("INVALID_REPORT", "invalid terminal summary", taskId=task_id)
                if result["verdict"] == "PASS" and (
                        result["state"] != "FINISHED" or not integer(result.get("assertions"), 1)):
                    raise BridgeError("INVALID_REPORT", "PASS requires completed assertions", taskId=task_id)
                return result
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(POLL, remaining))

    @_io
    def result(self, task_id: str, cursor: int = 0, limit: int = 50, wait_seconds: float = 0) -> dict:
        """Wait up to 60 seconds for terminal status, then page events after the last seen seq."""
        if not integer(cursor, 0, 2**63 - 1) or not integer(limit, 1, 200):
            raise BridgeError("INVALID_ARGUMENT", "cursor must be nonnegative and limit in [1, 200]")
        summary = self._summary(task_id, _seconds(wait_seconds, 60))
        record = summary or self._store.report(task_id, "progress.json", optional=True) or {"state": "QUEUED"}
        # A recovered task can end in a torn, unconfirmed journal record.
        sealed = summary is not None and summary["state"] != "INDETERMINATE"
        events, cursor, more = self._store.events(task_id, cursor, limit, terminal=sealed)
        return {**record, "taskId": task_id, "done": summary is not None,
                "events": events, "nextCursor": cursor, "hasMore": more}

    @_io
    def wait(self, task_id: str, timeout: float = 60) -> dict:
        """Return the raw terminal summary. A client timeout never cancels or repeats a game action."""
        summary = self._summary(task_id, timeout)
        if summary is None:
            raise BridgeError("WAIT_TIMEOUT", "no terminal summary before transport deadline", taskId=task_id)
        return summary

    def events(self, task_id: str, cursor: int = 0, timeout: float = 60) -> Iterator[dict]:
        """Yield intact events, then stop after the final page or raise WAIT_TIMEOUT."""
        deadline = time.monotonic() + _seconds(timeout)
        while True:
            page = self.result(task_id, cursor=cursor, limit=200)
            yield from page["events"]
            cursor = page["nextCursor"]
            if page["done"] and not page["hasMore"]:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BridgeError("WAIT_TIMEOUT", "event subscription expired",
                                  taskId=task_id, nextCursor=cursor)
            if not page["hasMore"]:
                time.sleep(min(POLL, remaining))

    @_io
    def cancel(self, task_id: str) -> dict:
        summary = self._summary(task_id, 0)
        if summary:
            return {"taskId": task_id, "state": summary["state"], "requested": False, "duplicate": True}
        created = self._store.marker(task_id, cancel=True)
        return {"taskId": task_id, "state": "CANCEL_REQUESTED", "requested": True, "duplicate": not created}

    @_io
    def report(self, task_id: str, name: str = "summary.json"):
        if name not in REPORTS:
            raise BridgeError("INVALID_REPORT", "use a fixed report name", allowed=list(REPORTS))
        if name == "summary.json":
            return self.wait(task_id, timeout=0)
        if name == "repro.json":
            return self.reproduction(task_id).scenario
        return self._store.report(task_id, name)

    def _recording(self, task_id: str, summary: dict) -> dict:
        original = self._store.recording(task_id)
        if original is None or digest(original) != summary.get("sha256"):
            raise BridgeError("INVALID_REPORT", "recorded scene digest mismatch", taskId=task_id)
        scene = loads(original)
        identity = validate(scene)
        if identity["taskId"] != task_id or any(
                scene[k] != summary.get(k) for k in ("worldSession", "runId", "requestId")):
            raise BridgeError("INVALID_REPORT", "scenario belongs to another task or world session")
        return scene

    @_io
    def image(self, task_id: str, step_id: str) -> Capture:
        """Read the recorded PNG for a confirmed capture. No live screen or file path is accepted."""
        if not valid_id(step_id):
            raise BridgeError("INVALID_STEP_ID", "invalid capture step id")
        summary = self.report(task_id)
        return read_capture(self._store, summary, self._recording(task_id, summary), step_id)

    @_io
    def reproduction(self, task_id: str) -> Reproduction:
        """Return the verified repro.json prefix and its provenance, without executing anything."""
        summary = self.report(task_id)
        return verified(summary, self._recording(task_id, summary), self._store.reproduction(task_id))

    @_io
    def _export(self, task_id, summary, through_failure):
        scene = self._recording(task_id, summary)
        if through_failure:
            return verified(summary, scene, self._store.reproduction(task_id), allow_legacy=True).scenario
        return scene

    def export(self, task_id: str, *, through_failure=False) -> dict:
        """Export the recorded scenario or its verified failure prefix. Supports older recordings."""
        return self._export(task_id, self.report(task_id), through_failure)

    def replay(self, task_id: str, run_id: str, request_id: str, *, world_session: str,
               through_failure=False, source: Bridge | None = None) -> dict:
        """Explicit experiment on a restored/fresh world. Never a crash-recovery retry."""
        archive = self if source is None else source
        summary = archive.report(task_id)
        failure = summary.get("firstDifference")
        if (summary["state"] != "FINISHED" or (failure is not None
                and (not isinstance(failure, dict) or failure.get("pendingIntent")))):
            raise BridgeError("UNSAFE_REPLAY", "resolve interrupted actions before reproducing a run")
        scene = archive._export(task_id, summary, through_failure)
        if world_session == scene["worldSession"] or f"{run_id}.{request_id}".lower() == task_id.lower():
            raise BridgeError("UNSAFE_REPLAY", "use a new session and a new task ID")
        scene.update(runId=run_id, requestId=request_id, worldSession=world_session)
        return self.run(scene)

    def _observe(self, step: dict, timeout: float, *, blocks=1, chunks=1) -> dict:
        _seconds(timeout)
        info = self._active()
        limits = info.get("limits", {})
        query = scenario(info["worldSession"], "observe", uuid.uuid4().hex, [step], actor_id=read_actor(info),
                         limits={"ticks": min(400, limits.get("ticks", 400)),
                                 "seconds": min(45, limits.get("seconds", 45)),
                                 "maxBlocks": blocks, "maxChunks": chunks})
        task = self.run(query)["taskId"]
        return self.wait(task, timeout)

    def discover(self, kind: str, namespace: str | None = None, offset: int = 0,
                 limit: int = 20, timeout: float = 10) -> dict:
        if kind not in ("blocks", "items", "recipes", "mods", "fields"):
            raise BridgeError("INVALID_ARGUMENT", "unknown discovery kind")
        check_page(namespace, offset, limit)
        step = {"id": "read", "op": "discover", "kind": kind, "offset": offset, "limit": limit}
        if namespace is not None:
            step["namespace"] = namespace
        return self._observe(step, timeout)

    def snapshot(self, at: list[int], size: list[int], timeout: float = 10) -> dict:
        """Read a bounded region without implicitly loading missing chunks."""
        if not position(at) or not position(size) or min(size) < 1:
            raise BridgeError("INVALID_ARGUMENT", "expected XYZ origin and positive XYZ size")
        if math.prod(size) > 32768:
            raise BridgeError("BUDGET_EXCEEDED", "split snapshots into at most 32768 cells each")
        chunks = math.prod(((at[d] + size[d] - 1) // 16 - at[d] // 16 + 1) for d in (0, 2))
        return self._observe({"id": "read", "op": "world.scan", "at": at, "size": size},
                             timeout, blocks=math.prod(size), chunks=chunks)

    @_io
    def plan_observation(self, namespace: str | None = None, at: list[int] | None = None, *,
                         offset: int = 0, limit: int = 20, source_task: str | None = None,
                         follow: list[str] | None = None, expectations: dict | None = None,
                         archived: bool = False) -> dict:
        """Plan initial reads or a bounded follow-up. Never submit or infer expected values."""
        if type(archived) is not bool:
            raise BridgeError("INVALID_ARGUMENT", "archived must be a boolean")
        if source_task is not None:
            if namespace is not None:
                raise BridgeError("INVALID_ARGUMENT", "source tasks retain their own registry filters")
            summary = self.report(source_task)
            scene = self._recording(source_task, summary)
            env = verify_observation(self._store, summary, scene)
            return followup(env if archived else self._active(), summary, scene, archived=archived,
                            at=at, offset=offset, limit=limit, follow=follow, expectations=expectations)
        if follow is not None or expectations is not None or archived:
            raise BridgeError("INVALID_ARGUMENT", "follow, expectations and archived require source_task")
        info = self._active()
        steps, plan = candidates(info, namespace, at, offset, limit)
        if not steps:
            return {**plan, "scenario": None}
        try:
            reader = read_actor(info)
        except BridgeError as exc:
            if exc.code != "UNSUPPORTED":
                raise
            plan["unavailable"].append({"kind": "server_actor", "code": "UNSUPPORTED"})
            return {**plan, "scenario": None}
        limits = info.get("limits", {})
        request = scenario(info["worldSession"], "explore", uuid.uuid4().hex, steps, actor_id=reader,
                           requires=sorted({step["op"] for step in steps}),
                           limits={"ticks": min(1200, limits.get("ticks", 1200)),
                                   "seconds": min(90, limits.get("seconds", 90)),
                                   "maxBlocks": 1, "maxChunks": 1})
        validate(request, info, strict_capabilities=True)
        return {**plan, "scenario": request}
