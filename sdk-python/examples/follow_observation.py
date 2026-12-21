"""Review an archived snapshot or exploration task. Never submit the generated scenario."""

import argparse
import sys

from mtb import Bridge, BridgeError, canonical


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", help="completed read-only OBSERVED task, e.g. observe.<requestId>")
    parser.add_argument("--archived", action="store_true", help="use only the saved environment")
    parser.add_argument("--box-contract", action="store_true",
                        help="explicitly apply scenarios/actors/box-reload.json's chest fixture contract")
    args = parser.parse_args()
    bridge = Bridge()
    options = {"source_task": args.task, "archived": args.archived}
    plan = bridge.plan_observation(**options)
    if args.box_contract:
        # Use the independent fixture specification. Never copy a value from the result.
        original = bridge.export(args.task)
        point = next((s for s in original["steps"] if s["op"] == "world.scan"
                      and s["at"] == [520, 80, 520] and s["size"] == [1, 1, 1]), None)
        if not point:
            parser.error("the box contract requires a one-cell snapshot at [520,80,520]")
        field = f"{point['id']}.cells.0.block"
        plan = bridge.plan_observation(**options, expectations={
            "source": "actors-box-reload-v1", "checks": {field: "minecraft:chest"}})
    else:
        # Prefer inspecting the first recorded tile. Show registry continuation if no tile was found.
        choices = list(plan["choices"])
        key = next((k for prefix in ("tile:", "next:") for k in choices if k.startswith(prefix)), None)
        if key:
            plan = bridge.plan_observation(**options, follow=[key])
    sys.stdout.buffer.write(canonical(plan) + b"\n")


if __name__ == "__main__":
    try:
        main()
    except BridgeError as exc:
        sys.stderr.buffer.write(canonical({"error": exc.as_dict()}) + b"\n")
        raise SystemExit(2)
