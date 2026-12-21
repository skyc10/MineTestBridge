"""Generate a private T00 entrance-to-bridge scene from the verified v1 model. No server access."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "adapters/blueprint"))
import mtb_blueprint as bp
from mtb import canonical, validate


def scene(fixtures: Path, origin, verify_only=False):
    plan = bp.fixture(fixtures, "T00")
    p = bp.Placement(plan["size"], origin)
    # Endpoints are standing cells, one above the support blocks in the original layout.
    start, landing = p.world([37, 1, 36]), p.world([32, 4, 27])
    mode = "verify" if verify_only else "native"
    request = bp.scene(plan, origin, "qa-session-01", run_id="terrain", request_id="T00-" + mode, mode=mode)
    for name, at, end, ascent, descent in [
            ("outbound", start, landing, 3, 0), ("return", landing, start, 0, 3)]:
        request["steps"].append({"op": "world.reachable", "id": name, "at": at, "end": end,
                                 "maxNodes": 4096, "maxStep": 1, "maxDrop": 1})
        expected = {"reachable": True, "length": 14, "ascent": ascent, "descent": descent,
                    "path.0": at, "path.14": end}
        for index, (field, value) in enumerate(expected.items()):
            request["steps"].append({"op": "assert.equal", "id": f"{name}{index}",
                                     "field": f"{name}.{field}", "expected": value})
    request["requires"].append("world.reachable")
    request["limits"]["maxBlocks"] += 2 * 4096 * 32
    # Search can inspect the next column outside a footprint. The server never loads it implicitly.
    low = [p.origin[0] - 1, p.origin[1], p.origin[2] - 1]
    high = [p.end[0] + 1, p.end[1], p.end[2] + 1]
    request["limits"]["maxChunks"] = ((high[0] // 16 - low[0] // 16 + 1) *
                                       (high[2] // 16 - low[2] // 16 + 1))
    validate(request)
    return request


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=ROOT / "private/MTB-v1/fixtures")
    parser.add_argument("--origin", nargs=3, type=int, default=[1800, 64, 1800])
    parser.add_argument("--out", type=Path, required=True, help="new file outside the frozen fixture directory")
    parser.add_argument("--verify-only", action="store_true", help="reuse a standing T00 after restart")
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.fixtures.resolve()):
        parser.error("output must be outside frozen fixtures")
    data = canonical(scene(args.fixtures, args.origin, args.verify_only))
    with args.out.open("xb") as stream:
        stream.write(data)
