"""Generate the industrial control with the same wiring, loads, and independent assertions."""
import argparse
import json
from pathlib import Path


def accelerated(source):
    changed = json.loads(json.dumps(source))
    changed["requestId"] = "glass-controlled"
    changed["requires"].append("time.window")
    selected = {"firstCycle", "secondCycle", "drainTime", "settle", "ignition"}
    steps = []
    for step in changed["steps"]:
        if step["id"] in selected:
            selected.remove(step["id"])
            key = step["id"]
            ignition = key == "ignition"
            if step["op"] != ("wait.block" if ignition else "wait.ticks"):
                raise ValueError("Industrial baseline changed")
            step["op"] = "time.window"
            step["rate"] = 5
            if ignition:
                step["untilBlock"] = step.pop("block")
            steps.extend([step, dict(id=key+"Stop", op="assert.equal", field=key+".stopReason",
                                     expected="BLOCK" if ignition else "LIMIT"),
                          dict(id=key+"Resume", op="assert.equal", field=key+".resumed", expected=True)])
        else:
            steps.append(step)
    if selected:
        raise ValueError("Missing industrial wait")
    changed["steps"] = steps
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    target = parser.parse_args().out
    source = Path(__file__).resolve().parents[1] / "industry/glass-line.json"
    with target.open("x", encoding="utf-8") as output:
        json.dump(accelerated(json.loads(source.read_bytes())), output, indent=2)
