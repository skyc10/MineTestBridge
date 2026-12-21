"""No Java, no real game files and no network."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import instance
import lab
import pair


class Probe(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.target=self.root/"server"

    def initialize(self,dest=None,clients=1,restore=None,accepted=True):
        args=argparse.Namespace(instance=dest or self.target,port=25253,profile="forge",allow_writes=True,
                                eula_accepted=accepted,jar=None,restore=restore,clients=clients,pack=self.root/"no.zip")
        with patch.object(instance,"unpack"):
            instance.init(args)
        return instance.instance(args.instance)

    def test_explicit_and_never_existing(self):
        with self.assertRaises(ValueError):
            self.initialize(accepted=False)
        self.assertFalse(self.target.exists())
        self.initialize()
        with self.assertRaises(ValueError):
            self.initialize()

    def test_industry_only_for_new_writable_servers(self):
        _, baseline = self.initialize()
        self.assertNotIn("minecraft:hopper", baseline["writable"])
        args=argparse.Namespace(instance=self.root/"line",port=25254,profile="forge",allow_writes=True,
                                eula_accepted=True,jar=None,restore=None,clients=1,pack=self.root/"no.zip",
                                industry_fixtures=True)
        with patch.object(instance,"unpack"):
            for name, value in (("allow_writes",False), ("profile","unknown"), ("restore",self.target)):
                with patch.object(args,name,value), self.assertRaisesRegex(ValueError,"fresh writable Forge"):
                    instance.init(args)
                self.assertFalse(args.instance.exists())
            instance.init(args)
            with patch.object(args, "profile", "gtnh"), patch.object(args,"instance",self.root/"gt"):
                instance.init(args)
                self.assertIn("minecraft:hopper",instance.instance(args.instance)[1]["writable"])
        _, policy = instance.instance(args.instance)
        self.assertEqual(policy["writable"], baseline["writable"] + ["minecraft:hopper"])
        self.assertNotIn("hopper", instance.ITEMS)

    def test_identity(self):
        root,policy=self.initialize()
        self.assertEqual(instance.settings(root,policy)["server-ip"],"127.0.0.1")
        (root/instance.WORLD/".mtb-isolated").write_text("wrong")
        with self.assertRaises(ValueError):
            instance.instance(root)

    def test_unrelated_roster(self):
        root,policy=self.initialize(clients=2)
        pair.pair(argparse.Namespace(server=root,offline_test_user=True))
        self.assertEqual(instance.settings(root,policy)["online-mode"],"false")
        roster=root/"whitelist.json"
        users=json.loads(roster.read_bytes())
        self.assertEqual(len(users),2)
        users[0]["uuid"]=users[1]["uuid"]
        instance.write(roster,users)
        with self.assertRaises(ValueError):
            instance.settings(root,policy)

    def test_unsafe_properties(self):
        root,policy=self.initialize()
        props=root/"server.properties"
        original=props.read_text()
        for bad in (original+"server-ip=127.0.0.1\n",original.replace("server-ip=127.0.0.1","server-ip="),
                    original.replace("enable-query=false","enable-query=true"),original.replace("MTB_Test","personal"),
                    original.replace("white-list=true","white-list=false"),original.replace("enable-rcon=false","enable-rcon=true")):
            props.write_text(bad)
            with self.assertRaises(ValueError):
                instance.settings(root,policy)

    def test_snapshot_identity_and_integrity(self):
        root,policy=self.initialize()
        snap=argparse.Namespace(instance=root,output=self.root/"snap")
        save=root/instance.WORLD/"level.dat"
        save.write_bytes(b"synthetic")
        with self.assertRaises(FileNotFoundError):
            instance.snapshot(snap)
        instance.write(root/"supervisor/last-stop.json",{"clean":True,"instance":policy["instance"]})
        with instance.lock(root),self.assertRaises(FileExistsError):
            instance.snapshot(snap)
        instance.snapshot(snap)
        other,conf=self.initialize(self.root/"restored",restore=snap.output)
        self.assertNotEqual(conf["instance"],policy["instance"])
        self.assertEqual((other/instance.WORLD/"level.dat").read_bytes(),save.read_bytes())
        (snap.output/instance.WORLD/"level.dat").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.initialize(self.root/"another",restore=snap.output)

    def test_old_heartbeat(self):
        root,policy=self.initialize()
        info={"state":"READY","heartbeatMs":0,"instance":policy["instance"],"worldSession":"old"}
        instance.write(root/"mtb/status.json",info)
        self.assertIsNone(lab.ready(root,policy["instance"],"previous"))
        with patch("time.time",return_value=1):
            self.assertIsNone(lab.ready(root,policy["instance"],"old"))
            self.assertIsNone(lab.ready(root,"wrong","previous"))
            self.assertEqual(lab.ready(root,policy["instance"],"previous"),info)

    def test_no_indirect_destination(self):
        link=self.root/"dest"
        try:
            link.symlink_to(self.root/"not-created",target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            self.initialize(link)

    def test_bad_pack(self):
        pack=self.root/"invalid.zip"
        pack.write_bytes(b"not-a-pack")
        with self.assertRaises(ValueError):
            instance.unpack(pack,self.target,"forge")
        self.assertFalse(self.target.exists())
