"""Synthetic evidence for one server, two viewer JVMs and one bounded logout fault."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

import evidence
from test_restart import CLIENT, session, write_run


class ReconnectChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "lab.json"
        self.original = str(uuid4())
        self.joined = str(uuid4())
        self.cases = [session("chest", "trial", 10000, label=self.original),
                      session("disconnect", "trial", 13000, label=self.original, tick=100),
                      session("rejoin", "trial", 20000, label=self.joined, tick=300)]
        self.lab = copy.deepcopy(self.cases[0][-1])
        self.lab.update(endedMs=23000, tasks=[case[-1]["tasks"][0] for case in self.cases],
                        reconnect={"actor": "viewer", "clientExit": 0, "exitedMs": 15000, "startedMs": 16000,
                                   "before": self.original, "after": self.joined,
                                   "login": {"ms": 19000, "attempt": 1}, "loginMs": 20000,
                                   "artifacts": {CLIENT: "b" * 64}})
        self.runs = [write_run(self.root, *case) for case in self.cases]
        self.path.write_bytes(evidence.canonical(self.lab))

    def test_require_exact_no_argument_operation(self):
        definition = evidence.loads((evidence.ROOT / "protocol/client.json").read_bytes())["fault.disconnect"]
        self.assertEqual(definition, {"mode": "fault", "required": {}, "optional": {}})
        for key in ("actor", "peer", "reason", "message", "command", "target", "path", "connectionId"):
            changed = copy.deepcopy(self.cases[1][0])
            changed["steps"][1][key] = "viewer"
            with self.subTest(key=key), self.assertRaises(evidence.BridgeError):
                evidence.validate(changed)

    def test_cli_and_evidence_boundaries(self):
        cmd = [sys.executable, "-B", evidence.__file__, "--require-diagnostics", "--require-reconnect", self.path,
               *self.runs]
        old, drop, rejoined = json.loads(subprocess.check_output(cmd))
        self.assertEqual([old["assertions"], drop["assertions"], rejoined["assertions"]], [9, 7, 8])
        self.assertEqual(rejoined["reconnect"]["kind"], "same_server_new_client")
        self.assertEqual(rejoined["reconnect"]["previousConnectionId"], self.original)
        self.assertEqual(rejoined["reconnect"]["connectionId"], self.joined)
        self.assertNotIn("reconnect", evidence.audit([self.runs[-1]])[0])
        for runs in (self.runs[1:], self.runs[:2], self.runs + self.runs[-1:]):
            with self.assertRaises(ValueError):
                evidence.audit(runs, reconnect=self.path)
        with self.assertRaises(ValueError):
            evidence.audit(self.runs, restart=[self.path] * 2, reconnect=self.path)

    def test_connection_labels_must_match_the_lab(self):
        labels = self.lab["reconnect"]
        for before, after in ((None, self.joined), (self.original, None), (self.original, self.original),
                              (self.joined, self.original), (str(uuid4()), self.joined)):
            with self.subTest(before=before, after=after):
                for key, value in (("before", before), ("after", after)):
                    if value is None:
                        labels.pop(key, None)
                    else:
                        labels[key] = value
                self.path.write_bytes(evidence.canonical(self.lab))
                with self.assertRaisesRegex(ValueError, "connection labels"):
                    evidence.audit(self.runs, reconnect=self.path)

    def test_missing_or_changed_client_receipts(self):
        reconnect = self.lab["reconnect"]
        for target, key, wrong in (
                (self.lab, "worldSession", "another-session"), (self.lab, "clientForced", True),
                (self.lab, "tasks", self.lab["tasks"][::-1]), (reconnect, "actor", "viewer2"),
                (reconnect, "clientExit", 1), (reconnect, "clientExit", False), (reconnect, "clientForced", True),
                (reconnect, "startedMs", 14500), (reconnect, "exitedMs", 14300), (reconnect, "loginMs", 22000),
                (reconnect["login"], "ms", 13000), (reconnect["login"], "attempt", True),
                (reconnect, "artifacts", {CLIENT: "f" * 64})):
            with self.subTest(field=key):
                original = dict(target)
                target[key] = wrong
                self.path.write_bytes(evidence.canonical(self.lab))
                with self.assertRaises(ValueError):
                    evidence.audit(self.runs, reconnect=self.path)
                target.clear()
                target.update(original)
        del reconnect["login"]
        self.path.write_bytes(evidence.canonical(self.lab))
        with self.assertRaises(KeyError):
            evidence.audit(self.runs, reconnect=self.path)

    def test_mixed_or_reused_connection_and_unconfirmed_logout(self):
        _, env, summary, events, _ = self.cases[1]
        drop = summary["results"]["drop"]
        prior = summary["results"]["online"]
        new = self.cases[2][2]["results"]["online"]["server"]
        intent = next(row for row in events if row.get("step") == "drop" and row["type"] == "INTENT")
        for target, key, wrong in (
                (env, "seed", 1000), (env, "capabilities", []), (intent["data"], "mode", "observe"),
                (intent, "actor", "viewer2"), (intent, "actorKind", "server_actor"),
                (prior["server"], "connectionId", self.joined), (drop, "source", "server_actor"),
                (drop["server"], "connectionId", self.joined), (drop["server"], "uuid", self.original),
                (drop["server"], "actor", "viewer2"), (drop["server"], "requestedTick", 102),
                (drop["server"], "tick", 104), (drop["server"], "tick", 106), (drop["server"], "onlineCount", 1),
                (drop["server"], "channelClosed", False), (drop["server"], "confirmed", False),
                (drop["client"], "authorized", False), (drop["client"], "idle", False),
                (drop["client"], "clientTick", 30), (drop["client"], "worldTick", -1),
                (new, "connectionId", self.original),
                (new, "connectionId", "not-a-label"), (new, "uuid", self.joined)):
            with self.subTest(field=key):
                old = target[key]
                target[key] = wrong
                for case in self.cases[1:]:
                    write_run(self.root, *case)
                with self.assertRaises(ValueError):
                    evidence.audit(self.runs, reconnect=self.path)
                target[key] = old


if __name__ == "__main__":
    unittest.main()
