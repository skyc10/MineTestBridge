"""Loopback bind only. All launches/locks use mocks or private temporary fixtures."""
import argparse
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import cloud
import instance
import lab
import launch_checks as checks
import memory_plan


class PortTest(unittest.TestCase):
    def test_same_loopback_port_released_after_wait(self):
        events = []
        with patch.object(socket, "socket") as new, patch.object(checks, "time") as clock:
            sock = new.return_value.__enter__.return_value
            sock.bind.side_effect = [OSError(errno.EADDRINUSE, "busy"), None]
            clock.monotonic.side_effect = [1, 1, 1, 2]
            result = checks.port_check(25402, 75, events.append)
            self.assertEqual(new.call_args_list, [call(socket.AF_INET, socket.SOCK_STREAM)] * 2)
            self.assertEqual(sock.method_calls, [call.bind(("127.0.0.1", 25402))] * 2)
            self.assertEqual(new.return_value.__exit__.call_count, 2)
            clock.sleep.assert_called_once_with(1)
        self.assertEqual(("WAITING", 1, errno.EADDRINUSE), (events[0]["status"], events[0]["attempts"],
                                                           events[0]["errno"]))
        self.assertEqual(result, {"status": "AVAILABLE", "host": "127.0.0.1", "port": 25402,
                                  "attempts": 2, "waitMs": 1000, "waitSeconds": 75})

    def test_busy_port_does_not_retry_other_errors_or_wait_forever(self):
        for error, seconds, repeats, code in [(errno.EACCES, 120, 0, "PORT_BIND_FAILED"),
                                              (errno.EADDRINUSE, 0, 0, "PORT_BUSY"),
                                              (10048, 2, 2, "PORT_BUSY")]:
            with self.subTest(error=error), patch.object(socket, "socket") as new, \
                 patch.object(checks, "time") as clock, self.assertRaises(checks.Blocked) as blocked:
                new.return_value.__enter__.return_value.bind.side_effect = OSError(error, "failure")
                clock.monotonic.return_value = 10
                checks.port_check(25402, seconds)
            self.assertEqual(clock.sleep.call_count, repeats)
            self.assertEqual(blocked.exception.code, code)
            self.assertEqual(blocked.exception.receipt["attempts"], repeats + 1)
        with patch.object(socket, "socket", side_effect=OSError(errno.EADDRINUSE, "socket creation")), \
             patch.object(checks, "time") as clock, self.assertRaisesRegex(checks.Blocked, "PORT_BIND_FAILED"):
            clock.monotonic.return_value = 10
            checks.port_check(25402, 3)
        clock.sleep.assert_not_called()

    def test_actual_reserved_ephemeral_port_and_immediate_release(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
            holder.bind(("127.0.0.1", 0))
            port = holder.getsockname()[1]
            with self.assertRaisesRegex(checks.Blocked, "PORT_BUSY"):
                checks.port_check(port, 0)
        self.assertEqual(checks.port_check(port, 0)["status"], "AVAILABLE")

    def test_cli_and_budget_limits(self):
        argv = ["--server", "unused", "--java", "unused", "--run-id", "trial", "--writes"]
        self.assertEqual(lab.arguments(argv).port_wait, 75)
        for bad in ["-1", "121", "1.5"]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                lab.arguments(argv + ["--port-wait", bad])
        for port, wait in [(1023, 0), (65536, 0), (1234.0, 0), (1234, False), (1234, -1), (1234, 121)]:
            with self.assertRaises(ValueError):
                checks.port_check(port, wait)
        with tempfile.TemporaryDirectory() as temp:
            lock = Path(temp).resolve() / "mock-lock"
            lock.touch()
            cmd = cloud.command(argv + ["--port-wait", "0", "--check-mcp"], lock, 10, "server")
        flags = lab.arguments(cmd[cmd.index(str(ROOT / "tools/lab.py")) + 1:])
        self.assertTrue(flags.check_server and flags.check_mcp)
        self.assertEqual(flags.port_wait, 0)


def receipt(**fields):
    return subprocess.CompletedProcess([], 0, json.dumps(fields).encode(), b"")


class McpTest(unittest.TestCase):
    def setUp(self):
        self.client = receipt(sdkVersion=checks.REFERENCE_MCP)
        self.server = dict.fromkeys(("bridgeVersion", "packageVersion", "serverVersion"), lab.VERSION)

    def test_client_version_warning_and_installed_endpoint_isolated(self):
        env = Path("unused/python")
        with patch.object(subprocess, "run", side_effect=[receipt(sdkVersion="1.30.1"),
                                                        receipt(**self.server)]) as execute:
            check = checks.mcp_check(ROOT, env, lab.VERSION)
        client, server = execute.call_args_list
        self.assertEqual(client.args[0][:3], [sys.executable, "-B", "-c"])
        self.assertIsNone(client.kwargs["env"])
        self.assertEqual(server.args[0][:3], [str(env), "-IB", "-c"])
        self.assertTrue(all(cmd.kwargs["timeout"] == 15 for cmd in (client, server)))
        self.assertEqual((check["status"], check["sdkVersion"], check["warning"]),
                         ("READY", "1.30.1", "MCP_SDK_NOT_REFERENCE"))

    def test_source_server_probe_imports_actual_sdk_and_contract(self):
        # Simulate the external client only. Exercise the real source imports in a clean child.
        original = subprocess.run
        def execute(cmd, **kwargs):
            if cmd[3] == checks._CLIENT:
                return self.client
            self.assertEqual(kwargs["env"]["PYTHONPATH"].split(os.pathsep),
                             [str(ROOT/"sdk-python"), str(ROOT/"mcp-server")])
            return original(cmd, **kwargs)
        with patch.object(subprocess, "run", side_effect=execute):
            check = checks.mcp_check(ROOT, None, lab.VERSION)
        self.assertEqual(check, {"installed": False, "status": "READY", "expectedVersion": lab.VERSION,
                                 "sdkVersion": checks.REFERENCE_MCP, **self.server})

    def test_outer_interpreter_actually_uses_client_pythonpath(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "mcp.py").write_text("raise ImportError('synthetic unavailable SDK')\n")
            with patch.dict(os.environ, {"PYTHONPATH": temp}), \
                 self.assertRaisesRegex(checks.Blocked, "MCP_CLIENT_UNAVAILABLE") as caught:
                checks.mcp_check(ROOT, None, lab.VERSION)
        self.assertNotIn("synthetic", str(caught.exception))

    def test_failures_identify_role_and_preserve_no_paths_or_child_output(self):
        failed = subprocess.CompletedProcess([], 1, b"", b"bad-private-path")
        timeout = subprocess.TimeoutExpired("bad-private-path", 15)
        for result, code in [([failed], "MCP_CLIENT_UNAVAILABLE"),
                             ([timeout], "MCP_CLIENT_TIMEOUT"),
                             ([receipt(sdkVersion="bad-private-path/secret")], "MCP_CLIENT_UNAVAILABLE"),
                             ([self.client, timeout], "MCP_SERVER_TIMEOUT"),
                             ([self.client, FileNotFoundError("bad-private-path")], "MCP_SERVER_UNAVAILABLE"),
                             ([self.client, failed], "MCP_SERVER_UNAVAILABLE")]:
            with self.subTest(code=code), patch.object(subprocess, "run", side_effect=result), \
                 self.assertRaises(checks.Blocked) as caught:
                checks.mcp_check(ROOT, Path("bad-private-path"), lab.VERSION)
            reason = caught.exception
            self.assertEqual(reason.code, code)
            self.assertEqual(reason.receipt["status"], "BLOCKED")
            self.assertNotIn("bad-private-path", str(reason) + str(reason.receipt))
            self.assertIn("PYTHONPATH" if "CLIENT" in code else "--installed", str(reason))

    def test_server_and_both_installed_versions_must_match(self):
        for field in self.server:
            bad = receipt(**{**self.server, field: "99.1.0"})
            with self.subTest(field=field), patch.object(subprocess, "run", side_effect=[self.client, bad]), \
                 self.assertRaisesRegex(checks.Blocked, "MCP_SERVER_VERSION") as caught:
                checks.mcp_check(ROOT, Path("unused"), lab.VERSION)
            self.assertEqual(caught.exception.receipt[field], "99.1.0")


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.main = f"MineTestBridge-{lab.VERSION}.jar"
        self.extra = f"mtb_sample-{lab.VERSION}.jar"
        self.manifest = self.base / "RELEASE.json"
        self.payload = {"project": "MineTestBridge", "version": lab.VERSION, "protocol": "1.0",
                        "sourceCommit": "a" * 40,
                        "artifacts": {f"dist/{name}-{lab.VERSION}.jar": "b" * 64 for name, _ in lab.MODS.values()}}
        self.installed = {self.main: "b" * 64, self.extra: "b" * 64}

    def test_external_mod_and_missing_or_wrong_main(self):
        mods = self.base / "mods"
        mods.mkdir()
        (mods / "mtb_subject-1.jar").write_bytes(b"external")
        (mods / "other.jar").write_bytes(b"other")
        self.assertEqual(lab.artifacts(self.base), {})
        for bad in ({}, {self.extra: "b" * 64}, {**self.installed, "mtb_sample-0.1.0.jar": "a" * 64}):
            with self.assertRaisesRegex(checks.Blocked, "MTB_JAR_SET"):
                lab.deployment_pin(self.base, bad)
        self.assertIs(lab.deployment_pin(self.base, self.installed)["release"], False)

    def test_check_full_release_and_confirm_live_commit_before_writing(self):
        for content in ("{}", "bad manifest", json.dumps({**self.payload, "artifacts": {}})):
            self.manifest.write_text(content)
            with self.assertRaisesRegex(checks.Blocked, "MTB_RELEASE_INVALID"):
                lab.deployment_pin(self.base, self.installed)
        self.manifest.write_text(json.dumps(self.payload))
        for key in self.installed:
            with self.assertRaisesRegex(checks.Blocked, "MTB_JAR_MISMATCH"):
                lab.deployment_pin(self.base, {**self.installed, key: "d" * 64})
        pin = lab.deployment_pin(self.base, self.installed)
        self.assertEqual(pin["sourceCommit"], "a" * 40)
        record = {"jarPreflight": pin, "artifacts": self.installed}
        build = {"sourceCommit": "a" * 40, "sourceDirty": False, "version": lab.VERSION}
        status = {"build": build, "jarSha256": "b" * 64}
        lab.verify_live_build(record, status)
        for bad in ({"sourceDirty": True}, {"sourceDirty": 0}, {"version": "0.1.0"}, {"sourceCommit": "d" * 40}):
            with self.assertRaises(ValueError):
                lab.verify_live_build(record, {**status, "build": {**build, **bad}})
        with self.assertRaises(ValueError):
            lab.verify_live_build(record, {**status, "jarSha256": "d" * 64})


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.server = root / "server"
        self.control = self.server / "supervisor"
        self.game = root / "viewer"
        self.argv = ["--server", str(self.server), "--java", "unused", "--run-id", "trial", "--writes",
                     "--check-server", "--port-wait", "0"]
        args = argparse.Namespace(instance=self.server, port=25402, profile="forge", allow_writes=True,
                                  eula_accepted=True, jar=None, restore=None, clients=1, pack=root / "empty")
        with patch.object(instance, "unpack"), contextlib.redirect_stdout(io.StringIO()):
            instance.init(args)
        self.identity = instance.instance(self.server)[1]["instance"]
        self.old = {"instance": self.identity, "clean": True, "launchId": str(uuid.uuid4()),
                    "supervisorPid": 123, "pid": 456, "exitCode": 0}
        instance.write(self.control / "last-stop.json", self.old)
        (self.game / "mods").mkdir(parents=True)
        (self.game / ".mtb-isolated").write_text(str(uuid.uuid4()))
        # Synthetic deployments intentionally do not claim a packaged binary.
        pin = lab.deployment_pin
        self.enterContext(patch.object(lab, "deployment_pin", lambda _, files: pin(root, files)))
        (self.server / f"mods/MineTestBridge-{lab.VERSION}.jar").write_bytes(b"fixture")
        for path in (self.game, self.server):
            (path / f"mods/mtb_client-{lab.VERSION}.jar").write_bytes(b"fixture")

    def record(self):
        return json.loads((self.control / "lab-trial/lab.json").read_bytes())

    def refused(self, code, *flags):
        # A conflicting lock is deliberate. Neither a client nor the supervisor should be reached.
        (self.control / "owner.lock").write_text("123")
        (self.game / ".mtb-client.lock").write_text("existing")
        args = lab.arguments([*self.argv, "--game", str(self.game), *flags])
        with contextlib.redirect_stdout(io.StringIO()), patch.object(subprocess, "Popen") as start, \
             self.assertRaisesRegex(ValueError, code):
            lab.run(args)
        start.assert_not_called()
        record = self.record()
        self.assertEqual(record["blocked"], code)
        self.assertFalse(record["matched"] or record["launcherStarted"] or record["serverStarted"])
        self.assertEqual(record["tasks"], [])
        self.assertFalse({"clean", "launcherExit", "serverExit", "suite", "mcp"} & record.keys())
        self.assertEqual((self.game / ".mtb-client.lock").read_text(), "existing")
        self.assertEqual((self.control / "owner.lock").read_text(), "123")
        self.assertEqual(lab.read(self.control / "last-stop.json"), self.old)
        self.assertFalse((self.control / "stop").exists())
        return record

    def test_mixed_version_stops_before_port_and_locks(self):
        (self.server / "mods/MineTestBridge-0.1.0.jar").write_bytes(b"old")
        with patch.object(checks, "port_check") as port:
            data = self.refused("MTB_JAR_SET", "--check-mcp")
        port.assert_not_called()
        self.assertNotIn("mcpPreflight", data)
        self.assertEqual(data["jarPreflight"]["status"], "BLOCKED")

    def test_missing_outer_mcp_stops_even_server_suite_before_port_and_locks(self):
        failed = subprocess.CompletedProcess([], 1, b"", b"bad-private-path")
        with patch.object(subprocess, "run", return_value=failed) as command, \
             patch.object(checks, "port_check") as port:
            data = self.refused("MCP_CLIENT_UNAVAILABLE", "--check-mcp", "--installed", "unused")
        port.assert_not_called()
        command.assert_called_once()
        self.assertEqual(command.call_args.args[0][3], checks._CLIENT)
        self.assertIn("PYTHONPATH", data["error"])
        self.assertEqual(data["mcpPreflight"]["status"], "BLOCKED")
        self.assertTrue(data["checks"]["mcp"] and data["checks"]["suite"])

    def test_busy_port_never_starts_supervisor(self):
        with patch.object(socket, "socket") as new, patch.object(checks, "mcp_check") as mcp:
            new.return_value.__enter__.return_value.bind.side_effect = OSError(errno.EADDRINUSE, "busy")
            data = self.refused("PORT_BUSY")
        mcp.assert_not_called()
        self.assertEqual(data["portCheck"]["attempts"], 1)
        self.assertEqual(data["portCheck"]["status"], "BLOCKED")

    def test_memory_is_checked_again_after_wait(self):
        with patch.object(memory_plan, "measure", side_effect=[{"available": 5000}, {"available": 1}]), \
             patch.object(checks, "port_check", return_value={"attempts": 2, "status": "AVAILABLE"}):
            data = self.refused("MEMORY_SHORTFALL", "--reserve-mib", "0")
        self.assertEqual(data["memoryBeforeChecks"]["decision"], "FITS")
        self.assertEqual(data["memoryPlan"]["decision"], "SHORTFALL")

    def test_second_check_race_does_not_count_an_old_stop_or_retry(self):
        args = lab.arguments(self.argv)
        args.port_wait = 75
        owner = Mock(pid=123)
        owner.poll.return_value = owner.wait.return_value = checks.PORT_EXITS["PORT_BUSY"]
        with contextlib.redirect_stdout(io.StringIO()), patch.object(subprocess, "Popen", return_value=owner) as popen, \
             patch.object(checks, "port_check", return_value={"attempts": 1, "status": "AVAILABLE"}), \
             self.assertRaisesRegex(RuntimeError, "exited with code"):
            lab.run(args)
        popen.assert_called_once()
        command = popen.call_args.args[0]
        data = self.record()
        self.assertEqual(command[command.index("--port-wait") + 1], "0")
        self.assertEqual(command[command.index("--launch-id") + 1], data["launchId"])
        self.assertEqual(data["launcherExit"], checks.PORT_EXITS["PORT_BUSY"])
        self.assertEqual(data["blocked"], "PORT_BUSY")
        self.assertEqual(data["portRecheck"], {"code": "PORT_BUSY", "waitSeconds": 0, "status": "BLOCKED"})
        self.assertTrue(data["launcherStarted"])
        self.assertFalse(data["serverStarted"] or data["matched"])
        self.assertFalse({"serverExit", "clean"} & data.keys())
        self.assertEqual(lab.read(self.control / "last-stop.json"), self.old)
        self.assertFalse((self.control / "stop").exists())

    def test_drain_confirms_jvm_only_with_own_receipt_and_distinguishes_exit_codes(self):
        owner = Mock(pid=123)
        owner.poll.return_value = None
        owner.wait.return_value = 1
        (self.control / "owner.lock").write_text("123")
        for current in (False, True):
            live = {**self.old, "clean": False, "exitCode": 42}
            record = {"instance": self.identity, "launchId": live["launchId"] if current else str(uuid.uuid4()),
                      "serverStarted": False}
            instance.write(self.control / "process.json", live)
            instance.write(self.control / "last-stop.json", live)
            with patch.object(lab.time, "sleep"):
                lab.drain(self.server, {"server": owner}, record)
            self.assertEqual(record["serverStarted"], current)
            self.assertEqual((self.control / "stop").exists(), current)
            self.assertEqual(record["launcherExit"], 1)
            if current:
                self.assertEqual(record["serverExit"], 42)
                self.assertFalse(record["clean"])
                self.assertNotIn("blocked", record)
            else:
                self.assertEqual(record["blocked"], "LAUNCHER_FAILED")
                self.assertFalse({"serverExit", "clean"} & record.keys())

    def test_direct_serve_busy_emits_machine_readable_error_before_jvm(self):
        (self.server / instance.FORGE).touch()
        argv = ["instance.py", "serve", str(self.server), "--java", sys.executable, "--port-wait", "0"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(sys, "argv", argv), \
             patch.object(instance, "lock", return_value=contextlib.nullcontext()), \
             patch.object(socket, "socket") as new, patch.object(subprocess, "Popen") as start, \
             self.assertRaises(SystemExit) as stopped:
            new.return_value.__enter__.return_value.bind.side_effect = OSError(errno.EADDRINUSE, "busy")
            instance.main()
        start.assert_not_called()
        self.assertEqual(stopped.exception.code, checks.PORT_EXITS["PORT_BUSY"])
        message = json.loads(out.getvalue())
        self.assertFalse(message["serverStarted"])
        self.assertEqual(message["blocked"], "PORT_BUSY")
        self.assertEqual(message["portCheck"]["waitSeconds"], 0)
        self.assertEqual(lab.read(self.control / "last-stop.json"), self.old)
        self.assertFalse((self.control / "process.json").exists())

    def test_matching_successful_jvm_and_supervisor_receipts(self):
        (self.server / instance.FORGE).touch()
        token = str(uuid.uuid4())
        argv = ["instance.py", "serve", str(self.server), "--java", sys.executable, "--launch-id", token,
                "--port-wait", "0", "--blueprint-throughput"]
        jvm = Mock(pid=456, returncode=0)
        jvm.poll.side_effect = [None, 0, 0]
        def fake_jvm(command, **kwargs):
            self.assertIn("-Dmtb.blueprint.throughput=true", command)
            kwargs["stdout"].write(b"Stopping server\nSaving chunks\n")
            kwargs["stdout"].flush()
            (self.control / "stop").touch()
            return jvm
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(sys, "argv", argv), \
             patch.object(instance, "lock", return_value=contextlib.nullcontext()), \
             patch.object(checks, "port_check", return_value={"status": "AVAILABLE"}) as port, \
             patch.object(subprocess, "Popen", side_effect=fake_jvm), patch.object(instance.time, "sleep"):
            instance.main()
        self.assertEqual(port.call_args.args[:2], (25402, 0))
        jvm.stdin.write.assert_called_once_with(b"save-all\nstop\n")
        live, stopped = [json.loads(line) for line in out.getvalue().splitlines()[-2:]]
        self.assertIs(live["blueprintThroughput"], True)
        self.assertIs(stopped["blueprintThroughput"], True)
        owner = Mock(pid=os.getpid())
        owner.poll.return_value = owner.wait.return_value = 0
        record = {"instance": self.identity, "launchId": token, "serverStarted": False}
        self.assertTrue(lab.own_jvm(live, owner, record))
        for field in ("instance", "launchId", "supervisorPid", "pid"):
            self.assertFalse(lab.own_jvm({**live, field: None}, owner, record))
        self.assertEqual(lab.read(self.control / "last-stop.json"), stopped)
        self.assertFalse((self.control / "process.json").exists())
        lab.drain(self.server, {"server": owner}, record)
        self.assertTrue(record["serverStarted"] and record["clean"])
        self.assertEqual((record["launcherExit"], record["serverExit"]), (0, 0))

    def test_failed_process_receipt_still_requests_normal_shutdown(self):
        (self.server / instance.FORGE).touch()
        argv = ["instance.py", "serve", str(self.server), "--java", sys.executable]
        jvm = Mock(pid=456, returncode=0)
        jvm.poll.return_value = None
        with contextlib.redirect_stdout(io.StringIO()), patch.object(sys, "argv", argv), \
             patch.object(instance, "lock", return_value=contextlib.nullcontext()), \
             patch.object(checks, "port_check", return_value={"status": "AVAILABLE"}), \
             patch.object(subprocess, "Popen", return_value=jvm) as popen, \
             patch.object(instance, "write", side_effect=[OSError("receipt"), None]), \
             self.assertRaisesRegex(OSError, "receipt"):
            instance.main()
        jvm.stdin.write.assert_called_once_with(b"stop\n")
        self.assertNotIn("-Dmtb.blueprint.throughput=true", popen.call_args.args[0])
        jvm.wait.assert_called_once_with(120)
        jvm.terminate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
