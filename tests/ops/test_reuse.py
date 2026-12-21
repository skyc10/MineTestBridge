"""Exercise fixed GTNH handoffs using a private SDK exchange and synthetic server records."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reuse
from mtb import Bridge, canonical, loads
from mtb.protocol import digest
if __package__:
    from .test_warm import fixture, put
else:
    from test_warm import fixture, put


class ReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.after = lambda summary: None
        self.original_wait = Bridge.wait
        wait = patch.object(Bridge, "wait", lambda b, t, timeout=60: self.receive(b, t, timeout))
        wait.start()
        self.addCleanup(wait.stop)
        self.prepare("first")

    def prepare(self, name):
        self.root = self.base / name
        self.calls = 0
        self.exchange = self.root / "mtb"
        env = self.env = fixture(self.root)
        env.update(profile="gtnh", packSha256=reuse.PIN, minecraft="1.7.10", forge="10.13.4.1614",
                   dimension=0, writes=True, writable=["minecraft:glass", "minecraft:stone"])
        env["mods"]["gregtech"] = "5.09.54.279"
        env["actors"].append(dict(id="alice", kinds=["server_actor"], write=True))
        env["capabilities"] = sorted({s["op"] for s in reuse.request("session","sample","1A")["steps"]})
        env["bounds"]["max"] = [2047,245,2047]
        env["limits"].update(ticks=300, seconds=20, maxBlocks=64)
        put(self.exchange/"policy.json", {k:env[k] for k in loads((self.exchange/"policy.json").read_bytes())})
        put(self.root/"supervisor/process.json", dict(instance=env["instance"], startMs=1, supervisorPid=1,
                                                       timeControl=False, blueprintThroughput=False))
        for filename in ("ops.json", "whitelist.json"):
            put(self.root/filename, [])
        with (self.root/"server.properties").open("a") as f:
            f.write("online-mode=true\n")
        self.status()

    def status(self):
        put(self.exchange / "status.json", dict(self.env, tick=self.calls*100, state="READY",
                                                 currentTask=None, heartbeatMs=int(time.time()*1000)))

    def receive(self, bridge, task, timeout):
        if not timeout:
            return self.original_wait(bridge, task, timeout=0)
        start = self.calls * 100
        self.calls += 1
        (self.exchange / "inbox" / (task + ".ready")).unlink()
        folder = self.exchange / "runs" / task
        folder.mkdir()
        raw = (self.exchange / "requests" / (task + ".json")).read_bytes()
        (folder / "scenario.json").write_bytes(raw)
        put(folder / "environment.json", self.env)
        scene = loads(raw)
        run, request = task.split(".")
        results = {}
        tick = start
        events = []

        def event(kind, data, **extra):
            events.append(dict(seq=len(events)+1, tick=tick, timeMs=tick+1, type=kind, data=data,
                               actor="alice", actorKind="server_actor", runId=run, requestId=request, **extra))

        event("RECEIVED", {"sha256": digest(raw)})
        block = "minecraft:air"
        assertions = 0
        for step in scene["steps"]:
            tick += 1
            key, op = step["id"], step["op"]
            mode = "fixture" if op in ("world.set","world.break") else (
                "control" if op in ("wait.ticks", "assert.equal") else "observe")
            event("INTENT", {"at": step.get("at"), "mode":mode}, step=key, op=op)
            pos = [8,160,8]
            if op == "player.state":
                data = dict(actor="alice", kind="server_actor", allowed=True, connected=False, networked=False,
                            profile="MTB_247cc1c1d4f8", uuid="247cc1c1-d4f8-3930-8728-62a2c650c306", lifecycle="declared",
                            inventoryAvailable=False, scoreboard=dict(source="vanilla_scoreboard", teamed=False, owned=False))
            elif op == "assert.equal":
                assertions += 1
                data = dict(field=step["field"], actual=step["expected"], expected=step["expected"], passed=True)
            elif op == "world.clearance":
                data = dict(origin=[7,159,7], size=[3,3,3], volume=27, source="server_world", complete=True,
                            total=0, obstacles=0, clear=True, unloaded=0, cells=[], firstTick=tick, lastTick=tick)
            elif op == "wait.ticks":
                tick += step["ticks"]
                data = dict(elapsed=step["ticks"], tick=tick)
            elif op == "world.chunk":
                data = dict(xyz=pos, tick=tick, loaded=True)
            else:
                data = dict(xyz=pos, tick=tick, loaded=True, block=block, tile=False, meta=0)
                if op != "world.get":
                    block = step["block"] if op == "world.set" else "minecraft:air"
                    data.update(before=data.copy(), method="native_fixture", block=block)
            results[key] = data
            event("CONFIRMED", data, step=key, op=op)
        tick += 1
        event("FINISHED", {"verdict":"PASS"})
        summary = dict(runId=run, requestId=request, taskId=task, worldSession=scene["worldSession"],
                       sha256=digest(raw), state="FINISHED", verdict="PASS", actor="alice",
                       actorKind="server_actor", protocol="1.0", mode="real_ticks", startedMs=start+1, elapsedMs=tick-start,
                       startedTick=start, endedTick=tick, usage=dict(blocks=59 if "place" in results else 28, chunks=1),
                       assertions=assertions, completed=len(results), results=results)
        self.after(summary)
        (folder / "events.jsonl").write_bytes(b"".join(canonical(e) + b"\n" for e in events))
        put(folder / "summary.json", summary)
        self.status()
        return self.original_wait(bridge, task, timeout=0)

    def test_resident_mode_cannot_acquire_a_chunk(self):
        for key in reuse.PLAN:
            scene = reuse.request("session", "sample", key)
            for step in scene["steps"]:
                self.assertNotIn(step["op"], ("world.load", "world.unload"))
                self.assertNotIn("load", step)
            self.assertTrue(all(step["expected"] is True for step in scene["steps"]
                                if step.get("field") in ("incoming.loaded", "outgoing.loaded")))

    def test_round_trip_and_offline_audit(self):
        report = reuse.run(self.root)
        self.assertEqual(report["status"], "MATCH", report)
        self.assertNotIn("never-print", str(report))
        self.assertNotIn(self.env["worldSession"], str(report))
        self.assertEqual([r["assertions"] for r in report["tasks"]], [16,16,16,16,11])
        self.assertEqual([r["block"] for r in report["tasks"]], ["minecraft:stone","minecraft:glass",
                                                               "minecraft:glass","minecraft:stone",None])
        self.assertEqual(reuse.run(self.root)["reason"], "ALREADY_CLAIMED")
        (self.root/"supervisor/process.json").unlink()
        self.assertTrue(reuse.audit(self.root, report))
        changed = deepcopy(report)
        changed["tasks"].reverse()
        with self.assertRaises(ValueError):
            reuse.audit(self.root, changed)
        last = self.exchange / "runs" / report["tasks"][-1]["taskId"] / "events.jsonl"
        last.write_bytes(b"\n".join(last.read_bytes().splitlines()[:-1])+b"\n")
        with self.assertRaises(reuse.ERRORS):
            reuse.audit(self.root, report)
        self.assertEqual(self.calls, 5)

    def test_preflight_guards(self):
        for i, mutate in enumerate((lambda: self.env.update(writes=False),
                                    lambda: self.env["capabilities"].append("time.window"),
                                    lambda: self.env["actors"][1].update(write=False),
                                    lambda: self.env["mods"].update(gregtech="other"),
                                    lambda: (self.exchange/"inbox"/"other.ready").touch(),
                                    lambda: (self.root/"supervisor/stop").touch(),
                                    lambda: put(self.root/"whitelist.json", ["player"]),
                                    lambda: self.env["writable"].remove("minecraft:glass"))):
            with self.subTest(case=i):
                self.prepare("pre"+str(i))
                mutate()
                self.status()
                self.assertEqual(reuse.run(self.root)["status"], "QUARANTINE")
                self.assertEqual(self.calls, 0)

    def test_blocked_task_keeps_position_not_arbitrary_message(self):
        diff = dict(code="CHUNK_UNLOADED", step="beforeCell", xyz=[8,160,8], message="never-print")
        self.after = lambda s: s.update(verdict="BLOCKED", firstDifference=diff)
        report = reuse.run(self.root)
        self.assertEqual(report["status"], "QUARANTINE")
        self.assertEqual(report["failure"]["xyz"], diff["xyz"])
        self.assertEqual(report["failure"]["step"], "beforeCell")
        self.assertNotIn("never-print", str(report))
        self.assertEqual(self.calls, 1)

    def test_negative_handoffs_never_retry_or_cleanup(self):
        def timeout(s):
            raise TimeoutError("never-print")
        for i, mutate in enumerate((lambda s: s["results"]["after"].update(obstacles=1),
                                    lambda s: s["results"]["proof"].update(block="minecraft:air"),
                                    lambda s: s["results"]["place"]["before"].update(tile=True),
                                    lambda s: s["results"]["remove"].update(method="unexpected"),
                                    lambda s: s["results"]["exit"]["scoreboard"].update(teamed=True),
                                    lambda s: s["results"]["outgoing"].update(loaded=False),
                                    lambda s: s["results"]["incoming"].update(loaded=False),
                                    lambda s: s["results"]["stillResident"].update(passed=False),
                                    lambda s: s["usage"].update(chunks=2),
                                    lambda s: self.env.update(worldSession="other"),
                                    lambda s: self.env["mods"].update(extra="1"),
                                    lambda s: (self.exchange/"requests"/"other.json").touch(),
                                    lambda s: put(next((self.exchange/"requests").glob("*.1A.json")), {}),
                                    lambda s: s["results"]["exit"].update(uuid="other"),
                                    lambda s: s.update(state="INDETERMINATE",verdict="BLOCKED"), timeout)):
            with self.subTest(case=i):
                self.prepare("post"+str(i))
                self.after = lambda s: mutate(s) if self.calls == 2 else None
                report = reuse.run(self.root)
                self.assertEqual(report["status"], "QUARANTINE", report)
                self.assertTrue(report["unresolved"].endswith(".2B"))
                self.assertNotIn("never-print", str(report))
                self.assertEqual(self.calls, 2)
                self.assertEqual(reuse.run(self.root)["reason"], "ALREADY_CLAIMED")
                self.assertEqual(self.calls, 2)
