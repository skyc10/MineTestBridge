"""Synthetic, fully detached operator and task receipts for the restart audit."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import evidence


MAIN = "MineTestBridge-0.3.0.jar"
CLIENT = "mtb_client-0.3.0.jar"


def session(case, tag, base, *, label=None, tick=0):
    scenario = evidence.loads((evidence.TEMPLATES / (case + ".json")).read_bytes())
    scenario.update(runId=tag, worldSession=tag + "-session")
    task = tag + "." + case
    digest = hashlib.sha256(evidence.canonical(scenario)).hexdigest()
    adapters = {"client": "0.3.0"}
    env = {"protocol": "1.0", "instance": "world", "worldSession": scenario["worldSession"],
           "world": "MTB_Test", "dimension": 0, "seed": 17, "profile": "forge", "packSha256": "e" * 64,
           "side": "dedicated_server", "mode": "real_ticks", "actors": [{"id": "viewer", "kinds": ["real_client"]}],
           "adapters": adapters, "mods": {"minetestbridge": "0.3.0", "mtb_client": "0.3.0"},
           "jarSha256": "a" * 64}
    events = [{"type": "RECEIVED", "data": {"sha256": digest}}]
    if label is not None:
        env["adapters"]["fault"] = "0.3.0"
        env["capabilities"] = ["client.pose", "fault.disconnect"]
        connection = {"actor": "viewer", "uuid": evidence.chest_timeline.UUIDS["viewer"], "connectionId": label}
    results = {}
    checks = 0
    for i, step in enumerate(scenario["steps"]):
        name = step["id"]
        result = {}
        if step["op"] == "assert.equal":
            checks += 1
            result = {"passed": True, "field": step["field"], "expected": step["expected"],
                      "actual": evidence.field(results, step["field"])}
        elif step["op"].startswith("client."):
            window = int(name in ("open", "window", "take", "deposit", "hotbar"))
            client = {"clientTick": i + 30, "windowId": window}
            server = {"tick": tick + 2 * i + 3, "windowId": window}
            if "at" in step:
                server.update(confirmed=True, xyz=step["at"])
            if name == "online":
                client["gl"] = {"renderer": "synthetic"}
                if label is not None:
                    server.update(connection)
            if name in ("window", "hotbar"):
                slot = {"item": "minecraft:stone", "meta": 0, "hasNbt": False, "count": 1,
                        "player": name == "hotbar", "slot": step.get("offset", 0), "local": 8 if name == "hotbar" else 0}
                client.update(slots=[slot], slotCount=63)
            if name in ("take", "deposit"):
                before = [0, 1] if name == "take" else [1, 0]
                server.update(before=before, counts=before[::-1])
                client.update(click="shift_left", slotCanTake=True, clickReturnedStack=True,
                              before=before, predictedCounts=before[::-1], immediateCounts=before[::-1])
            if name == "close":
                client["closed"] = True
            result = {"source": "network_client", "client": client, "server": server}
        elif step["op"] == "fault.disconnect":
            result = {"source": "network_client", "client": {"authorized": True, "idle": True, "clientTick": 35,
                                                            "worldTick": tick + 4},
                      "server": dict(connection, requestedTick=tick + 4, tick=tick + 5, onlineCount=0,
                                     channelClosed=True, disconnected=True, confirmed=True)}
        elif name == "setup":
            result.update(kind="server_actor", networked=False)
        elif name == "seed":
            result["accepted"] = True
        elif name == "after":
            result["counts"] = [0, 1]
        actor = "alice" if name in ("setup", "seed") else "viewer"
        row = {"actor": actor, "actorKind": "server_actor" if actor == "alice" else "real_client",
               "op": step["op"], "step": name}
        events.extend((dict(row, type="INTENT", data={"mode": "fault" if name == "drop" else "observe"}),
                       dict(row, type="CONFIRMED", data=result)))
        results[name] = result
    events.append({"type": "FINISHED", "data": {"verdict": "PASS", "firstDifference": None}})
    for seq, event in enumerate(events, 1):
        event.update(seq=seq, tick=tick + seq, runId=tag, requestId=case)
    receipt = {"taskId": task, "worldSession": env["worldSession"], "state": "FINISHED", "verdict": "PASS",
               "firstDifference": None, "assertions": checks, "elapsedMs": 500, "sha256": digest}
    summary = dict(receipt, runId=tag, requestId=case, startedMs=base + 1000, protocol="1.0", results=results,
                   completed=len(results), actor="viewer", actorKind="real_client", mode="real_ticks",
                   startedTick=tick + 1, endedTick=tick + len(events))
    lab = {"instance": env["instance"], "worldSession": env["worldSession"], "profile": env["profile"],
           "runId": tag, "startedMs": base, "serverReadyMs": base + 100, "loginMs": base + 800,
           "clientLogin": {"viewer": {"ms": base + 300, "attempt": 2}}, "endedMs": base + 2000,
           "clientExit": 0, "serverExit": 0, "clean": True, "matched": True, "adapters": dict(adapters),
           "tasks": [dict(receipt, expected="PASS", matched=True)], "artifacts": {MAIN: "a" * 64, CLIENT: "b" * 64},
           "clientArtifacts": {"viewer": {CLIENT: "b" * 64}}}
    return scenario, env, summary, events, lab


def write_run(root, scenario, env, summary, events, lab):
    run = Path(root, summary["taskId"])
    run.mkdir(exist_ok=True)
    for name, value in (("scenario", scenario), ("environment", env), ("summary", summary)):
        (run / (name + ".json")).write_bytes(evidence.canonical(value))
    (run / "events.jsonl").write_bytes(b"\n".join(map(evidence.canonical, events)))
    return run


class RestartChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runs, self.labs = [], []
        self.sessions = [session("chest", "first", 10000), session("relogin", "second", 20000)]
        for scenario, env, summary, events, lab in self.sessions:
            run = write_run(temp.name, scenario, env, summary, events, lab)
            path = Path(temp.name, "lab-" + lab["runId"], "lab.json")
            path.parent.mkdir()
            path.write_bytes(evidence.canonical(lab))
            self.runs.append(run)
            self.labs.append(path)

    def test_strict_cli_and_legacy(self):
        command = [sys.executable, "-B", evidence.__file__, "--require-diagnostics", "--require-restart",
                   *self.labs, *self.runs]
        old, new = json.loads(subprocess.check_output(command))
        self.assertNotIn("restart", old)
        self.assertEqual(new["restart"]["kind"], "server_and_client_restart")
        self.assertEqual([x["attempt"] for x in new["restart"]["sessions"]], [2, 2])
        self.assertEqual(new["assertions"], 5)
        with self.assertRaises(ValueError):
            evidence.audit(self.runs, restart=self.labs[::-1])
        with self.assertRaises(ValueError):
            evidence.audit(self.runs[:1], restart=self.labs)
        with self.assertRaises(ValueError):
            evidence.audit([*self.runs, self.runs[1]], restart=self.labs)
        del self.sessions[1][-1]["clientArtifacts"]
        self.labs[1].write_bytes(evidence.canonical(self.sessions[1][-1]))
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.labs[0].unlink()
        legacy = evidence.audit(self.runs)[1]
        self.assertTrue(legacy["earlierChestSession"])
        self.assertNotIn("restart", legacy)

    def test_reject_tampered_receipts(self):
        _, env, summary, _, lab = self.sessions[1]
        joins, task = lab["clientLogin"]["viewer"], lab["tasks"][0]
        for target, key, bad in (
                (lab, "worldSession", "first-session"), (lab, "instance", "elsewhere"), (lab, "profile", "gtnh"),
                (lab, "runId", "first"), (lab, "adapters", {}), (lab, "clean", False), (lab, "matched", 1),
                (lab, "clientExit", 1), (lab, "serverExit", False), (lab, "clientForced", True), (lab, "peerExit", 0),
                (lab, "clientLogin", {"viewer2": joins}), (joins, "ms", 999), (joins, "attempt", True),
                (joins, "attempt", 4), (lab, "serverReadyMs", 20301), (lab, "loginMs", 22000), (lab, "endedMs", 21200),
                (lab, "tasks", []), (lab, "tasks", [task, task]), (task, "taskId", "second.chest"),
                (task, "sha256", "d" * 64), (task, "elapsedMs", 501), (task, "expected", "BLOCKED"),
                (task, "matched", False), (task, "firstDifference", {}), (task, "assertions", 4),
                (lab, "clientArtifacts", {}), (lab["artifacts"], MAIN, "c" * 64), (lab["artifacts"], CLIENT, "not-sha"),
                (lab["clientArtifacts"]["viewer"], CLIENT, "d" * 64), (summary, "actor", "viewer2"),
                (env, "actors", [{"id": "viewer", "kinds": ["fake_player"]}]),
                (summary["results"]["window"]["client"]["slots"][0], "hasNbt", True)):
            with self.subTest(field=key):
                original = dict(target)
                try:
                    target[key] = bad
                    with self.assertRaises(ValueError):
                        evidence.restart_session(lab, env, summary)
                finally:
                    target.clear()
                    target.update(original)

    def test_jar_drift_and_overlapping_processes(self):
        _, env, _, _, lab = self.sessions[1]
        (self.runs[1] / "environment.json").write_bytes(evidence.canonical(dict(env, seed=18)))
        with self.assertRaisesRegex(ValueError, "Different world"):
            evidence.audit(self.runs, restart=self.labs)
        env["actors"].append({"id": "viewer2", "kinds": ["real_client"]})
        (self.runs[1] / "environment.json").write_bytes(evidence.canonical(env))
        for change in ("overlap", "jar", "clientSet"):
            altered = copy.deepcopy(lab)
            if change == "overlap":
                altered["startedMs"] = 11999
            elif change == "jar":
                altered["artifacts"][CLIENT] = altered["clientArtifacts"]["viewer"][CLIENT] = "f" * 64
            else:
                altered.update(peerExit=0)
                altered["clientLogin"]["viewer2"] = {"ms": 20400, "attempt": 1}
                altered["clientArtifacts"]["viewer2"] = altered["clientArtifacts"]["viewer"]
            self.labs[1].write_bytes(evidence.canonical(altered))
            with self.subTest(change=change), self.assertRaisesRegex(
                    ValueError, "ordered process" if change == "overlap" else "artifact sets changed"):
                evidence.audit(self.runs, restart=self.labs)

    def test_shared_optional_adapters(self):
        _, env, summary, _, lab = self.sessions[0]
        for name in ("mtb_gt", "mtb_gtclient", "mtb_qz"):
            env["mods"][name] = "0.3.0"
            jar = name + "-0.3.0.jar"
            lab["artifacts"][jar] = "d" * 64
            if name != "mtb_gt":
                lab["clientArtifacts"]["viewer"][jar] = "d" * 64
        env["actors"].append({"id": "viewer2", "kinds": ["real_client"]})
        lab["clientArtifacts"]["viewer2"] = dict(lab["clientArtifacts"]["viewer"])
        lab["clientLogin"]["viewer2"] = {"ms": 10400, "attempt": 1}
        lab["peerExit"] = 0
        self.assertTrue(evidence.restart_session(lab, env, summary)["clean"])
        del lab["clientArtifacts"]["viewer2"]["mtb_gtclient-0.3.0.jar"]
        with self.assertRaises(ValueError):
            evidence.restart_session(lab, env, summary)


if __name__ == "__main__":
    unittest.main()
