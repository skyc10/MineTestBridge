"""MCP tool declarations and adapters. All game validation remains in the SDK."""

from __future__ import annotations

import hashlib
import re

from mtb import Bridge, BridgeError, Capture, canonical, run_batch
from mtb.batch import MAX_CASES, MAX_TIMEOUT
from mtb.protocol import integer
from mtb.store import REPORTS

TASK = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"}
POS = {"type": "array", "items": {"type": "integer"}, "minItems": 3, "maxItems": 3}
WAIT = {"type": "number", "minimum": 0, "maximum": 60}
OFFSET = {"type": "integer", "minimum": 0, "maximum": 2147483647}
RESPONSE_BYTES = 192 * 1024


def _tool(name, description, properties, required=(), *, mutates=False):
    return {
        "name": name, "description": description,
        "inputSchema": {"type": "object", "properties": properties, "required": list(required),
                        "additionalProperties": False},
        "annotations": {"readOnlyHint": not mutates, "destructiveHint": mutates,
                        "idempotentHint": True, "openWorldHint": False},
    }


TOOLS = [
    _tool("mtb_status", "Read the current instance, capabilities, actor policy, budgets and worldSession. "
          "Check ready before submitting a scenario.", {}),
    _tool("mtb_explore", "Plan reads without submission. Optionally inspect a verified, read-only OBSERVED "
          "sourceTask and select follow-up choices. Only independent external expectations add assertions. "
          "Review scenario before mtb_run. Never use observation values as the test oracle.", {
              "namespace": {"type": "string", "pattern": r"^[A-Za-z0-9_.-]{1,128}$"},
              "offset": OFFSET, "limit": {"type": "integer", "minimum": 1, "maximum": 100}, "at": POS,
              "sourceTask": {**TASK, "description": "Completed observation task. Do not combine with namespace."},
              "archived": {"type": "boolean", "description": "Plan for the recorded environment, even offline."},
              "follow": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 32,
                         "uniqueItems": True, "description": "Keys from choices for the same source, at and page."},
              "expectations": {"type": "object", "required": ["source", "checks"], "additionalProperties": False,
                               "properties": {
                                   "source": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$",
                                              "description": "Independent specification or fixture identifier."},
                                   "checks": {"type": "object", "minProperties": 1, "maxProperties": 16,
                                              "description": "Observed step.field paths mapped to externally "
                                                             "specified JSON values. Never infer these."}}},
          }),
    _tool("mtb_discover", "Page live registry or machine metadata. A successful read is OBSERVED. "
          "The page is in results.read.", {
              "kind": {"type": "string", "enum": ["blocks", "items", "recipes", "mods", "fields"]},
              "namespace": {"type": "string", "pattern": r"^[A-Za-z0-9_.-]{1,128}$"},
              "offset": OFFSET, "limit": {"type": "integer", "minimum": 1, "maximum": 100},
              "timeoutSeconds": WAIT,
          }, ["kind"]),
    _tool("mtb_snapshot", "Read an XYZ region without loading missing chunks. Use small positive dimensions. "
          "The observation is in results.read.", {"at": POS, "size": POS, "timeoutSeconds": WAIT},
          ["at", "size"]),
    _tool("mtb_run", "Submit either one protocol 1.0 scenario (optional waitSeconds 0..60) or a one-shot "
          "ordered batch on an exclusive server (default 300s, max 7200s). Batch uses strict preflight, "
          "one fresh runId and one worldSession. Stop at first mismatch. Never resubmit a batch on timeout. "
          "Use mtb_result for each task. MATCHED does not promote observations to PASS.", {
              "scenario": {"type": "object", "description": "Protocol 1.0 JSON scenario with actor, "
                           "runId, requestId, worldSession, limits and ordered steps."},
              "batch": {"type": "array", "minItems": 1, "maxItems": MAX_CASES, "items": {
                  "type": "object", "additionalProperties": False, "required": ["scenario", "expected"],
                  "properties": {
                      "scenario": {"type": "object", "description": "Complete protocol 1.0 scenario."},
                      "expected": {"type": "string", "enum": ["PASS", "OBSERVED", "BLOCKED"]},
                      "code": {"type": "string", "description": "Required only for expected BLOCKED."},
                      "after": {"type": "array", "items": {"type": "string"}, "uniqueItems": True,
                                "description": "Prerequisite request IDs earlier in this batch."},
                  }}},
              "strictCapabilities": {"type": "boolean"},
              "waitSeconds": {"type": "number", "minimum": 0, "maximum": MAX_TIMEOUT},
          }, mutates=True),
    _tool("mtb_result", "Read task state, verdict, first difference and events after cursor. "
          "Pass nextCursor to continue. done indicates a terminal summary.", {
              "taskId": TASK, "cursor": OFFSET, "limit": {"type": "integer", "minimum": 1, "maximum": 200},
              "waitSeconds": WAIT,
          }, ["taskId"]),
    _tool("mtb_cancel", "Request a stop at the next safe checkpoint. Changes already made remain in the world. "
          "Follow with mtb_result.", {"taskId": TASK}, ["taskId"], mutates=True),
    _tool("mtb_image", "Read a verified PNG from a completed client.capture step. "
          "Only accepts task and step IDs. Returns a native image and safe metadata.", {
              "taskId": TASK, "stepId": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"},
          }, ["taskId", "stepId"]),
    _tool("mtb_report", "Read a fixed evidence file. Large evidence returns text pages with nextOffset "
          "measured in Unicode characters. repro.json preserves the verified failure prefix. "
          "No execution or minimization.", {
              "taskId": TASK, "name": {"type": "string", "enum": list(REPORTS)}, "offset": OFFSET,
              "limit": {"type": "integer", "minimum": 1, "maximum": 65536},
          }, ["taskId"]),
]
_INDEX = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
_INDEX["mtb_run"]["oneOf"] = [
    {"required": ["scenario"], "not": {"required": ["batch"]}, "properties": {"waitSeconds": WAIT}},
    {"required": ["batch"], "properties": {"strictCapabilities": False, "scenario": False,
                                           "waitSeconds": {"exclusiveMinimum": 0}}},
]



def _valid(value, spec):
    kind = spec["type"]
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return (isinstance(value, list) and spec["minItems"] <= len(value) <= spec["maxItems"]
                and all(_valid(v, spec["items"]) for v in value))
    if kind == "string":
        return (isinstance(value, str) and ("enum" not in spec or value in spec["enum"])
                and ("pattern" not in spec or re.fullmatch(spec["pattern"], value)))
    if kind == "boolean":
        return type(value) is bool
    if kind == "number":
        return type(value) in (float, int) and spec["minimum"] <= value <= spec["maximum"]
    if kind == "integer":
        return integer(value, spec.get("minimum", -2**31), spec.get("maximum", 2**31 - 1))
    return False


def check_arguments(name, args):
    if not isinstance(name, str) or name not in _INDEX:
        raise ValueError("unknown tool")
    schema = _INDEX[name]
    fields = schema["properties"]
    if (not isinstance(args, dict) or set(schema["required"]) - args.keys()
            or args.keys() - fields.keys()):
        raise ValueError("arguments do not match tool schema")
    if name == "mtb_run" and (("scenario" in args) == ("batch" in args)
                              or ("batch" in args and "strictCapabilities" in args)
                              or ("scenario" in args and not _valid(args.get("waitSeconds", 0), WAIT))):
        raise ValueError("use one scenario or one strictly validated batch")
    for key, value in args.items():
        if not _valid(value, fields[key]):
            raise ValueError(f"invalid argument {key}")


def _report(bridge, args):
    name = args.get("name", "summary.json")
    reproduction = bridge.reproduction(args["taskId"]) if name == "repro.json" else None
    data = reproduction.scenario if reproduction else bridge.report(args["taskId"], name)
    text = data if isinstance(data, str) else canonical(data).decode("utf-8")
    start = args.get("offset", 0)
    limit = args.get("limit", 65536)
    info = {"taskId": args["taskId"], "name": name, "characters": len(text)}
    if reproduction:
        info["reproduction"] = reproduction.metadata
    if start > len(text):
        raise BridgeError("INVALID_ARGUMENT", "offset exceeds report length", **info)
    if not start and len(text) <= limit:
        return {**info, "data": data, "complete": True}
    end = min(start + limit, len(text))
    return {**info, "offset": start, "nextOffset": end, "complete": end == len(text),
            "text": text[start:end], "textSha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def _compact(info):
    """Keep the first difference visible even when the scene contains very large snapshots."""
    if len(canonical(info)) <= RESPONSE_BYTES:
        return info
    slim = {k: info[k] for k in ("taskId", "worldSession", "state", "verdict", "done", "step",
                                  "tick", "assertions", "firstDifference", "nextCursor", "hasMore",
                                  "sha256", "duplicate", "missingCapabilities") if k in info}
    if "events" in info:
        slim["events"] = [{k: e[k] for k in ("seq", "tick", "type", "actor", "op", "step") if k in e}
                          for e in info["events"]]
    if len(canonical(slim)) > RESPONSE_BYTES and isinstance(slim.get("firstDifference"), dict):
        slim["firstDifference"] = {k: v for k, v in slim["firstDifference"].items()
                                   if k in ("step", "field", "xyz", "code", "message")}
    slim["compact"] = True
    slim["details"] = "Read summary.json with mtb_report. For event detail reduce mtb_result limit."
    return slim


def call(bridge: Bridge, name: str, args: dict, *, cancelled=None) -> dict | Capture:
    check_arguments(name, args)
    if name == "mtb_status":
        return bridge.status()
    if name == "mtb_explore":
        return bridge.plan_observation(args.get("namespace"), args.get("at"),
                                       offset=args.get("offset", 0), limit=args.get("limit", 20),
                                       source_task=args.get("sourceTask"), follow=args.get("follow"),
                                       expectations=args.get("expectations"), archived=args.get("archived", False))
    if name == "mtb_discover":
        return _compact(bridge.discover(args["kind"], args.get("namespace"), args.get("offset", 0),
                                        args.get("limit", 20), args.get("timeoutSeconds", 10)))
    if name == "mtb_snapshot":
        return _compact(bridge.snapshot(args["at"], args["size"], args.get("timeoutSeconds", 10)))
    if name == "mtb_run":
        if "batch" in args:
            return run_batch(bridge, args["batch"], timeout=args.get("waitSeconds", 300), cancelled=cancelled)
        receipt = bridge.run(args["scenario"], strict_capabilities=args.get("strictCapabilities", False))
        if not args.get("waitSeconds"):
            return receipt
        return _compact({**receipt, **bridge.result(receipt["taskId"], wait_seconds=args["waitSeconds"])})
    if name == "mtb_result":
        return _compact(bridge.result(args["taskId"], args.get("cursor", 0), args.get("limit", 50),
                                      args.get("waitSeconds", 0)))
    if name == "mtb_cancel":
        return bridge.cancel(args["taskId"])
    if name == "mtb_image":
        return bridge.image(args["taskId"], args["stepId"])
    if name == "mtb_report":
        return _report(bridge, args)
    raise ValueError("unknown tool")
