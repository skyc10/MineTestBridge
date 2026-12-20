"""Submit the bundled scenes to an already paired, isolated GTNH instance. Never launches the game."""
import argparse
import json
from pathlib import Path
import sys

from evidence import AT, TEMPLATES, audit, environment, require
from mtb import Bridge, BridgeError, loads, validate


def submit(bridge, scene):
    receipt = bridge.run(scene, strict_capabilities=True)
    task = receipt["taskId"]
    summary = bridge.wait(task, timeout=scene["limits"]["seconds"] + 30)
    print(json.dumps({k: summary[k] for k in ("taskId", "worldSession", "state", "verdict", "assertions",
                                            "firstDifference")}), flush=True)
    require(summary["worldSession"] == scene["worldSession"] and summary["sha256"] == receipt["sha256"]
            and summary["state"] == "FINISHED", f"{task} did not finish in the expected session")
    expected = {"missing": "GT_BASELINE", "unowned": "GT_WRONG_WINDOW"}.get(scene["requestId"])
    if expected:
        failure = summary["firstDifference"]
        require(summary["verdict"] == "BLOCKED" and failure["code"] == expected and failure["step"] == "probe"
                and failure["xyz"] == AT and set(summary["results"]) == {"load"}
                and "visual" not in summary["evidence"], f"{task} did not refuse the invalid operation")
    else:
        assertions = sum(step["op"] == "assert.equal" for step in scene["steps"])
        require(summary["verdict"] == "PASS" and summary["assertions"] == assertions
                and summary["completed"] == len(scene["steps"]), f"{task} did not complete all checks")
    return task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Isolated MTB exchange root, defaults to MTB_ROOT")
    parser.add_argument("--run-id", required=True, help="Unique ID for this sequence")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--existing", action="store_true", help="Reuse an empty LV furnace at [100,120,100]")
    group.add_argument("--prepared", action="store_true", help="Reuse both the furnace and camera supports")
    args = parser.parse_args()
    bridge = Bridge(args.root)
    status = bridge.status()
    require(status["ready"], "No fresh local server handshake")
    environment(status)
    names = ["setup", "stage", "furnace", "missing", "unowned"]
    scenes = []
    for name in names[2 if args.prepared else 1 if args.existing else 0:]:
        data = loads((TEMPLATES / (name + ".json")).read_bytes())
        data.update(worldSession=status["worldSession"], runId=args.run_id)
        validate(data, status, strict_capabilities=True)
        scenes.append(data)
    for scene in scenes:
        task = submit(bridge, scene)
        if scene["requestId"] == "furnace":
            print(json.dumps(audit(bridge, task)), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (BridgeError, ValueError, TypeError, KeyError, OSError, IndexError) as error:
        sys.exit(f"GT client run stopped: {error}")
