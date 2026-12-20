"""Pure verification for a failure prefix. Never execute, mutate or simplify a stored scene."""

from __future__ import annotations

from dataclasses import dataclass

from .protocol import BridgeError, canonical, digest, integer, loads, validate


@dataclass(frozen=True)
class Reproduction:
    scenario: dict
    metadata: dict


def _check(condition: bool, message: str):
    if not condition:
        raise BridgeError("INVALID_REPRO", message)


def verified(summary: dict, original: dict, raw: bytes | None, *, allow_legacy=False) -> Reproduction:
    """The input scenario has already been checked against the summary's original SHA-256."""
    evidence = summary.get("evidence", [])
    _check(isinstance(evidence, list), "invalid evidence inventory")
    declared = "repro.json" in evidence
    if declared and raw is None:
        raise BridgeError("INVALID_REPRO", "recorded reproduction is missing", taskId=summary["taskId"])
    if not declared:
        _check(raw is None and "reproSha256" not in summary, "unlisted reproduction evidence")
        if not allow_legacy:
            raise BridgeError("NOT_FOUND", "no archived reproduction", taskId=summary["taskId"])
    failure = summary.get("firstDifference")
    if (summary["state"] != "FINISHED" or summary["verdict"] not in ("FAIL", "BLOCKED", "UNSUPPORTED")
            or not isinstance(failure, dict) or failure.get("pendingIntent")):
        raise BridgeError("NO_FAILURE_STEP", "expected a settled failure with a recorded step")
    step_id = failure.get("step")
    steps = original["steps"]
    index = next((i for i, step in enumerate(steps) if step["id"] == step_id), None)
    if index is None:
        raise BridgeError("NO_FAILURE_STEP", "first difference does not identify a recorded step")
    if "completed" in summary:
        _check(integer(summary["completed"], index, index), "failure step disagrees with confirmed step count")
    prefix = {**original, "steps": steps[:index + 1]}
    if raw is not None:
        if "reproSha256" in summary:
            _check(digest(raw) == summary["reproSha256"], "reproduction file digest mismatch")
        try:
            candidate = loads(raw)
            validate(candidate)
        except BridgeError as exc:
            raise BridgeError("INVALID_REPRO", "malformed reproduction scene", reason=exc.code) from exc
        # Compare JSON types as well as values. For example, True == 1 in Python.
        _check(canonical(candidate) == canonical(prefix), "reproduction differs from the original failure prefix")
    metadata = {
        "source": "repro.json" if raw is not None else "derived-prefix",
        "originalSha256": summary["sha256"],
        "reproSha256": digest(raw) if raw is not None else None,
        "failureStep": step_id, "operation": steps[index]["op"], "verdict": summary["verdict"],
        "originalSteps": len(steps), "includedSteps": index + 1, "omittedSteps": len(steps) - index - 1,
        "minimality": "NOT_VERIFIED", "automaticReplay": False,
    }
    return Reproduction(prefix, metadata)
