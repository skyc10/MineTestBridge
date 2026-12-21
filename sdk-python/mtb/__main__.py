"""Command line client. All successful machine responses use UTF-8 stdout."""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

from . import __version__
from .bridge import Bridge
from .discovery_plan import discovery_plan
from .protocol import MAX_BYTES, BridgeError, canonical, loads, validate
from .store import REPORTS


def _parser():
    parser = argparse.ArgumentParser(prog="mtb", description="MineTestBridge local test client")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--root", help="private instance mtb/ directory, defaults to MTB_ROOT")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="read the current handshake")
    for cmd in ("validate", "run"):
        sub = commands.add_parser(cmd)
        sub.add_argument("scene", help="UTF-8 JSON file, or - for stdin")
        if cmd == "run":
            sub.add_argument("--fresh", action="store_true",
                             help="explicit new experiment: bind live session and generate a new runId")
            sub.add_argument("--strict-capabilities", action="store_true")
            sub.add_argument("--wait", nargs="?", const=60.0, type=float, metavar="SECONDS")
    for cmd in ("result", "events", "wait", "cancel", "report", "export", "replay"):
        sub = commands.add_parser(cmd)
        sub.add_argument("task", help="runId.requestId")
        if cmd in ("events", "result"):
            sub.add_argument("--cursor", type=int, default=0, help="last event seq consumed")
        if cmd in ("events", "wait", "replay"):
            sub.add_argument("--timeout", type=float, default=60.0)
        if cmd == "result":
            sub.add_argument("--limit", type=int, default=50)
            sub.add_argument("--wait", type=float, default=0.0)
        if cmd == "report":
            sub.add_argument("--name", choices=REPORTS, default="summary.json")
            sub.add_argument("--explain", action="store_true", help="show repro.json provenance only")
        if cmd in ("export", "replay"):
            sub.add_argument("--through-failure", action="store_true")
        if cmd == "replay":
            sub.add_argument("--from-root", help="previous instance's queue for a cold-restore replay")
    sub = commands.add_parser("discover")
    sub.add_argument("kind", choices=("blocks", "items", "recipes", "mods", "fields"))
    sub.add_argument("--namespace")
    sub.add_argument("--offset", default=0, type=int)
    sub.add_argument("--limit", default=20, type=int)
    sub.add_argument("--timeout", default=10.0, type=float)
    sub = commands.add_parser("image", help="export a confirmed capture to a new PNG")
    sub.add_argument("task", help="runId.requestId")
    sub.add_argument("step", help="completed client.capture step id")
    sub.add_argument("--out", required=True, type=Path, help="new .png file, never overwritten")
    sub = commands.add_parser("explore", help="plan bounded reads without submitting a scenario")
    sub.add_argument("--at", type=int, nargs=3, metavar=("X", "Y", "Z"))
    sub.add_argument("--namespace")
    sub.add_argument("--offset", default=0, type=int)
    sub.add_argument("--limit", default=20, type=int)
    sub.add_argument("--source-task", help="derive from a completed read-only OBSERVED task")
    sub.add_argument("--archived", action="store_true", help="target the recorded environment without a heartbeat")
    sub.add_argument("--follow", action="append", metavar="CHOICE", help="select a choice key, repeat as needed")
    sub.add_argument("--expectations", metavar="JSON", help="external source and checks file, or - for stdin")
    sub.add_argument("--scene-only", action="store_true", help="emit only the executable scene")
    sub = commands.add_parser("discovery-plan", help="group verified registry reads without submission")
    sub.add_argument("task", help="completed OBSERVED task containing registry pages")
    sub.add_argument("--archived", action="store_true", help="target the recorded environment")
    sub.add_argument("--namespace", action="append", help="observed namespace, repeat to select several")
    sub.add_argument("--map", action="append", help="exact observed GT map name for an explicit recipe read")
    sub.add_argument("--limit", type=int, default=8, help="rows per registry query, 1..8")
    sub.add_argument("--scene", type=int, help="emit only the chosen scenario, numbered from 1")
    sub = commands.add_parser("snapshot")
    sub.add_argument("--at", type=int, nargs=3, required=True, metavar=("X", "Y", "Z"))
    sub.add_argument("--size", type=int, nargs=3, required=True, metavar=("WIDTH", "HEIGHT", "DEPTH"))
    sub.add_argument("--timeout", default=10.0, type=float)
    return parser


def _load(name):
    if name == "-":
        body = sys.stdin.buffer.read(MAX_BYTES + 1)
    else:
        with Path(name).open("rb") as stream:
            body = stream.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise BridgeError("TOO_LARGE", "input exceeds 8 MiB")
    obj = loads(body)
    if not isinstance(obj, dict):
        raise BridgeError("INVALID_SCENARIO", "expected a JSON object")
    return obj


def _emit(value):
    raw = value.encode("utf-8") if isinstance(value, str) else canonical(value)
    sys.stdout.buffer.write(raw + (b"" if raw.endswith(b"\n") else b"\n"))
    sys.stdout.buffer.flush()


def _execute(args):
    cmd = args.command
    if cmd == "validate":
        return validate(_load(args.scene))
    bridge = Bridge(args.root)
    if cmd == "status":
        return bridge.status()
    if cmd == "run":
        scene = _load(args.scene)
        if args.fresh:
            scene.update(worldSession=bridge.status()["worldSession"], runId="run-" + uuid.uuid4().hex)
        if args.wait is not None and not 0 <= args.wait <= 86400:
            raise BridgeError("INVALID_ARGUMENT", "--wait must be in [0,86400] seconds")
        submitted = bridge.run(scene, strict_capabilities=args.strict_capabilities)
        if args.wait is None:
            return submitted
        return bridge.wait(submitted["taskId"], timeout=args.wait)
    if cmd == "result":
        return bridge.result(args.task, args.cursor, args.limit, args.wait)
    if cmd == "wait":
        return bridge.wait(args.task, args.timeout)
    if cmd == "events":
        for event in bridge.events(args.task, args.cursor, args.timeout):
            _emit(event)
        return None
    if cmd == "cancel":
        return bridge.cancel(args.task)
    if cmd == "report":
        if args.explain:
            if args.name != "repro.json":
                raise BridgeError("INVALID_ARGUMENT", "--explain requires --name repro.json")
            return bridge.reproduction(args.task).metadata
        return bridge.report(args.task, args.name)
    if cmd == "image":
        image = bridge.image(args.task, args.step)
        image.save(args.out)
        return image.metadata
    if cmd == "export":
        return bridge.export(args.task, through_failure=args.through_failure)
    if cmd == "replay":
        if not 0 <= args.timeout <= 86400:
            raise BridgeError("INVALID_ARGUMENT", "--timeout must be in [0,86400] seconds")
        submitted = bridge.replay(args.task, "run-" + uuid.uuid4().hex, "replay",
                                  world_session=bridge.status()["worldSession"],
                                  source=Bridge(args.from_root) if args.from_root else None,
                                  through_failure=args.through_failure)
        return bridge.wait(submitted["taskId"], args.timeout)
    if cmd == "discover":
        return bridge.discover(args.kind, args.namespace, args.offset, args.limit, args.timeout)
    if cmd == "discovery-plan":
        plan = discovery_plan(bridge, args.task, namespaces=args.namespace, maps=args.map,
                              limit=args.limit, archived=args.archived)
        if args.scene is None:
            return plan
        if not 1 <= args.scene <= len(plan["scenarios"]):
            raise BridgeError("INVALID_REFERENCE", "select an available scenario numbered from 1",
                              unavailable=plan["unavailable"])
        return plan["scenarios"][args.scene - 1]["scenario"]
    if cmd == "explore":
        plan = bridge.plan_observation(args.namespace, args.at, offset=args.offset, limit=args.limit,
                                       source_task=args.source_task, follow=args.follow, archived=args.archived,
                                       expectations=_load(args.expectations) if args.expectations is not None else None)
        if args.scene_only and not plan["scenario"]:
            raise BridgeError("UNSUPPORTED", "no eligible observations", unavailable=plan["unavailable"])
        return plan["scenario"] if args.scene_only else plan
    if cmd == "snapshot":
        return bridge.snapshot(args.at, args.size, args.timeout)
    raise AssertionError(cmd)


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        result = _execute(args)
        if result is not None:
            _emit(result)
        if args.command in ("run", "wait", "replay", "discover", "snapshot"):
            if result.get("verdict") not in (None, "PASS", "OBSERVED"):
                return 3
        return 0
    except (BridgeError, OSError) as exc:
        error = exc if isinstance(exc, BridgeError) else BridgeError("IO_ERROR", "cannot access local file")
        sys.stderr.buffer.write(canonical({"error": error.as_dict()}) + b"\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
