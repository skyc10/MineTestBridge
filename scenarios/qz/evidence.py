"""Read bounded snapshots of immutable MTB receipts, including live or interrupted tails."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk-python"))
from mtb.protocol import BridgeError, MAX_BYTES, canonical, check_task_id, digest, loads, validate
from mtb.bridge import VERDICTS

END = {"FINISHED", "TIMED_OUT", "CANCELLED", "INDETERMINATE", "REJECTED"}
ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, ArithmeticError, BridgeError)


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(path, *, directory=False):
    """No redirected task roots, files, junctions, devices or pipes in a private evidence bundle."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    check(kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
          "UNSAFE_EVIDENCE_PATH")
    return True


def raw(path, limit=MAX_BYTES):
    if not regular(path):
        return None
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    check(len(data) <= limit, "EVIDENCE_SIZE_LIMIT")
    return data


def parsed(path, limit=MAX_BYTES):
    data = raw(path, limit)
    if data is None:
        return None
    value = loads(data)
    check(isinstance(value, dict), "INVALID_EVIDENCE_OBJECT")
    return value


def check_hash(key, value):
    check(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}" if key == "sourceCommit" else r"[a-f0-9]{64}", value)
          and value.strip("0"), "MISSING_BUILD_IDENTITY")


def fingerprint(env):
    build = env["build"]
    check(env["mods"].get("qz_architect") == "0.1.0-beta3"
          and all(key in env["adapters"] for key in ("qz", "client")), "UNSUPPORTED_HOST")
    result = {"sourceCommit": build.get("sourceCommit"), "sourceSha256": build.get("sourceSha256"),
              "jarSha256": env.get("jarSha256"), "minecraft": env["minecraft"], "forge": env["forge"],
              "qz": env["mods"]["qz_architect"], "adapter": env["adapters"]["qz"],
              "client": env["adapters"]["client"]}
    for key in ("sourceCommit", "sourceSha256", "jarSha256"):
        check_hash(key, result[key])
    check(all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_.+-]{1,80}", v) for v in result.values()),
          "UNSUPPORTED_HOST")
    check("sourceDirty" not in build or type(build["sourceDirty"]) is bool, "MISSING_BUILD_IDENTITY")
    if env.get("packSha256") is not None:
        check_hash("packSha256", env["packSha256"])
    result.update(sourceDirty=build.get("sourceDirty"), packSha256=env.get("packSha256"),
                  modVersionsSha256=digest(canonical([env.get("profile"), env["mods"], env["adapters"]])))
    return result


@dataclass
class Phase:
    task: str
    scenario: dict
    env: dict
    summary: dict | None
    digest: str
    results: dict = field(default_factory=dict)
    pending: dict | None = None
    progress: dict | None = None
    problem: dict | None = None
    terminal: dict | None = None
    tail: bool = False
    seq: int = 0
    start: int | None = None
    tick: int | None = None

    def append(self, row):
        scene = self.scenario
        kind, data = row["type"], row["data"]
        check(not self.terminal and type(row["seq"]) is int and row["seq"] == self.seq + 1
              and isinstance(data, dict) and type(row["tick"]) is int and row["tick"] >= 0
              and all(row[k] == scene[k] for k in ("requestId", "runId")), "EVENT_SEQUENCE_MISMATCH")
        self.seq += 1
        self.tick = row["tick"]
        if self.seq == 1:
            check(kind == "RECEIVED" and data["sha256"] == self.digest, "REQUEST_DIGEST_MISMATCH")
            self.start = self.tick
            return
        # Contract rejection happens before RunLog.bind. It carries no actor and authorizes no action.
        unbound = kind == "REJECTED" and self.seq == 2 and row["actor"] == row["actorKind"] == ""
        check(unbound or (row["actor"] == scene["actor"]["id"] and row["actorKind"] == scene["actor"]["kind"]),
              "ACTOR_MISMATCH")
        if kind in END:
            self.terminal = row
            self.problem = data.get("firstDifference")
            return
        index = len(self.results)
        check(index < len(scene["steps"]), "UNEXPECTED_EVENT")
        step = scene["steps"][index]
        check(row["step"] == step["id"] and row["op"] == step["op"], "STEP_MISMATCH")
        if kind == "INTENT":
            check(self.pending is None and step.get("at") == data.get("at"), "INTENT_MISMATCH")
            self.pending = step
            self.progress = None
            return
        check(self.pending == step, "MISSING_INTENT")
        if kind == "PROGRESS":
            self.progress = data
        elif kind == "ERROR":
            self.problem = data
        else:
            check(kind == "CONFIRMED" and not self.problem, "UNEXPECTED_RECEIPT")
            if step["op"] == "assert.equal":
                parts = step["field"].split(".")
                actual = self.results
                for part in parts:
                    actual = actual[part]
                check(data["field"] == step["field"] and data["passed"] is True
                      and canonical(data["actual"]) == canonical(actual)
                      == canonical(step["expected"]) == canonical(data["expected"]), "ASSERTION_MISMATCH")
            self.results[step["id"]] = data
            self.pending = self.progress = None

    def reconcile(self):
        result = self.summary
        if result is None:
            return
        scene = self.scenario
        check(result["state"] in END and result["verdict"] in VERDICTS
              and type(result["elapsedMs"]) is int and result["elapsedMs"] >= 0
              and type(result["assertions"]) is int and result["assertions"] >= 0
              and isinstance(result["usage"], dict), "INVALID_SUMMARY")
        unbound = (result["state"] == "REJECTED" and result["verdict"] in ("BLOCKED", "UNSUPPORTED")
                   and self.seq == 2 and result["actorKind"] == result["actor"] == "")
        check(result["taskId"] == self.task and result["sha256"] == self.digest
              and result["worldSession"] == scene["worldSession"]
              and (unbound or (result["actorKind"] == scene["actor"]["kind"] and result["actor"] == scene["actor"]["id"]))
              and all(result[k] == scene[k] for k in ("runId", "requestId", "protocol"))
              and result["mode"] == self.env["mode"], "SUMMARY_IDENTITY_MISMATCH")
        if result["state"] == "INDETERMINATE" and (result.get("firstDifference") or {}).get("code") == "RECOVERY_REQUIRED":
            # Recovery archives an intentionally empty result without modifying a possibly torn journal.
            check(result["verdict"] == "BLOCKED", "INVALID_RECOVERY")
            self.problem = result["firstDifference"]
            return
        check(self.terminal and result["state"] == self.terminal["type"]
              and result["verdict"] == self.terminal["data"]["verdict"]
              and result.get("firstDifference") == self.terminal["data"].get("firstDifference")
              and self.start == result["startedTick"] and self.tick == result["endedTick"]
              and self.start <= self.tick, "INCOMPLETE_TIMELINE")
        check(result["results"] == self.results and result["completed"] == len(self.results),
              "RECEIPT_MISMATCH")
        if result["verdict"] == "PASS":
            check(result["state"] == "FINISHED" and not self.pending and not self.problem
                  and len(self.results) == len(scene["steps"])
                  and result["assertions"] == sum(s["op"] == "assert.equal" for s in scene["steps"]) > 0,
                  "UNSUPPORTED_PASS")
            for key, limit in (("blocks", "maxBlocks"), ("chunks", "maxChunks")):
                used = result["usage"][key]
                check(type(used) is int and 0 <= used <= scene["limits"][limit], "BUDGET_USAGE_MISMATCH")


def read_phase(folder, actor_kind="real_client"):
    """Read the commit marker first. If it appears later this snapshot is conservatively incomplete."""
    check_task_id(folder.name)
    if folder.parent.name == "runs" and not regular(folder.parent.parent, directory=True):
        return None
    if not regular(folder.parent, directory=True) or not regular(folder, directory=True):
        return None
    summary = parsed(folder / "summary.json", 64 * 1024**2)
    scenario_bytes = raw(folder / "scenario.json")
    env = parsed(folder / "environment.json")
    check(scenario_bytes is not None and env is not None, "INITIALIZING_OR_MISSING_INPUTS")
    scene = loads(scenario_bytes)
    check(validate(scene)["taskId"] == folder.name and env["protocol"] == scene["protocol"]
          and env["worldSession"] == scene["worldSession"] and env["mode"] == "real_ticks"
          and scene["actor"]["kind"] == actor_kind, "ENVIRONMENT_MISMATCH")
    fingerprint(env)
    phase = Phase(folder.name, scene, env, summary, hashlib.sha256(scenario_bytes).hexdigest())
    path = folder / "events.jsonl"
    if regular(path):
        with path.open("rb") as stream:
            # Snapshot only the prefix present when opened. Do not follow a live writer.
            left = os.fstat(stream.fileno()).st_size
            check(left <= 128 * 1024**2, "TIMELINE_SIZE_LIMIT")
            while left:
                line = stream.readline(min(MAX_BYTES + 1, left))
                check(line and len(line) <= MAX_BYTES, "INVALID_EVENT_LENGTH")
                left -= len(line)
                if not line.endswith(b"\n"):
                    check(not summary or summary["state"] == "INDETERMINATE", "TORN_TERMINAL_RECORD")
                    phase.tail = True
                    break
                phase.append(loads(line))
    phase.reconcile()
    return phase
