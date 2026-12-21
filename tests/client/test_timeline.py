"""Synthetic audit fixtures only. No live instance or saved evidence is read or written."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import chest_timeline
import evidence


def observed(window, player, stone, *, server=False, gui_inits=0):
    state = {"windowId": window, "cursorOccupied": False, "playerStone": player}
    if window:
        state.update(slot0=stone, cachedSlot0=stone, canClick=True)
    if server:
        state.update(checks=2 if window else 0, quantityOnly=False)
        if window:
            state.update(canInteract=True, eventResult="DEFAULT")
    else:
        state.update(chestGui=bool(window), guiInits=gui_inits)
    return state


def runs(first, last, *changes):
    rows = []
    for i, (start, state) in enumerate(changes):
        end = changes[i+1][0] - 1 if i+1 < len(changes) else last
        rows.append({"first": start, "last": end, "worldFirst": start + 900, "worldLast": end + 900, "state": state})
    return {"runs": rows, "samples": last - first + 1, "omittedTicks": 0}


def synthetic(case):
    empty, blocked, race = case == "empty", case == "desync", case != "observe"
    before, after = [0, 4, 1], [1, 4, 0] if race else [0, 4, 1]
    step = {"id": "dual", "op": "client.parallelChest", "at": [376 if empty else (360 if race else 344), 96, 344],
            "peer": "viewer2", "race": race}
    phases = {"empty": (90, 92), "view": (93, 97), "open": (102, 105)}
    if not empty:
        phases["inspect"] = (106, 107)
        if race:
            phases.update(click=(108, 110), sync=(115, 316 if blocked else 116))
        if not blocked:
            phases["close"] = (117, 119) if race else (108, 110)
    end = list(phases.values())[-1][1] + int(empty)
    stages = {phase: {"dispatchedTick": a, "completedTick": b} for phase, (a, b) in phases.items()}
    agreed = "inspect" if blocked or not race else "sync"
    agreement = None if empty else {"phase": agreed, "serverTick": phases[agreed][1],
                                    "counts": before if blocked else after, "clientTicks": {}}
    trace = {"version": 1, "xyz": step["at"], "actors": {}, "lastAgreement": agreement}
    identities = {}
    for i, (user, uuid) in enumerate(chest_timeline.UUIDS.items()):
        identities[user] = {"uuid": uuid, "kind": "real_client"}
        window = 6 + i
        offset = 400 + i * 57
        available = int(not empty)
        initial = observed(window, before[i], available)
        closed = observed(0, after[i], 0)
        final_counts = [after[i], 1 if blocked and i else after[2]]
        final = observed(window, *final_counts)
        server = [(102, observed(0, before[i], 0, server=True)),
                  (104, observed(window, before[i], available, server=True))]
        if "click" in phases:
            server.append((109, observed(window, after[i], 0, server=True)))
        if "close" in phases:
            server.append((end - 1, observed(0, after[i], 0, server=True)))
        exchanges = {}
        trace["actors"][user] = {"uuid": uuid, "server": runs(102, end, *server), "exchanges": exchanges}
        previous = None
        for phase, (sent, received) in phases.items():
            active = 0 if phase in ("empty", "view", "close") else window
            srv = {"tick": received, "windowId": active}
            reply = offset + received
            if phase == "sync" and not i:
                reply = offset + 116
                srv["tick"] = 116
            client = {"clientTick": reply, "worldTick": reply + 900}
            stages[phase][user] = {"source": "network_client", "client": client, "server": srv}
            if phase == "view":
                srv["xyz"] = [step["at"][0], 96, 346 - i * 4]
            if phase in ("empty", "view"):
                continue
            accepted = reply - {"open": 3, "click": 1, "close": 1, "sync": 199 if blocked and i else 0}.get(phase, 0)
            first = previous + 1 if previous else accepted
            previous = reply
            detail = {"acceptedTick": accepted, "replyTick": reply}
            exchanges[phase] = {"sentTick": sent, "replyTick": srv["tick"], "client": detail}
            if phase != "close":
                client["windowId"] = window
            if phase == "open":
                srv["xyz"] = step["at"]
                detail["openCallTick"] = accepted + 1
                changes = [(first, observed(0, before[i], 0)), (reply, dict(initial, guiInits=1))]
            elif phase == "close":
                changes = [(first, closed)]
                detail["closeCallTick"] = accepted
                client["closed"] = True
            else:
                client.update(slot=0, elapsedClientTicks=reply - accepted + 1)
                if phase == "click":
                    old = [before[i], 1]
                    detail.update(clickTick=accepted, beforeClick=list(old), afterClick=list(old))
                    client.update(click="shift_left", slotCanTake=False, clickReturnedStack=False, before=list(old),
                                  immediateCounts=list(old), predictedCounts=list(final_counts), sourceAlreadyEmpty=False)
                    changes = [(first, initial), (reply, final)]
                elif phase == "inspect":
                    client.update(item="minecraft:stone", counts=[before[i], 1])
                    changes = [(first, initial)]
                else:
                    client["counts"] = list(final_counts)
                    changes = [(first, final)]
            detail["observations"] = runs(first, reply, *changes)
            if not empty and phase == agreed:
                agreement["clientTicks"][user] = reply
    if blocked or empty:
        record = {"step": "dual", "xyz": step["at"], "timeline": trace, "open": stages["open"]}
        if blocked:
            record.update(phase="sync", code="CLIENT_DESYNC", actual=[4, 1], expected=[4, 0], participant="viewer2",
                          before=before, serverCounts=after, inspect=stages["inspect"], click=stages["click"],
                          sync=stages["sync"])
        else:
            record.update(phase="inspect", code="STACK_MISMATCH", actual=[0, 4, 0])
    else:
        server = {"before": before, "after": after, "sameChest": True, "closed": True, "conserved": True,
                  "synchronized": True, "xyz": step["at"], "dispatchedTick": 90, "completedTick": end,
                  "tickTimes": {"samples": end - 90, "meanMspt": 10, "p95Mspt": 11, "maxMspt": 20}}
        if race:
            server["winner"] = "viewer"
        record = {"source": "paired_network_clients", "server": server, "stages": stages,
                  "identities": identities, "timeline": trace}
    return step, record


class TimelineTests(unittest.TestCase):
    def test_completed_and_legacy(self):
        for case in ("observe", "race"):
            step, result = synthetic(case)
            report = evidence.verify_dual(step, result, timeline=True)
            trace = report["timeline"]
            self.assertEqual(trace["lastAgreement"]["phase"], "inspect" if case == "observe" else "sync")
            for actor in trace["actors"].values():
                self.assertEqual(actor["exchanges"]["open"]["client"]["observedGuiInits"], 1)
                self.assertGreater(actor["server"]["observedChecks"], 0)
                if case == "race":
                    self.assertFalse(actor["exchanges"]["click"]["client"]["clickReturnedStack"])
            del result["timeline"]
            self.assertNotIn("timeline", evidence.verify_dual(step, result))
            with self.assertRaisesRegex(ValueError, "missing timeline"):
                evidence.verify_dual(step, result, timeline=True)

    def test_bounded_history(self):
        changes = [(i, observed(4, i % 2, 0)) for i in [*range(8), *range(192, 200)]]
        data = runs(0, 199, *changes)
        data["omittedTicks"] = 184
        data["runs"][7].update(last=7, worldLast=907)
        self.assertEqual(chest_timeline.history(data, 0, 199)["omittedTicks"], 184)
        self.assertIsNone(chest_timeline.at(data, 50))
        for wrong in (True, -1, 183, 185):
            with self.assertRaises(ValueError):
                chest_timeline.history(dict(data, omittedTicks=wrong), 0, 199)
        with self.assertRaises(ValueError):
            chest_timeline.history(data, 0, 199, server=True)

    def test_inconsistent_rows_markers_and_receipts(self):
        step, result = synthetic("race")
        trace = result["timeline"]
        actor = trace["actors"]["viewer"]
        exchange = actor["exchanges"]["click"]
        client = exchange["client"]
        sample = client["observations"]["runs"][-1]
        for record, key, wrong in (
                (trace, "version", True), (actor, "uuid", trace["actors"]["viewer2"]["uuid"]),
                (trace, "lastAgreement", None), (trace["lastAgreement"], "phase", "inspect"),
                (actor["server"], "samples", 10), (actor["server"], "omittedTicks", 1),
                (actor["server"]["runs"][1]["state"], "checks", 0), (exchange, "sentTick", 107),
                (exchange, "replyTick", 109), (client, "beforeClick", [0, 0]), (client, "afterClick", [1, 0]),
                (client, "clickTick", 510), (client, "acceptedTick", 508), (client, "replyTick", 512),
                (sample, "worldLast", 0), (sample, "first", 509), (sample["state"], "slot0", 1),
                (sample["state"], "playerStone", 0), (sample["state"], "chestGui", False),
                (sample["state"], "cursorOccupied", True), (sample["state"], "canClick", 1),
                (sample["state"], "guiInits", -1), (actor["exchanges"], "sync", {})):
            with self.subTest(key=key):
                original = record[key]
                record[key] = wrong
                with self.assertRaises((ValueError, KeyError)):
                    evidence.verify_dual(step, result)
                record[key] = original

    def test_persistent_mismatch(self):
        step, error = synthetic("desync")
        report = evidence.verify_dual_failure(step, error, timeline=True)
        self.assertEqual(report["timeline"]["lastAgreement"]["phase"], "inspect")
        self.assertEqual(report["participant"], "viewer2")
        self.assertEqual(report["actual"], [4, 1])
        self.assertEqual(report["expected"], [4, 0])
        for record, key, wrong in (
                (error, "participant", "viewer"), (error, "actual", [4, 0]), (error, "expected", [4, 1]),
                (error, "phase", "click"), (error, "serverCounts", [1, 5, 0]),
                (error["sync"]["viewer2"]["client"], "elapsedClientTicks", 199),
                (error["timeline"]["lastAgreement"], "serverTick", 316)):
            with self.subTest(key=key):
                old = record[key]
                record[key] = wrong
                with self.assertRaises(ValueError):
                    evidence.verify_dual_failure(step, error)
                record[key] = old
        del error["open"], error["timeline"]
        self.assertIsNone(evidence.verify_dual_failure(step, error)["timeline"])
        with self.assertRaises(ValueError):
            evidence.verify_dual_failure(step, error, timeline=True)

    def test_no_click_on_empty_chest(self):
        step, error = synthetic("empty")
        report = evidence.verify_dual_failure(step, error, empty=True)
        self.assertEqual(report["code"], "STACK_MISMATCH")
        self.assertIsNone(report["timeline"]["lastAgreement"])
        for changed in (dict(error, click={}), dict(error, actual=[0, 4, 1]), dict(error, phase="open"),
                        dict(error, timeline=None), dict(error, xyz=[360, 96, 344])):
            with self.assertRaises(ValueError):
                evidence.verify_dual_failure(step, changed, empty=True)

    def test_cleanup_same_session(self):
        fail = ({}, {"worldSession": "one", "instance": "world"},
                {"requestId": "parallel-empty", "runId": "batch", "endedTick": 106, "verdict": "BLOCKED"})
        check = ({}, dict(fail[1]), {"requestId": "parallel-cleanup", "runId": "batch", "startedTick": 109})
        with patch.object(evidence, "inspect", side_effect=[fail, check]):
            self.assertTrue(evidence.audit(["failure", "cleanup"])[1]["readbackAfterFailure"])
        for index, key, wrong in ((1, "instance", "other"), (1, "worldSession", "two"),
                                  (2, "runId", "other"), (2, "startedTick", 105)):
            changed = copy.deepcopy(check)
            changed[index][key] = wrong
            with patch.object(evidence, "inspect", side_effect=[fail, changed]), self.assertRaises(ValueError):
                evidence.audit(["failure", "cleanup"])

    def test_audit_cli_preserves_blocked_verdict(self):
        for case, name in (("empty", "parallel-empty"), ("desync", "parallel-race")):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp:
                scene = evidence.loads((evidence.TEMPLATES / (name + ".json")).read_bytes())
                original = evidence.canonical(scene)
                digest = hashlib.sha256(original).hexdigest()
                folder = Path(temp, scene["runId"] + "." + name)
                folder.mkdir()
                _, error = synthetic(case)
                env = {"instance": "synthetic", "worldSession": scene["worldSession"], "protocol": "1.0",
                       "world": "MTB_Test", "mode": "real_ticks", "side": "dedicated_server",
                       "adapters": {"client": "synthetic"}}
                results = {"setup": {}, "north": {}}
                if case == "desync":
                    results.update(seed={"accepted": True}, seeded={"passed": True})
                summary = {"taskId": folder.name, "protocol": "1.0", "worldSession": env["worldSession"],
                           "runId": scene["runId"], "requestId": name, "sha256": digest, "state": "FINISHED",
                           "verdict": "BLOCKED", "startedTick": 1, "endedTick": 320, "actor": "viewer",
                           "actorKind": "real_client", "mode": "real_ticks", "completed": len(results),
                           "results": results, "assertions": int(case == "desync"), "firstDifference": error}
                events = [{"type": "RECEIVED", "data": {"sha256": digest}}]
                for step in scene["steps"][:len(results) + 1]:
                    actor = step.get("actor", "viewer")
                    row = {"actor": actor, "actorKind": "server_actor" if actor == "alice" else "real_client",
                           "step": step["id"], "op": step["op"]}
                    events.append(dict(row, type="INTENT"))
                    if step["id"] == "dual":
                        events.append(dict(row, type="ERROR", data=error, tick=318))
                    else:
                        events.append(dict(row, type="CONFIRMED", data=results[step["id"]]))
                events.append({"type": "FINISHED", "tick": 320,
                               "data": {"verdict": "BLOCKED", "firstDifference": error}})
                for seq, row in enumerate(events, 1):
                    row.update(runId=scene["runId"], requestId=name, seq=seq)
                    row.setdefault("tick", seq)
                (folder / "scenario.json").write_bytes(original)
                (folder / "summary.json").write_bytes(evidence.canonical(summary))
                (folder / "environment.json").write_bytes(evidence.canonical(env))
                (folder / "events.jsonl").write_bytes(b"\n".join(map(evidence.canonical, events)))
                cmd = [sys.executable, "-B", evidence.__file__, "--require-timeline", "--require-diagnostics", folder]
                if case == "desync":
                    failure = subprocess.run(cmd, capture_output=True)
                    self.assertNotEqual(failure.returncode, 0)
                    cmd.append("--allow-desync")
                report, = json.loads(subprocess.check_output(cmd))
                self.assertEqual(report["verdict"], "BLOCKED")
                self.assertEqual(report["paired"]["actual"], error["actual"])
                self.assertEqual(report["paired"]["timeline"]["lastAgreement"], error["timeline"]["lastAgreement"])


if __name__ == "__main__":
    unittest.main()
