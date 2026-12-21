"""Lifecycle and policy checks use empty synthetic private directories, never a game or an account."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

import pair

BASE = """level-name=MTB_Test
server-ip=127.0.0.1
server-port=25399
white-list=true
enable-query=false
enable-rcon=false
online-mode=true
"""


class PairTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.server = self.root / "server"
        self.server.mkdir()
        for folder in ("MTB_Test", "supervisor", "mtb"):
            (self.server / folder).mkdir()
        identity = str(uuid.uuid4())
        (self.server / ".mtb-isolated").write_text(identity, encoding="ascii")
        (self.server / "MTB_Test/.mtb-isolated").write_text(identity, encoding="ascii")
        policy = {"port": 25399, "profile": "forge", "instance": identity,
                  "actors": [{"id": "viewer", "kinds": ["real_client"]}]}
        (self.server / "mtb/policy.json").write_text(json.dumps(policy), encoding="ascii")
        self.config = self.server / "server.properties"
        self.config.write_text(BASE, encoding="ascii")
        self.roster = self.server / "whitelist.json"
        self.args = argparse.Namespace(server=self.server, offline_test_user=True)

    def test_only_fresh_copy(self):
        pair.pair(self.args)
        self.assertEqual(pair.properties(self.server)["online-mode"], "false")
        self.assertEqual(json.loads(self.roster.read_bytes()), pair.IDENTITIES)
        (self.server / "mtb/status.json").write_text("{}", encoding="ascii")
        with self.assertRaises(ValueError):
            pair.pair(self.args)

    def test_operator_lock_and_world_marker(self):
        guard = self.server / "supervisor/owner.lock"
        guard.write_text("owner", encoding="ascii")
        with self.assertRaises(FileExistsError):
            pair.pair(self.args)
        self.assertEqual(guard.read_text(encoding="ascii"), "owner")
        guard.unlink()
        (self.server / "MTB_Test/.mtb-isolated").write_text(str(uuid.uuid4()), encoding="ascii")
        with self.assertRaises(ValueError):
            pair.pair(self.args)
        self.assertEqual(self.config.read_text(encoding="ascii"), BASE)

    def test_nonloopback_or_insecure(self):
        for text in [BASE.replace("127.0.0.1", "0.0.0.0"), BASE.replace("127.0.0.1", ""),
                     BASE.replace("white-list=true", "white-list=false"),
                     BASE.replace("query=false", "query=true"), BASE.replace("rcon=false", "rcon=true"),
                     BASE.replace("MTB_Test", "ordinary"), BASE + "server-ip=127.0.0.1\n",
                     BASE + "another=value\\\nserver-ip=127.0.0.1\n"]:
            with self.subTest(text=text):
                self.config.write_text(text, encoding="ascii")
                with self.assertRaises(ValueError):
                    pair.pair(self.args)
                self.assertEqual(self.config.read_text(encoding="ascii"), text)
                self.assertFalse(self.roster.exists())

    def test_existing_users_protected(self):
        self.roster.write_text('[{"name":"unrelated"}]', encoding="ascii")
        with self.assertRaises(ValueError):
            pair.pair(self.args)
        self.assertEqual(self.config.read_text(encoding="ascii"), BASE)
        self.assertEqual(self.roster.read_text(encoding="ascii"), '[{"name":"unrelated"}]')

    def test_strict_dual_roster(self):
        policy = self.server / "mtb/policy.json"
        data = json.loads(policy.read_bytes())
        data["actors"].insert(0, {"id": "viewer2", "kinds": ["real_client"]})
        policy.write_text(json.dumps(data), encoding="ascii")
        pair.pair(self.args)
        expected = json.loads(self.roster.read_bytes())
        self.assertEqual([row["name"] for row in expected], ["viewer", "viewer2"])
        self.assertNotEqual(expected[0]["uuid"], expected[1]["uuid"])
        self.assertEqual(expected[0]["uuid"], "5c600f7e-4923-3064-94cd-f39f84421167")
        self.assertEqual(uuid.UUID(expected[1]["uuid"]), pair.USERS["viewer2"])
        self.roster.write_text(json.dumps(expected[::-1]), encoding="ascii")
        pair.pair(self.args)
        for bad in ([expected[0]], expected * 2, [expected[1], expected[1]],
                    [expected[0], {**expected[1], "uuid": expected[0]["uuid"]}],
                    expected + [{"name": "unknown", "uuid": str(uuid.uuid4())}]):
            self.roster.write_text(json.dumps(bad), encoding="ascii")
            with self.assertRaises(ValueError):
                pair.pair(self.args)
            self.assertEqual(json.loads(self.roster.read_bytes()), bad)
        for bad in ["observer", "viewer2", "viewer"]:
            with self.assertRaises(ValueError):
                pair.identities({"actors": [*data["actors"], {"id": bad, "kinds": ["real_client"]}]})

    def test_operator_and_marker_required(self):
        self.args.offline_test_user = False
        with self.assertRaises(ValueError):
            pair.pair(self.args)
        self.args.offline_test_user = True
        (self.server / ".mtb-isolated").unlink()
        with self.assertRaises(ValueError):
            pair.pair(self.args)
        self.assertEqual(self.config.read_text(encoding="ascii"), BASE)

    def test_existing_game_refused(self):
        args = argparse.Namespace(cache=[self.root], game=self.server, pack=None)
        with self.assertRaises(ValueError):
            pair.prepare(args)
        args.game = self.root / "new"
        with self.assertRaises(ValueError):
            pair.prepare(args)

    def test_corrupt_cache_missing_or_traversal(self):
        cache = self.root / "cache"
        cache.mkdir()
        (cache / "asset.bin").write_bytes(b"corrupt")
        game = self.root / "fresh"
        for name in ("asset.bin", "missing", "../outside", r"D:\file"):
            with self.assertRaises(ValueError):
                pair.copy_cache(game, [cache], name, "0" * 64)
        self.assertFalse(game.exists())

    def test_check_only_does_not_run_java(self):
        args = argparse.Namespace(check_only=True, require_gpu=False, software=False)
        with patch.object(pair, "launch_spec", return_value=(self.root, "linux", ["placeholder"], {})), \
                patch.object(pair.subprocess, "run") as java:
            pair.launch(args)
            java.assert_not_called()

    def test_linux_and_windows_library_selection(self):
        for mode, counts in [("forge", (49, 47)), ("gtnh", (69, 67))]:
            win = pair.libraries(mode, "windows")
            linux = pair.libraries(mode, "linux")
            self.assertEqual((len(win), len(linux)), counts)
            self.assertTrue(all("linux" not in file["path"] for file in win))
            self.assertTrue(all("windows" not in file["path"] and "arm" not in file["path"] for file in linux))
            self.assertEqual(sum(bool(file.get("extract")) for file in linux), 2 if mode == "forge" else 1)
            self.assertTrue(all(len(item["sha256"]) == 64 for item in win + linux))
            self.assertTrue(linux[-1]["path"].endswith("minecraft-1.7.10-client.jar"))

    def test_software_is_not_accelerated(self):
        glx = """direct rendering: Yes
    Accelerated: yes
OpenGL vendor string: Intel
OpenGL renderer string: Mesa Intel(R) Graphics
OpenGL version string: 4.6
"""
        self.assertEqual(pair.parse_glx(glx)["classification"], "accelerated")
        for driver in ("llvmpipe", "softpipe", "swrast", "SwiftShader"):
            software = glx.replace("Mesa Intel(R) Graphics", driver)
            self.assertEqual(pair.parse_glx(software)["classification"], "software")
        self.assertEqual(pair.parse_glx(glx.replace("Yes", "No"))["classification"], "unverified")
        self.assertEqual(pair.parse_glx(glx.replace("yes", "no"))["classification"], "unverified")
        with self.assertRaises(ValueError):
            pair.parse_glx("No display")

    def test_no_remote_or_unbound_display(self):
        for name in ("", "localhost:10.0", "127.0.0.1:22", "other:0", ":0 -extra"):
            with self.assertRaises(ValueError):
                pair.local_display({"DISPLAY": name})
        for name in (":0", ":94.0"):
            self.assertEqual(pair.local_display({"DISPLAY": name}), name)

    def test_linux_env_keeps_local_gpu_default(self):
        with patch.dict(os.environ, {"DISPLAY": ":97", "JAVA_TOOL_OPTIONS": "untrusted", "WAYLAND_DISPLAY": "gone"},
                        clear=True):
            env = pair.process_env(self.root, "linux", False)
            self.assertEqual(env["DISPLAY"], ":97")
            self.assertNotIn("LIBGL_ALWAYS_SOFTWARE", env)
            self.assertNotIn("JAVA_TOOL_OPTIONS", env)
            self.assertNotIn("WAYLAND_DISPLAY", env)
            self.assertEqual(env["SDL_VIDEODRIVER"], "x11")
            self.assertTrue(Path(env["XDG_RUNTIME_DIR"]).is_relative_to(self.root))
            self.assertEqual(pair.process_env(self.root, "linux", True)["LIBGL_ALWAYS_SOFTWARE"], "1")

    def test_locked_native_download(self):
        item = next(i for i in pair.libraries("forge", "linux") if i.get("url"))
        with patch.object(pair, "build_opener") as opener:
            for url in ("http://libraries.minecraft.net/x-natives-linux.jar", "https://example.org/a-natives-linux.jar",
                        "https://libraries.minecraft.net/z.jar"):
                with self.assertRaises(ValueError):
                    pair.fetch_linux_native(self.root / "bad.jar", {**item, "url": url})
            opener.assert_not_called()
            opener.return_value.open.return_value = io.BytesIO(b"wrong digest")
            with self.assertRaises(ValueError):
                pair.fetch_linux_native(self.root / "bad.jar", item)
            self.assertFalse((self.root / "bad.jar").exists())

    def test_paired_launch_spec_without_java(self):
        pair.pair(self.args)
        game = self.root / "client"
        (game / "mods").mkdir(parents=True)
        (game / ".mtb-client").write_text("forge", encoding="ascii")
        (game / ".mtb-isolated").write_text(str(uuid.uuid4()), encoding="ascii")
        with zipfile.ZipFile(game / "mods/test.jar", "w") as jar:
            jar.writestr("mtb/client/ClientMod.class", b"fixture")
        status = {"protocol": "1.0", "state": "READY", "heartbeatMs": int(time.time() * 1000),
                  "world": "MTB_Test", "port": 25399,
                  "instance": (self.server / ".mtb-isolated").read_text(encoding="ascii"),
                  "worldSession": "dry-run", "capabilities": ["client.pose"],
                  "actors": [{"id": "viewer", "kinds": ["real_client"]}]}
        path = self.server / "mtb/status.json"
        path.write_text(json.dumps(status), encoding="ascii")
        args = argparse.Namespace(check_only=True, require_gpu=False, software=False, game=game,
                                  server=self.server, java=Path(sys.executable), allow_actions=False, allow_capture=False)
        with patch.object(pair, "classpath", return_value="offline-test"), patch.object(subprocess, "run") as java:
            for system in ("windows", "linux"):
                (game / ".mtb-platform").write_text(system, encoding="ascii")
                _, target, command, _ = pair.launch_spec(args)
                self.assertEqual(target, system)
                self.assertIn("-Xmx2048m", command)
                self.assertEqual(command[command.index("--server") + 1], "127.0.0.1")
                self.assertEqual(command[command.index("--port") + 1], "25399")
                self.assertIn("-Dmtb.client.allowActions=false", command)
                self.assertIn("-Dmtb.client.allowCapture=false", command)
                self.assertIn("-Dmtb.client.session=dry-run", command)
                pair.launch(args)
            args.client_heap_mib = 2688
            _, _, command, _ = pair.launch_spec(args)
            self.assertEqual(["-Xmx2688m"], [arg for arg in command if arg.startswith("-Xmx")])
            args.client_heap_mib = 511
            with self.assertRaises(ValueError):
                pair.launch_spec(args)
            args.client_heap_mib = None
            for key, bad in [("port", 24981), ("instance", "other"), ("world", "other"),
                             ("worldSession", "../escape"), ("state", "STOPPED"), ("heartbeatMs", 0)]:
                path.write_text(json.dumps({**status, key: bad}), encoding="ascii")
                with self.assertRaises(ValueError):
                    pair.launch_spec(args)
            path.write_text(json.dumps(status), encoding="ascii")
            for actor in ["viewer2", "observer", "Viewer"]:
                args.actor = actor
                with self.assertRaises(ValueError):
                    pair.launch_spec(args)
            dual = [{"id": a, "kinds": ["real_client"]} for a in pair.PLAYERS]
            config = self.server / "mtb/policy.json"
            config.write_text(json.dumps({**json.loads(config.read_bytes()), "actors": dual}), encoding="ascii")
            roster = pair.identities({"actors": dual})
            self.roster.write_text(json.dumps(roster[::-1]), encoding="ascii")
            args.actor = "viewer2"
            with self.assertRaises(ValueError):
                pair.launch_spec(args)
            path.write_text(json.dumps({**status, "actors": dual[::-1]}), encoding="ascii")
            _, _, command, _ = pair.launch_spec(args)
            self.assertIn("-Dmtb.client.actor=viewer2", command)
            self.assertEqual(command[command.index("--username") + 1], "viewer2")
            self.assertEqual(command[command.index("--uuid") + 1], pair.USERS["viewer2"].hex)
            self.roster.write_text(json.dumps([*roster, roster[0]]), encoding="ascii")
            with self.assertRaises(ValueError):
                pair.launch_spec(args)
            java.assert_not_called()


if __name__ == "__main__":
    unittest.main()
