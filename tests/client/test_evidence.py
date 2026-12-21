"""Adversarial tests for local test-report consistency. Synthetic records are never game evidence."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evidence


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve() / "viewer.reject-actor"
        self.directory.mkdir()
        self.scene = evidence.loads((evidence.TEMPLATES / "reject-actor.json").read_bytes())
        self.raw = evidence.canonical(self.scene)
        digest = hashlib.sha256(self.raw).hexdigest()
        self.env = {"instance": "synthetic", "worldSession": self.scene["worldSession"], "protocol": "1.0",
                    "world": "MTB_Test", "mode": "real_ticks", "side": "dedicated_server", "adapters": {"client": "test"}}
        diff = {"step": "wrongIdentity", "code": "PERMISSION_DENIED"}
        self.summary = {"taskId": self.directory.name, "protocol": "1.0", "worldSession": self.env["worldSession"],
                        "runId": "viewer", "requestId": "reject-actor", "sha256": digest,
                        "state": "FINISHED", "verdict": "BLOCKED", "startedTick": 1, "endedTick": 4,
                        "actor": "alice", "actorKind": "server_actor", "mode": "real_ticks",
                        "results": {}, "completed": 0, "assertions": 0, "firstDifference": diff}
        self.events = [{"seq": n, "tick": n, "runId": "viewer", "requestId": "reject-actor", "type": t}
                       for n, t in enumerate(["RECEIVED", "INTENT", "ERROR", "FINISHED"], 1)]
        for row in self.events[1:3]:
            row.update(actor="alice", actorKind="server_actor", step="wrongIdentity", op="client.pose")
        self.events[0]["data"] = {"sha256": digest}
        self.events[2]["data"] = diff
        self.events[3]["data"] = {"verdict": "BLOCKED", "firstDifference": diff}

    def write(self):
        (self.directory / "scenario.json").write_bytes(self.raw)
        (self.directory / "summary.json").write_bytes(evidence.canonical(self.summary))
        (self.directory / "environment.json").write_bytes(evidence.canonical(self.env))
        (self.directory / "events.jsonl").write_bytes(b"\n".join(map(evidence.canonical, self.events)))

    def test_sdk_templates(self):
        templates = list(evidence.TEMPLATES.glob("*.json"))
        self.assertGreaterEqual(len(templates), 13)
        for path in templates:
            scene = evidence.loads(path.read_bytes())
            self.assertEqual(evidence.validate(scene)["taskId"], scene["runId"] + "." + path.stem)

    def test_blocked_exactly(self):
        self.write()
        report, = evidence.audit([self.directory])
        self.assertEqual(report["verdict"], "BLOCKED")
        self.assertEqual(report["warnings"], [])
        self.summary["firstDifference"]["code"] = "CLIENT_OFFLINE"
        self.write()
        with self.assertRaisesRegex(ValueError, "wrong role"):
            evidence.audit([self.directory])

    def test_broken_session_digest_and_event(self):
        for record, key, bad in [(self.env, "worldSession", "changed"), (self.summary, "sha256", "0" * 64),
                                 (self.events[1], "actorKind", "real_client"), (self.events[2], "seq", 18),
                                 (self.events[2], "runId", "other")]:
            with self.subTest(key=key):
                previous = record[key]
                record[key] = bad
                self.write()
                with self.assertRaises(ValueError):
                    evidence.audit([self.directory])
                record[key] = previous

    def test_relogin_requires_earlier_session(self):
        chest = ({}, self.env, {"requestId": "chest", "startedMs": 15, "elapsedMs": 10})
        relogin = ({}, {**self.env, "worldSession": "new"}, {"requestId": "relogin", "startedMs": 40})
        with patch.object(evidence, "inspect", side_effect=[chest, relogin]):
            self.assertTrue(evidence.audit(["chest", "relogin"])[1]["earlierChestSession"])
        for index, key, bad in [(1, "instance", "other"), (1, "worldSession", self.env["worldSession"]),
                                 (2, "startedMs", 22)]:
            row = copy.deepcopy(relogin)
            row[index][key] = bad
            with patch.object(evidence, "inspect", side_effect=[chest, row]), self.assertRaises(ValueError):
                evidence.audit(["chest", "relogin"])

    def test_untrusted_image_paths(self):
        with self.assertRaisesRegex(ValueError, "original runs"):
            evidence.picture(self.directory, "still")
        with self.assertRaises(evidence.BridgeError) as error:
            evidence.picture(self.directory.parent / "runs" / self.directory.name, "../other")
        self.assertEqual(error.exception.code, "INVALID_STEP_ID")

    def test_capture_preflight(self):
        scene = evidence.loads((evidence.TEMPLATES / "reject-gui.json").read_bytes())
        for options in ({"gui": True, "fov": 70}, {"gui": True, "thirdPerson": 0}, {"gui": 1}, {"windowId": 2},
                        {"thirdPerson": -1}, {"thirdPerson": 3}, {"fov": 29}, {"fov": 111}, {"fov": 55.5}):
            with self.subTest(options=options), self.assertRaises(evidence.BridgeError):
                scene["steps"] = [{"id": "capture", "op": "client.capture", **options}]
                evidence.validate(scene)

    def test_hotbar_readbacks(self):
        state = {"selected": 2, "empty": True, "count": 0, "hasEmptySlot": True, "cursorOccupied": False,
                 "sneaking": False, "usingItem": False, "containerOpen": False}
        for changed in (False, True):
            previous = {**state, "selected": 0, "empty": False, "count": 1, "item": "mod:book"} if changed else state
            result = {key: {"client": {"hand": dict(hand), "screenOpen": False}, "server": {"hand": dict(hand)}}
                      for key, hand in (("before", previous), ("choose", state), ("after", state))}
            result["choose"]["server"].update(confirmed=True, previousSlot=previous["selected"])
            result["choose"]["client"].update(changed=changed, previousSlot=previous["selected"],
                    method="PlayerControllerMP.updateController" if changed else "already_empty")
            evidence.verify_hand(result)
            for record, key, bad in [(result["choose"]["client"], "changed", not changed),
                                     (result["after"]["server"]["hand"], "selected", 1),
                                     (result["before"]["client"], "screenOpen", True)]:
                old = record[key]
                record[key] = bad
                with self.assertRaises(ValueError):
                    evidence.verify_hand(result)
                record[key] = old

    def test_camera_and_window_evidence(self):
        camera = {"thirdPerson": 0, "fov": 70, "hudHidden": False}
        results = {"camera": {"client": {**camera, "gl": {}}}, "after": {"client": dict(camera)},
                   "open": {"server": {"windowId": 3}}, "close": {"server": {"windowId": 0}}}
        images = {}
        for step in ("window", "hotbar", "again"):
            results[step] = {"client": {"windowId": 3, "clientTick": 15}}
        for step in ("detail", "wide", "rear", "front", "before", "taken", "returned"):
            results[step] = {"client": {"before": dict(camera), "gl": {}, "restored": True, "clientTick": 16}}
            images[step] = {"gui": step in ("before", "taken", "returned"), "windowId": 3,
                            "screenClass": "GuiChest", "sha256": step}
        evidence.verify_cameras(results, images)
        for record, key, bad in [(images["taken"], "windowId", 2), (images["before"], "screenClass", "GuiChat"),
                                 (images["taken"], "sha256", "returned"), (images["wide"], "sha256", "rear"),
                                 (results["wide"]["client"], "restored", False), (results["after"]["client"], "fov", 40),
                                 (results["window"]["client"], "clientTick", 17)]:
            with self.subTest(key=key):
                old = record[key]
                record[key] = bad
                with self.assertRaises(ValueError):
                    evidence.verify_cameras(results, images)
                record[key] = old

    def test_dual_preflight(self):
        scene = evidence.loads((evidence.TEMPLATES / "parallel.json").read_bytes())
        for field, bad in [("peer", "viewer"), ("peer", "alice"), ("frames", 0), ("frames", 1801)]:
            trial = copy.deepcopy(scene)
            trial["steps"][0][field] = bad
            with self.assertRaises(evidence.BridgeError):
                evidence.validate(trial)
        scene["actors"][0]["kind"] = "server_actor"
        with self.assertRaises(evidence.BridgeError):
            evidence.validate(scene)

    def test_paired_frame_times(self):
        step = {"op": "client.parallel", "peer": "viewer2", "frames": 120}
        actors = {"viewer": {"kind": "real_client", "uuid": "5c600f7e-4923-3064-94cd-f39f84421167"},
                  "viewer2": {"kind": "real_client", "uuid": "5ede89eb-1582-345c-8203-5af477fff4bd"}}
        server = {"dispatchedTick": 30, "completedTick": 50, "overlapMs": 900, "overlapConfirmed": True,
                  "tickTimes": {"samples": 20, "meanMspt": 10, "p95Mspt": 15, "maxMspt": 20}}
        frame = {"dispatchedTick": 30, "completedTick": 50}
        for i, user in enumerate(actors):
            frame[user] = {"source": "network_client", "server": {"tick": 49 + i},
                           "client": {"clientTick": 85 + i, "frames": 120, "startedMs": 300 + 50 * i,
                                      "endedMs": 1250 + 50 * i, "medianMs": 8, "p95Ms": 9, "maxMs": 15,
                                      "start": {"gl": {"renderer": "test"}}, "end": {"gl": {"renderer": "test"}}}}
        result = {"source": "paired_network_clients", "server": server, "stages": {"frames": frame}, "identities": actors}
        self.assertEqual(evidence.verify_dual(step, result)["overlapMs"], 900)
        for record, key, bad in [(actors["viewer2"], "uuid", actors["viewer"]["uuid"]),
                                 (frame["viewer2"]["client"], "startedMs", 1251), (server["tickTimes"], "samples", 19),
                                 (frame["viewer"]["client"], "frames", 119), (frame["viewer"]["server"], "tick", 51)]:
            old = record[key]
            record[key] = bad
            with self.assertRaises(ValueError):
                evidence.verify_dual(step, result)
            record[key] = old

    def test_click_diagnostics_and_legacy_evidence(self):
        old = dict(click="shift_left", before=[0, 1], predictedCounts=[1, 0])
        self.assertFalse(evidence.verify_click(old))
        with self.assertRaises(ValueError):
            evidence.verify_click(old, strict=True)
        observed = dict(old, slotCanTake=False, clickReturnedStack=False, immediateCounts=[0, 1])
        self.assertTrue(evidence.verify_click(observed, strict=True))
        for key in ("slotCanTake", "clickReturnedStack", "immediateCounts"):
            with self.assertRaises(ValueError):
                evidence.verify_click({k:v for k,v in observed.items() if k != key})
        for key in ("before", "immediateCounts", "predictedCounts"):
            for value in (None, [-1, 1], [True, 1], [1.0, 0], [1], [1, 2, 3]):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    evidence.verify_click({**observed, key:value})
        with self.assertRaises(ValueError):
            evidence.verify_click(dict(observed, sourceAlreadyEmpty=True), shared=True)
        self.assertTrue(evidence.verify_click(dict(observed, sourceAlreadyEmpty=False), shared=True))

    def test_paired_chest_readbacks(self):
        step = {"op": "client.parallelChest", "peer": "viewer2", "at": [360, 96, 344], "race": True}
        actors = {"viewer": {"kind": "real_client", "uuid": "5c600f7e-4923-3064-94cd-f39f84421167"},
                  "viewer2": {"kind": "real_client", "uuid": "5ede89eb-1582-345c-8203-5af477fff4bd"}}
        server = {"dispatchedTick": 30, "completedTick": 65, "sameChest": True, "synchronized": True,
                  "tickTimes": {"samples": 35, "meanMspt": 10, "p95Mspt": 15, "maxMspt": 20},
                  "conserved": True, "winner": "viewer2", "closed": True, "xyz": step["at"],
                  "before": [4, 7, 1], "after": [4, 8, 0]}
        stages = {}
        for i, phase in enumerate(["empty", "view", "open", "inspect", "click", "sync", "close"]):
            stage = {"dispatchedTick": 30 + 5*i, "completedTick": 35 + 5*i}
            for n, user in enumerate(actors):
                client = {"clientTick": 30 + 5*i + n, "windowId": n + 1, "slot": 0}
                side = {"tick": 34 + 5*i + n, "windowId": n + 1}
                if phase == "view":
                    side["xyz"] = [360, 96, 346 - 4*n]
                if phase == "open":
                    side["xyz"] = step["at"]
                if phase == "inspect":
                    client.update(item="minecraft:stone", counts=[server["before"][n], 1])
                if phase == "click":
                    client.update(click="shift_left", sourceAlreadyEmpty=False,
                                  before=[server["before"][n], 1], predictedCounts=[server["before"][n] + 1, 0],
                                  slotCanTake=True, clickReturnedStack=True,
                                  immediateCounts=[server["before"][n] + 1, 0])
                if phase == "sync":
                    client["counts"] = [server["after"][n], 0]
                if phase == "close":
                    client["closed"] = True
                    side["windowId"] = 0
                stage[user] = {"source": "network_client", "client": client, "server": side}
            stages[phase] = stage
        result = {"source": "paired_network_clients", "server": server, "stages": stages, "identities": actors}
        self.assertEqual(evidence.verify_dual(step, result)["winner"], "viewer2")
        self.assertTrue(evidence.verify_dual(step, result, strict=True)["bothSawStackAtClick"])
        later = stages["click"]["viewer"]["client"]
        later.update(sourceAlreadyEmpty=True, before=[4, 0])
        self.assertFalse(evidence.verify_dual(step, result, strict=True)["bothSawStackAtClick"])
        later.update(sourceAlreadyEmpty=False, before=[4, 1])
        for record, key, bad in [(server, "winner", "viewer"), (server, "after", [5, 8, 0]),
                                 (stages["sync"]["viewer"]["client"], "counts", [5, 0]),
                                 (stages["click"]["viewer"]["client"], "slotCanTake", "true"),
                                 (stages["click"]["viewer"]["client"], "immediateCounts", [1]),
                                 (stages["inspect"]["viewer2"]["client"], "windowId", 1),
                                 (stages["close"]["viewer"]["server"], "windowId", 6),
                                 (stages["view"]["viewer2"]["server"], "xyz", [360, 96, 346])]:
            old = record[key]
            record[key] = bad
            with self.assertRaises(ValueError):
                evidence.verify_dual(step, result)
            record[key] = old
        step["race"] = False
        del stages["click"], stages["sync"], server["winner"]
        server["after"] = server["before"]
        self.assertIsNone(evidence.verify_dual(step, result)["winner"])


if __name__ == "__main__":
    unittest.main()
