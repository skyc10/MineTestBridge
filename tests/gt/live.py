"""Run one stage against an already-running isolated local MTB server. No process control."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk-python"))

from mtb import Bridge, loads


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def submit(bridge, status, run_id, name, verdict, *, code=None, assertions=0):
    data = loads((ROOT / "scenarios/gt" / (name + ".json")).read_bytes())
    data.update(worldSession=status["worldSession"], runId=run_id)
    receipt = bridge.run(data, strict_capabilities=True)
    task = receipt["taskId"]
    report = bridge.wait(task, timeout=data["limits"]["seconds"] + 30)
    print(json.dumps({key: report.get(key) for key in
                      ("taskId", "worldSession", "state", "verdict", "assertions", "firstDifference")},
                     ensure_ascii=False))
    check(report["worldSession"] == status["worldSession"] and report["sha256"] == receipt["sha256"],
          f"{task}: wrong request/session")
    check(report["state"] == "FINISHED" and report["verdict"] == verdict, f"{task}: unexpected outcome")
    check(report["assertions"] == assertions, f"{task}: expected {assertions} assertions")
    if code:
        error = report["firstDifference"]
        check(error["code"] == code and error["xyz"] == data["steps"][0]["at"],
              f"{task}: rejection did not match expected code and position")
        check(not report["results"], f"{task}: a denied operation was confirmed")
    if name == "fixtures":
        again = bridge.run(data)
        check(again["duplicate"] and again["taskId"] == task, f"{task}: request was not deduplicated")
        samples = report["results"]["trace"]["samples"]
        check(len(samples) == 8 and all(b["tick"] == a["tick"] + 1 for a, b in zip(samples, samples[1:])),
              f"{task}: incomplete tick timeline")
        check(all(s["energy"]["stored"] == 0 and not s["progress"]["active"] for s in samples),
              f"{task}: unpowered furnace was not idle")
        receipts = [e for e in bridge.events(task) if e["type"] == "CONFIRMED" and e.get("op") == "gt.fixture"]
        check(len(receipts) == 4, f"{task}: expected four fixture confirmations")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="MTB exchange root, defaults to MTB_ROOT")
    parser.add_argument("--run-id", required=True, help="unique for this isolated test world")
    parser.add_argument("--phase", choices=("discover", "fixtures", "reload"), default="discover")
    parser.add_argument("--before-root", type=Path, help="previous exchange root if running from a restored copy")
    args = parser.parse_args()
    bridge = Bridge(args.root)
    status = bridge.status()
    check(status["ready"], "No fresh local server handshake")
    check(status.get("side") == "dedicated_server" and status.get("mode") == "real_ticks"
          and status.get("mods", {}).get("gregtech") == "5.09.54.279"
          and status.get("adapters", {}).get("gt") == "0.1.0", "Unexpected server or GT adapter version")
    if args.phase == "discover":
        submit(bridge, status, args.run_id, "discovery", "OBSERVED")
    elif args.phase == "fixtures":
        submit(bridge, status, args.run_id, "fixtures", "PASS", assertions=14)
        submit(bridge, status, args.run_id, "occupied", "BLOCKED", code="GT_OCCUPIED")
        submit(bridge, status, args.run_id, "forbidden", "BLOCKED", code="INVALID_ARGUMENT")
    else:
        source = Bridge(args.before_root) if args.before_root else bridge
        before = source.report(args.run_id + ".fixtures")
        check(before["verdict"] == "PASS" and before["assertions"] == 14, "No successful fixture baseline")
        check(before["worldSession"] != status["worldSession"], "Reload requires another server process")
        after = submit(bridge, status, args.run_id, "reload", "PASS", assertions=12)
        for key in ("furnace", "bus", "tank", "power"):
            for field in ("name", "block", "meta", "xyz", "facing"):
                check(before["results"][key][field] == after["results"][key][field],
                      f"{key}.{field} changed on reload")


if __name__ == "__main__":
    main()
