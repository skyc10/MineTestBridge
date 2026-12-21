"""Exercise the launcher state transitions with synthetic process receipts. No game or login."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import cloud
import lab
import pair


class ReconnectTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.lock = self.root / "shared.lock"
        self.lock.touch()
        game = self.root / "game"
        (game / "mods").mkdir(parents=True)
        self.jar = game / "mods/mtb_client-x.jar"
        self.jar.write_bytes(b"synthetic")
        self.base = ["--server", "server", "--java", "java", "--run-id", "demo"]
        self.command = self.base + ["--game", str(game), "--software", "--writes", "--allow-actions", "--reconnect"]
        self.args = lab.arguments(self.command)
        self.key = "6a1cb03b-4307-4259-8632-a9634a2ca113"
        self.identity = {"actor":"viewer","uuid":str(pair.USER),"connectionId":self.key}
        self.record = {"instance":"fixture","worldSession":"private", "clientLogin":{"viewer":{"attempt":1,"ms":100}},
                       "clientArtifacts":{"viewer":lab.artifacts(game)}}
        self.ack = {**self.identity, "disconnected":True, "confirmed":True, "channelClosed":True,
                    "onlineCount":0, "requestedTick":100, "tick":101}
        self.result = {"worldSession":"private","results":{"online":{"server":self.identity},
                        "drop":{"client":{"authorized":True,"idle":True},"server":self.ack,"source":"network_client"}}}
        self.first = Mock()
        self.first.wait.return_value = 0
        self.jobs = {"server":Mock(), "client":self.first}
        self.jobs["server"].poll.return_value = None
        self.bridge = Mock()
        self.bridge.status.return_value = {"worldSession":"private","instance":"fixture",
                                           "ready":True,"state":"READY","currentTask":None}

    def restart(self):
        lab.reconnect(self.args, self.bridge, self.record, self.jobs, self.root,
                      self.root / "server.log", self.result, self.key)

    def test_only_one_isolated_viewer_with_exact_permissions(self):
        cmd = cloud.command(self.command, self.lock, 90, "custom")
        self.assertIn("--reconnect", cmd)
        for group in ("duo", "visual", "server"):
            with self.assertRaises(ValueError):
                cloud.command(self.command, self.lock, 90, group)
        for flag in (["--case", "x"], ["--check-mcp"], ["--check-server"], ["--peer-game", "b"],
                     ["--allow-capture"], ["--gt-fixtures"], ["--gt-phase", "ports"], ["--session-seconds", "45"]):
            with self.assertRaises(ValueError):
                lab.arguments(self.command + flag)
        for field in ("--allow-actions", "--writes"):
            with self.assertRaises(ValueError):
                lab.arguments([k for k in self.command if k != field])
        with self.assertRaises(ValueError):
            lab.arguments(self.base + ["--reconnect", "--writes", "--allow-actions"])

    def test_bounded_case_sequence_and_distinct_hand_receipts(self):
        for profile in ("forge", "gtnh"):
            cases = [scene for scene, expected, code in lab.reconnect_cases(profile, "new")
                     if expected == "PASS" and code is None]
            plans = ["chest", "disconnect", "rejoin"] if profile == "forge" else [
                "empty-hand", "chest", "disconnect", "return-empty", "rejoin"]
            self.assertEqual(plans, [scene["requestId"] for scene in cases])
            self.assertEqual(1, sum(s["op"] == "fault.disconnect" for scene in cases for s in scene["steps"]))
            self.assertTrue(all(scene["runId"] == "new" for scene in cases))
            self.assertTrue(all(s["op"] not in ("client.transfer","player.transfer","fixture.box")
                                for scene in cases[1 + plans.index("chest"):] for s in scene["steps"]))

    def test_failed_or_ambiguous_drop_never_relaunches(self):
        original = deepcopy(self.ack)
        with patch.object(lab, "connect") as start:
            for field, value in (("actor","viewer2"),("uuid","different"),("connectionId","unknown"),
                                 ("confirmed",False),("channelClosed",False),("disconnected",False),
                                 ("onlineCount",False),("onlineCount",1),("tick",100),("requestedTick",-1)):
                self.ack.update(original)
                self.ack[field] = value
                with self.assertRaises(ValueError):
                    self.restart()
            self.ack.update(original)
            self.result["results"]["drop"]["client"]["authorized"] = False
            with self.assertRaises(ValueError):
                self.restart()
            self.first.wait.assert_not_called()
            start.assert_not_called()

    def test_fail_closed_on_process_timeout_or_error(self):
        with patch.object(lab, "connect") as start:
            self.first.wait.return_value = 1
            with self.assertRaises(ValueError):
                self.restart()
            self.first.wait.side_effect = subprocess.TimeoutExpired("synthetic", 90)
            with self.assertRaises(subprocess.TimeoutExpired):
                self.restart()
            self.assertIs(self.jobs["client"], self.first)
            start.assert_not_called()

    def test_same_process_server_and_identical_client_required(self):
        with patch.object(lab, "connect") as start:
            self.bridge.status.return_value["worldSession"] = "different"
            with self.assertRaisesRegex(ValueError, "World changed"):
                self.restart()
            self.bridge.status.return_value["worldSession"] = "private"
            self.jobs["client"] = self.first
            self.jar.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "JAR changed"):
                self.restart()
            start.assert_not_called()

    def test_only_rejoin_after_a_normal_exit(self):
        second = Mock()
        def rejoin(args, actor, job, jobs, out, server_log, record, *, log_prefix):
            self.first.wait.assert_called_once_with(timeout=90)
            self.assertNotIn("client", jobs)
            self.assertEqual(("viewer","client","rejoin"), (actor,job,log_prefix))
            jobs["client"] = second
            record["clientLogin"] = {"viewer":{"ms":200,"attempt":2}}
        with patch.object(lab, "connect", side_effect=rejoin) as start:
            self.restart()
        start.assert_called_once()
        self.assertIs(second, self.jobs["client"])
        self.assertEqual(100, self.record["clientLogin"]["viewer"]["ms"])
        self.assertEqual(200, self.record["reconnect"]["login"]["ms"])
        self.assertEqual(0, self.record["reconnect"]["clientExit"])

    def test_generated_id_budget_checked_before_start(self):
        for flag, limit in (("--check-server", 57), ("--check-mcp", 60)):
            self.assertEqual("a"*limit, lab.arguments(self.base[:-1] + ["a"*limit, flag]).run_id)
            with self.assertRaises(ValueError):
                lab.arguments(self.base[:-1] + ["a"*(limit + 1), flag])


if __name__ == "__main__":
    unittest.main()
