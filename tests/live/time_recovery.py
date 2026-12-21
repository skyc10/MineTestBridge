"""Cancel or time out a known running window and check wall time after the last in-flight tick."""
import argparse
from pathlib import Path
import sys
import json

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"sdk-python"))
from mtb import Bridge, scenario, loads


def check(ok, name):
    if not ok:
        raise ValueError(name)


def verify(bridge, run):
    status = bridge.status()
    check(status["ready"] and status["writes"] and status["profile"] == "forge"
          and "time.window" in status["capabilities"], "Requires enabled Forge time adapter")
    session = status["worldSession"]
    for phase in ("cancel", "expiry"):
        step = dict(id="window", op="time.window", holdMs=800, rate=5, ticks=1000)
        scene = scenario(session,run,phase,[step],limits=dict(ticks=1400,seconds=1 if phase=="expiry" else 30))
        receipt = bridge.run(scene, strict_capabilities=True)
        check(not receipt["duplicate"],"Use a new run ID")
        task = receipt["taskId"]
        if phase == "cancel":
            for event in bridge.events(task, timeout=6):
                if event["type"]=="PROGRESS" and event.get("step")=="window":
                    check(bridge.cancel(task)["requested"], "Expected an in-flight cancellation")
                    break
        summary = bridge.wait(task,timeout=10)
        state, code = ("CANCELLED","CANCELLED") if phase=="cancel" else ("TIMED_OUT","TIMEOUT")
        diff = summary["firstDifference"]
        check(summary["mode"]=="controlled_ticks" and summary["state"]==state and summary["verdict"]=="BLOCKED"
              and summary["worldSession"]==session and summary["sha256"]==receipt["sha256"]
              and diff["code"]==code and diff["step"]=="window" and diff["pendingIntent"] is True
              and 0 <= diff["lastProgress"]["completed"] < step["ticks"],"Unexpected termination")
        baseline = loads((ROOT/"scenarios/time/baseline.json").read_bytes())
        baseline.update(worldSession=session, runId=run, requestId="after-"+phase)
        after = bridge.run(baseline, strict_capabilities=True)
        check(not after["duplicate"], "Duplicate recovery")
        result = bridge.wait(after["taskId"], timeout=10)
        check(result["worldSession"]==session and result["sha256"]==after["sha256"]
              and result["verdict"]=="PASS" and result["mode"]=="real_ticks"
              and result["assertions"]==7 and result["results"]["clock"]["elapsedNs"]>=1500000000,
              "Natural cadence not restored")
        print(json.dumps(dict(task=task, state=state, confirmedBeforeStop=diff["lastProgress"]["completed"],
                              resumed40Ns=result["results"]["clock"]["elapsedNs"])))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id",required=True)
    args = parser.parse_args()
    verify(Bridge(args.root),args.run_id)
