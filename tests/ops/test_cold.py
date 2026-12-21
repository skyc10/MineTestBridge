"""Synthetic Forge idle probes. No JVM, live game, port binding or real ZIP required."""
import argparse
import contextlib
import gzip
import io
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import cold
import instance


class Cold(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.source = self.base / "blank"
        self.target = self.base / "copy"
        self.seal = self.base / "seal.json"
        self.pack = self.base / "test.zip"
        with zipfile.ZipFile(self.pack, "w") as archive:
            for name in (instance.FORGE, instance.MC, "libraries/a/library.jar", "other.txt"):
                archive.writestr(name, name)
        self.enterContext(patch.object(instance, "PIN", instance.sha(self.pack)))
        self.port = self.enterContext(patch.object(instance.launch_checks, "port_check",
                                                   return_value={"status": "AVAILABLE"}))
        with contextlib.redirect_stdout(io.StringIO()):
            instance.init(argparse.Namespace(instance=self.source, profile="forge", pack=self.pack, port=25770,
                                             eula_accepted=True, clients=1, allow_writes=False,
                                             restore=None, jar=None))
        _, policy = instance.instance(self.source)
        self.world = self.source / instance.WORLD
        self.region = self.world / "region/r.-1.0.mca"
        self.region.parent.mkdir()
        self.region.write_bytes(b"synthetic region")
        (self.world / "session.lock").write_bytes(b"not to copy")
        (self.world / "level.dat_old").write_bytes(b"not to copy")
        self.level = self.world / "level.dat"
        self.seed = b"\x0a\x00\x00\x04\x00\x0aRandomSeed" + (74321242).to_bytes(8, "big")
        self.level.write_bytes(gzip.compress(self.seed))
        self.control = self.source / "supervisor"
        self.log = self.control / "123.log"
        self.log.write_bytes(b"Done (\nStopping server\nSaving chunks\n")
        (self.control / "stop").touch()
        instance.write(self.control / "last-stop.json", {"clean": True, "instance": policy["instance"],
                       "log": self.log.name, "exitCode": 0, "startMs": 1, "stopMs": int(time.time()*1000)+1000})
        instance.write(self.control / "idle.json", {"kind": "uninstalled", "profile": "forge", "mods": {},
                       "runDirectories": 0, "snapshot": None, "ready": False, "count": 1, "samples": [{}]})
        (self.source / "home/cache").write_text("private")

    def clone(self, **kwargs):
        options = dict(source=self.source, target=self.target, manifest=self.seal, digest=self.digest,
                       port=25771, eula_accepted=True)
        return cold.clone(**{**options, **kwargs})

    def record(self):
        self.digest = cold.seal(self.source, self.pack, self.seal)["sha256"]

    def test_isolation_and_policy(self):
        original = instance.tree_hashes(self.source)
        self.record()
        self.assertEqual(self.digest, instance.sha(self.seal))
        receipt = self.clone()
        self.assertEqual(receipt, cold.read(self.target / "supervisor/cold.json"))
        self.port.assert_called_once_with(25771, 0)
        _, policy = instance.instance(self.target)
        self.assertNotEqual(policy["instance"], instance.instance(self.source)[1]["instance"])
        self.assertEqual(instance.settings(self.target, policy)["server-port"], "25771")
        self.assertFalse(policy["writes"])
        self.assertFalse(policy["writable"])
        self.assertEqual(policy["coldSeal"], self.digest)
        self.assertEqual(set(instance.tree_hashes(self.target / "mtb")), {"policy.json"})
        self.assertEqual(set(instance.tree_hashes(self.target / instance.WORLD)),
                         {"level.dat", ".mtb-isolated", "region/r.-1.0.mca"})
        self.assertEqual(set(instance.tree_hashes(self.target / "supervisor")), {"cold.json"})
        self.assertFalse((self.target / "home/cache").exists())
        self.assertFalse((self.target / "other.txt").exists())
        self.assertFalse(list((self.target / "mods").iterdir()))
        for folder in ("world", "install"):
            for name, digest in cold.read(self.seal)[folder].items():
                copied = self.target / name
                self.assertEqual(instance.sha(copied), digest)
                self.assertFalse(copied.samefile(self.source / name))
                copied.write_bytes(b"changed")
        second = self.base / "copy2"
        self.clone(target=second, port=25772, allow_writes=True)
        _, other = instance.instance(second)
        self.assertNotEqual(other["instance"], policy["instance"])
        self.assertTrue(other["writes"])
        self.assertEqual(set(other["writable"]), {"minecraft:chest", "minecraft:stone", "minecraft:stained_glass"})
        self.assertFalse(next(a for a in other["actors"] if a["id"] == "observer")["write"])
        self.assertEqual(instance.tree_hashes(self.source), original)

    def test_untrusted_or_invalid_destination(self):
        self.record()
        for change in ({"eula_accepted": False}, {"port": 25770}, {"digest": "0"*64},
                       {"target": self.source}, {"target": self.seal}, {"target": self.source / "nested"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.clone(**change)
        self.port.side_effect = ValueError("busy")
        with self.assertRaisesRegex(ValueError, "busy"):
            self.clone()
        self.assertFalse(self.target.exists())
        self.seal.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.clone()

    def test_contamination(self):
        for name in ("mtb/inbox/request.ready", "mtb/runs/result", "mods/installed.jar",
                     "supervisor/process.json", ".mtb-client.lock", "MTB_Test/playerdata/player.dat",
                     "MTB_Test/stats/person.json", "MTB_Test/forcedchunks.dat", "MTB_Test/other.txt",
                     "libraries/extra.jar"):
            path = self.source / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.record()
            path.unlink()
            if name.startswith("mtb/"):
                path.parent.rmdir()
        with instance.lock(self.source):
            with self.assertRaises(FileExistsError):
                self.record()
            self.assertTrue((self.control / "owner.lock").exists())
        self.assertFalse(self.seal.exists())

    def test_wrong_profile_dirty_stop_and_users(self):
        for name, key, value in (("mtb/policy.json", "profile", "gtnh"),
                                 ("mtb/policy.json", "writes", True),
                                 ("supervisor/last-stop.json", "exitCode", 1),
                                 ("supervisor/last-stop.json", "clean", False),
                                 ("supervisor/idle.json", "kind", "active")):
            path = self.source / name
            original = cold.read(path)
            instance.write(path, {**original, key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.record()
            instance.write(path, original)
        instance.write(self.source / "usercache.json", [{"name": "other"}])
        with self.assertRaises(ValueError):
            self.record()
        instance.write(self.source / "usercache.json", [])
        self.level.write_bytes(gzip.compress(self.seed + b"\x00\x06Player"))
        with self.assertRaises(ValueError):
            self.record()
        self.level.write_bytes(gzip.compress(self.seed))
        with self.log.open("ab") as out:
            out.write(b"joined the game")
        with self.assertRaises(ValueError):
            self.record()

    def test_tampering_and_hardlinks(self):
        self.record()
        for path in (self.region, self.source / instance.FORGE, self.log):
            original = path.read_bytes()
            path.write_bytes(original + b"changed")
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.clone()
            path.write_bytes(original)
        (self.base / "other").hardlink_to(self.region)
        with self.assertRaisesRegex(ValueError, "Hard-linked"):
            self.clone()
        self.assertFalse(self.target.exists())

    def test_exact_empty_ticket_list_only(self):
        ticket = self.world / "forcedchunks.dat"
        ticket.write_bytes(b"\x0a\x00\x00\x09\x00\x0aTicketList" + bytes(6))
        self.record()
        self.clone()
        self.assertFalse((self.target / instance.WORLD / ticket.name).exists())
        ticket.write_bytes(ticket.read_bytes() + b"\0")
        with self.assertRaisesRegex(ValueError, "chunk tickets"):
            self.clone(target=self.base / "copy3")

    def test_target_inventory_before_publication(self):
        self.record()
        original = shutil.copyfileobj

        def mutate(src, dst):
            original(src, dst)
            (self.target / "injected").touch()

        with patch.object(shutil, "copyfileobj", side_effect=mutate), self.assertRaisesRegex(ValueError, "differs"):
            self.clone()
        self.assertFalse((self.target / ".mtb-isolated").exists())

    def test_no_publication_on_interrupted_copy(self):
        self.record()
        original = shutil.copyfileobj

        def mutate(src, dst):
            original(src, dst)
            if Path(src.name) == self.region:
                self.log.write_bytes(b"unexpected change")

        with patch.object(shutil, "copyfileobj", side_effect=mutate), self.assertRaises(ValueError):
            self.clone()
        self.assertFalse((self.target / ".mtb-isolated").exists())
        self.assertFalse((self.control / "owner.lock").exists())
        with self.assertRaises(ValueError):
            self.clone()


if __name__ == "__main__":
    unittest.main()
