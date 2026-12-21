"""Private temporary files and mocked child processes. No server, display, scheduler, or SSH."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import cloud
import instance
import lab
import memory_plan as memory


class MemoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.proc = self.root / "proc"
        self.cgroup = self.root / "cgroup"
        (self.proc / "self").mkdir(parents=True)
        self.cgroup.mkdir()

    def read(self):
        return memory.measure(self.proc, self.cgroup)

    def counters(self, group, limit, current):
        dest = self.cgroup / group
        dest.mkdir(exist_ok=True, parents=True)
        for key, value in [("memory.max", limit), ("memory.current", current)]:
            if value is not None:
                (dest / key).write_text(str(value * memory.MIB) if type(value) is int else value)

    def test_linux_cgroup_visible_ancestor_limit_and_memavailable(self):
        (self.proc / "self/cgroup").write_text("1:ignored:xxxx\n0::/guest/jobs/run\n")
        (self.proc / "meminfo").write_text("MemTotal: 14680064 kB\nMemAvailable: 12582912 kB\nSwapFree: 99999999 kB\n")
        self.counters("", "max", 4096)
        self.counters("guest", 14336, 4096)
        self.counters("guest/jobs", 13500, 2048)
        self.counters("guest/jobs/run", "max", 512)
        data = self.read()
        self.assertEqual((14336, 12288, 10240, "cgroup-v2"),
                         (data["total"], data["memAvailable"], data["available"], data["source"]))
        self.counters("guest/jobs/run", 800, 900)
        self.assertEqual(0, self.read()["available"])
        (self.proc / "self/cgroup").write_text("0::/\n")
        self.counters("", 20000, 512)
        self.assertEqual(12288, self.read()["available"])
        self.assertEqual("meminfo", self.read()["source"])

    def test_unknown_and_incomplete_readings(self):
        self.assertIsNone(self.read()["available"])
        self.counters("", 100, None)
        (self.proc / "meminfo").write_text("MemAvailable: 6144000 kB\n")
        self.assertTrue(self.read()["incompleteCgroup"])
        self.assertIsNone(self.read()["available"])
        self.counters("", "bogus", 100)
        self.assertIsNone(self.read()["available"])
        self.counters("", 2048, 24)
        (self.proc / "meminfo").unlink()
        self.assertEqual(2024, self.read()["available"])
        (self.proc / "self/cgroup").write_text("0::/../../elsewhere\n")
        self.assertEqual(2024, self.read()["available"])

    def test_heap_decisions_at_boundary(self):
        for profile, totals in (("forge", [1536, 3584, 5632]), ("gtnh", [5900, 11020, 16140])):
            for clients, total in enumerate(totals):
                plan = memory.plan(profile, clients, reading={"available": 0})
                self.assertEqual(total, plan["totalHeapMiB"])
                self.assertFalse(plan["enforced"])
                for available, result in [(None, "UNKNOWN"), (total + 1023, "SHORTFALL"), (total + 1024, "FITS")]:
                    plan = memory.plan(profile, clients, reading={"available": available}, reserve_mib=1024)
                    self.assertTrue(plan["enforced"])
                    self.assertEqual(result, plan["decision"])
        plan = memory.plan("gtnh", 2, server_heap_mib=4200, client_heap_mib=3800, reserve_mib=2000,
                           reading={"available": 14000})
        self.assertEqual(200, plan["marginMiB"])
        self.assertEqual("SHORTFALL", memory.plan("gtnh", 2, reading={"available": 14336})["decision"])

    def test_invalid_heap_limits_and_cli(self):
        for values in ({"clients": True}, {"clients": -1}, {"clients": 3}, {"reserve_mib": -1},
                       {"server_heap_mib": True}, {"server_heap_mib": 255}, {"server_heap_mib": 1500.5},
                       {"clients": 1, "client_heap_mib": 511}, {"client_heap_mib": 512}):
            with self.assertRaises(ValueError):
                memory.plan("forge", **{"clients": 0, **values})
        out = io.StringIO()
        with patch.object(memory, "measure", return_value={"available": None}), \
             patch.object(sys, "argv", ["memory_plan.py", "--profile", "gtnh", "--clients", "2", "--reserve-mib", "0"]), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stopped:
            memory.main()
        self.assertEqual(3, stopped.exception.code)
        self.assertEqual("UNKNOWN", json.loads(out.getvalue())["decision"])


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.server = self.root / "server"
        self.lock = self.root / "shared.lock"
        self.lock.touch()
        self.argv = ["--server", str(self.server), "--java", "java", "--run-id", "trial", "--writes"]
        self.one = ["--software", "--game", str(self.root / "game"), "--allow-actions"]
        self.two = ["--peer-game", str(self.root / "peer")]
        args = argparse.Namespace(instance=self.server, port=25402, profile="forge", allow_writes=True,
                                  eula_accepted=True, jar=None, restore=None, clients=2, pack=self.root / "empty")
        with patch.object(instance, "unpack"), contextlib.redirect_stdout(io.StringIO()):
            instance.init(args)
        for target in ("game", "peer"):
            game = self.root / target
            (game / "mods").mkdir(parents=True)
            (game / ".mtb-isolated").write_text("c809d676-4ed8-4b97-bf6d-8059adbac" + ("100" if target=="game" else "101"))
        self.output = self.server / "supervisor/lab-trial/lab.json"
        pin = lab.deployment_pin
        self.enterContext(patch.object(lab, "deployment_pin", lambda _, files: pin(self.root, files)))
        (self.server / f"mods/MineTestBridge-{lab.VERSION}.jar").write_bytes(b"fixture")

    def test_windows_venv_direct_supervisor(self):
        base = self.root / "python.exe"
        base.touch()
        with patch.object(sys, "platform", "win32"), patch.object(sys, "prefix", "isolated"), \
                patch.object(sys, "_base_executable", str(base), create=True):
            self.assertEqual(lab.supervisor_python(), str(base))
            base.unlink()
            with self.assertRaises(ValueError):
                lab.supervisor_python()
            with patch.object(sys, "platform", "linux"):
                self.assertEqual(lab.supervisor_python(), sys.executable)

    def test_quick_plan_and_recheck_after_queue(self):
        cmd = cloud.command(self.argv + ["--installed", "python"], self.lock, 87, "quick")
        self.assertEqual(["flock", "-w", "87", str(self.lock)], cmd[:4])
        self.assertNotIn("xvfb-run", cmd)
        opts = lab.arguments(cmd[cmd.index(str(ROOT / "tools/lab.py")) + 1:])
        self.assertTrue(opts.check_mcp)
        cases = [lab.load_case(path, opts.run_id)[0] for path in opts.case]
        self.assertEqual(["box-reload","conservation","swap","rotation"], [c["requestId"] for c in cases])
        for extra in (self.one, ["--case","x"], ["--check-server"], ["--gt-phase","ports"],
                      ["--session-seconds","60"], ["--blueprint-throughput"]):
            with self.assertRaises(ValueError):
                cloud.command(self.argv + extra, self.lock, 87, "quick")
        with self.assertRaises(ValueError):
            cloud.command(self.argv[:-1], self.lock, 87, "quick")
        with patch.object(lab, "load_case", side_effect=RuntimeError("ready")):
            with self.assertRaisesRegex(RuntimeError, "ready"):
                lab.run(opts)
            for name in ("mtb/status.json","MTB_Test/level.dat","supervisor/process.json"):
                path = self.server / name
                path.touch()
                with self.assertRaisesRegex(ValueError, "unused writable Forge"):
                    lab.run(opts)
                path.unlink()
        self.assertFalse(self.output.exists())

    def test_cloud_exact_order_and_limits(self):
        flags = ["--server-heap-mib", "1700", "--reserve-mib", "2048"]
        for preset, extra, names in [
            ("server", [], []),
            ("visual", [*self.one, "--allow-capture"], ["chest", "reject-gui", "capture"]),
            ("duo", [*self.one, *self.two], ["parallel", "reject-multiview", "parallel-empty", "parallel-cleanup",
                                            "parallel-chest", "parallel-race"])
        ]:
            cmd = cloud.command(self.argv + extra + flags, self.lock, 87, preset)
            self.assertEqual(["flock", "-w", "87", str(self.lock)], cmd[:4])
            self.assertEqual(bool(extra), "xvfb-run" in cmd)
            if extra:
                self.assertIn("-nolisten tcp", cmd[7])
            start = cmd.index(str(ROOT / "tools/lab.py")) + 1
            opts = lab.arguments(cmd[start:])
            self.assertEqual((1700, 2048), (opts.server_heap_mib, opts.reserve_mib))
            self.assertEqual(preset == "server", opts.check_server)
            self.assertEqual(names, [Path(x.split(",")[0]).stem for x in opts.case])
            for case in opts.case:
                lab.load_case(case, opts.run_id)
        with self.assertRaises(ValueError):
            cloud.command(self.argv + self.one + self.two + ["--allow-capture"], self.lock, 0, "duo")
        with self.assertRaises(ValueError):
            cloud.command(self.argv, self.lock, 7201, "server")

    def test_refusal_produces_record_without_owning_any_jvm_or_lock(self):
        control = self.server / "supervisor"
        (control / "owner.lock").write_text("unrelated")
        for idx, available in enumerate((0, None)):
            args = lab.arguments(self.argv + self.one + self.two + ["--reserve-mib", "0"])
            args.run_id += str(idx)
            with patch.object(memory, "measure", return_value={"available": available}), \
                 patch.object(subprocess, "Popen") as start, contextlib.redirect_stdout(io.StringIO()), \
                 self.assertRaisesRegex(ValueError, "MEMORY_"):
                lab.run(args)
            start.assert_not_called()
            data = json.loads((control / ("lab-" + args.run_id) / "lab.json").read_bytes())
            self.assertEqual("MEMORY_" + ("UNKNOWN" if available is None else "SHORTFALL"), data["blocked"])
            self.assertFalse(data["serverStarted"] or data["matched"])
            self.assertNotIn("clean", data)
            self.assertFalse((control / "stop").exists())
            self.assertEqual("unrelated", (control / "owner.lock").read_text())
            self.assertFalse(any(self.root.rglob(".mtb-client.lock")))

    def test_mismatch_and_duplicates_are_reported_before_launch(self):
        for folder in (self.server, self.root / "game", self.root / "peer"):
            (folder / "mods/mtb_client-x.jar").write_bytes(b"client")
            (folder / "mods/thirdparty.jar").write_bytes(b"pack")
        (self.server / "mods/MineTestBridge-x.jar").write_bytes(b"main")
        (self.root / "peer/mods/mtb_client-x.jar").write_bytes(b"different")
        args = lab.arguments(self.argv + self.one + self.two)
        with patch.object(subprocess, "Popen") as start, contextlib.redirect_stdout(io.StringIO()), \
             self.assertRaisesRegex(ValueError, "JAR mismatch for viewer2"):
            lab.run(args)
        start.assert_not_called()
        data = json.loads(self.output.read_bytes())
        self.assertEqual({"viewer", "viewer2"}, set(data["clientArtifacts"]))
        self.assertEqual(["mtb_client-x.jar"], list(data["clientArtifacts"]["viewer"]))
        self.assertFalse(data["serverStarted"] or data["matched"])
        self.assertFalse(any(self.root.rglob(".mtb-client.lock")))
        server = data["artifacts"]
        client = data["clientArtifacts"]["viewer"]
        lab.verify_pairing(server, {"viewer": client, "viewer2": client})
        for changed in [{}, {**server, "mtb_client-y.jar": "a"}, {**server, "mtb_qz-x.jar": "b"}]:
            with self.assertRaises(ValueError):
                lab.verify_pairing(changed, {"viewer": client})

    def test_throughput_requires_no_paired_client_and_is_explicit(self):
        args = lab.arguments(self.argv + self.one + ["--blueprint-throughput"])
        with patch.object(subprocess, "Popen") as start, self.assertRaisesRegex(ValueError, "server-side native"):
            lab.run(args)
        start.assert_not_called()
        args = lab.arguments(self.argv + ["--case", str(ROOT / "scenarios/blueprint/small.json"),
                                         "--blueprint-throughput"])
        with patch.object(lab.launch_checks, "port_check", return_value={"attempts": 1}), \
             patch.object(subprocess, "Popen", side_effect=OSError("test stop")) as start, \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(OSError, "test stop"):
            lab.run(args)
        self.assertIn("--blueprint-throughput", start.call_args.args[0])
        record = json.loads(self.output.read_bytes())
        self.assertIs(record["blueprintThroughput"], True)
        self.assertEqual(set(record["phaseMs"]), {"preflight", "startup", "cleanup"})

    def test_advisory_passes_exact_heap_limit_and_releases_guards(self):
        args = lab.arguments(self.argv + ["--check-server", "--server-heap-mib", "1312"])
        with patch.object(memory, "measure", return_value={"available": 1}), \
             patch.object(lab.launch_checks, "port_check", return_value={"attempts": 1}), \
             patch.object(subprocess, "Popen", side_effect=OSError("test stop")) as start, \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(OSError, "test stop"):
            lab.run(args)
        command = start.call_args.args[0]
        self.assertNotIn("--blueprint-throughput", command)
        self.assertEqual("1312", command[command.index("--server-heap-mib") + 1])
        data = json.loads(self.output.read_bytes())
        self.assertEqual("SHORTFALL", data["memoryPlan"]["decision"])
        self.assertEqual(data["blocked"], "LAUNCHER_FAILED")
        self.assertFalse(data["launcherStarted"] or data["serverStarted"])
        self.assertFalse(data["memoryPlan"]["enforced"] or data["matched"])


if __name__ == "__main__":
    unittest.main()
