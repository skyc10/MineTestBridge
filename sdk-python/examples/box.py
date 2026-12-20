"""One live scenario. Run in an isolated blank test world with MTB_ROOT explicitly configured."""

import json
import sys

from mtb import Bridge, BridgeError, scenario


def main():
    bridge = Bridge()
    session = bridge.status()["worldSession"]
    at = [680, 80, 520]
    stone = "minecraft:stone"
    request = scenario(session, "box-" + session[:60], "python", [
        {"id": "p", "op": "fixture.box", "at": at, "byPlayer": True, "item": stone, "count": 1},
        {"id": "placed", "op": "assert.equal", "field": "p.placedBy", "expected": "player"},
        {"id": "transfer", "op": "player.transfer", "from": "alice", "to": "p.box", "item": stone, "count": 1},
        {"id": "ack", "op": "assert.equal", "field": "transfer.accepted", "expected": True},
        {"id": "unload", "op": "world.unload", "at": at},
        {"id": "chunk", "op": "world.chunk", "at": at},
        {"id": "released", "op": "assert.equal", "field": "chunk.loaded", "expected": False},
        {"id": "reload", "op": "world.load", "at": at},
        {"id": "read", "op": "inventory.read", "targets": ["alice", "p.box"], "item": stone},
        {"id": "check", "op": "assert.equal", "field": "read.counts", "expected": [0, 1]},
    ], limits={"maxBlocks": 64, "maxChunks": 1, "seconds": 60, "ticks": 800})
    receipt = bridge.run(request, strict_capabilities=True)
    print(json.dumps(receipt), file=sys.stderr, flush=True)
    summary = bridge.wait(receipt["taskId"], timeout=90)
    print(json.dumps(summary, indent=2))
    return 0 if summary["verdict"] == "PASS" else 3


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BridgeError as exc:
        print(json.dumps(exc.as_dict()), file=sys.stderr)
        raise SystemExit(2)
