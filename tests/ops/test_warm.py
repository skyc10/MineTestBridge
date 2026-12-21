"""Exercise the actual SDK queue against synthetic, local receipts only."""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import warm
from mtb import Bridge, canonical, loads
from mtb.protocol import digest


def put(path, data):
    path.write_bytes(canonical(data))


def fixture(root):
    for folder in ("supervisor", warm.WORLD, "mtb/requests", "mtb/runs", "mtb/cancel", "mtb/inbox"):
        (root / folder).mkdir(parents=True)
    identity = str(uuid.uuid4())
    for folder in (root, root / warm.WORLD):
        (folder / ".mtb-isolated").write_text(identity, encoding="ascii")
    (root / "supervisor/owner.lock").write_text("1")
    put(root / "supervisor/process.json", dict(instance=identity, startMs=1))
    (root / "server.properties").write_text("server-ip=127.0.0.1\nlevel-name=MTB_Test\nserver-port=25741\n"
                                           "enable-query=false\nenable-rcon=false\nwhite-list=true\n")
    (root / "eula.txt").write_text("eula=true\n")
    policy = dict(instance=identity, profile="forge", port=25741, writes=False, packSha256="b"*64,
                  actors=[dict(id="observer", kinds=["server_actor"], write=False)], writable=[],
                  bounds=dict(min=[0, 0, 0], max=[20, 20, 20]),
                  limits=dict(ticks=200, seconds=15, maxBlocks=1, maxChunks=1))
    put(root / "mtb/policy.json", policy)
    return dict(policy, worldSession=str(uuid.uuid4()), protocol="1.0", world=warm.WORLD,
                mode="real_ticks", side="dedicated_server", serverOnly=True,
                capabilities=["discover"], jarSha256="c"*64, mods={"never-print": "1.0"})


class WarmTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.after = lambda summary: None
        self.calls = 0
        self.original_wait = Bridge.wait
        fake = patch.object(Bridge, "wait", lambda b, t, timeout=60: self.receive(b, t, timeout))
        fake.start()
        self.addCleanup(fake.stop)

    def prepare(self, name):
        self.root = self.base / name
        self.env = fixture(self.root)
        self.status()

    def status(self):
        put(self.root / "mtb/status.json", dict(self.env, tick=self.calls*10+10, state="READY",
                                                 currentTask=None, heartbeatMs=int(time.time()*1000)))

    def receive(self, bridge, task, timeout):
        if not timeout:
            return self.original_wait(bridge, task, timeout=0)
        self.calls += 1
        root = self.root / "mtb"
        marker = root / "inbox" / (task + ".ready")
        marker.unlink()
        folder = root / "runs" / task
        folder.mkdir()
        raw = (root / "requests" / (task + ".json")).read_bytes()
        (folder / "scenario.json").write_bytes(raw)
        put(folder / "environment.json", self.env)
        scene = loads(raw)
        run, request = task.split(".")
        step, = scene["steps"]
        tick = self.calls * 10
        item = {"key": "world.get"} if step["kind"] == "fields" else {"key": "never-print", "version": "1"}
        page = dict(source="server_registry", kind=step["kind"], namespace=step.get("namespace", ""),
                    tick=tick+2, items=[item], offset=0, limit=8, total=1, inspected=1, unavailable=0)
        summary = dict(runId=run, requestId=request, taskId=task, worldSession=scene["worldSession"],
                       sha256=digest(raw), state="FINISHED", verdict="OBSERVED", actor="observer",
                       actorKind="server_actor", protocol="1.0", mode="real_ticks", startedMs=1, elapsedMs=50,
                       startedTick=tick, endedTick=tick+3, usage=dict(blocks=0, chunks=0),
                       assertions=0, completed=1, results={"page": page})
        self.after(summary)
        events = []
        for i, (kind, data) in enumerate((("RECEIVED", {"sha256": digest(raw)}), ("INTENT", {"mode": "observe"}),
                                          ("CONFIRMED", page), ("FINISHED", {"verdict": "OBSERVED"}))):
            event = dict(seq=i+1, tick=tick+i, timeMs=i+2, type=kind, data=data, actor="observer",
                         actorKind="server_actor", runId=run, requestId=request)
            if i in (1, 2):
                event.update(step="page", op="discover")
            events.append(canonical(event) + b"\n")
        (folder / "events.jsonl").write_bytes(b"".join(events))
        put(folder / "summary.json", summary)
        self.status()
        return self.original_wait(bridge, task, timeout=0)

    def batch(self, plan):
        self.prepare(plan)
        return warm.run(self.root, plan)

    def test_orders_and_independent_controls(self):
        reports = list(map(self.batch, warm.PLANS))
        self.assertEqual(self.calls, 8, reports)
        self.assertEqual(warm.compare(reports)["status"], "MATCH")
        self.assertEqual("".join(row["query"] for row in reports[0]["rows"]), "ABBAAB")
        self.assertNotIn("never-print", str(reports))
        self.assertNotIn(self.env["instance"], str(reports))
        self.assertNotIn(self.env["worldSession"], str(reports))
        with self.assertRaises(FileExistsError):
            warm.run(self.root, "warm")
        with self.assertRaises(ValueError):
            warm.compare([reports[0], reports[1], reports[1]])
        reports[1]["rows"][0]["resultSha256"] = "d"*64
        with self.assertRaises(ValueError):
            warm.compare(reports)
        del reports[1]["seal"]
        reports[1]["seal"] = warm.fingerprint(reports[1])
        self.assertEqual(warm.compare(reports)["changedQueries"], ["A"])

    def test_rejects_scenes_outside_exact_queries(self):
        scene = warm.query("session", "sample", 1, "A")
        for op in ("world.load", "world.get", "player.state", "inventory.read", "world.set", "observe.clock"):
            with self.assertRaisesRegex(ValueError, "UNSAFE_SCENARIO"):
                warm.submit(None, scene, "sample", 1, "A", dict(scene, steps=[{"op": op}]))
        for malformed in (dict(scene, actor={"id": "alice", "kind": "server_actor"}),
                          dict(scene, steps=[dict(scene["steps"][0], kind="recipes")]),
                          dict(scene, steps=[dict(scene["steps"][0], load=True)])):
            with self.assertRaisesRegex(ValueError, "UNSAFE_SCENARIO"):
                warm.submit(None, scene, "sample", 1, "A", malformed)

    def test_queue_and_write_policy(self):
        for folder in ("runs", "requests", "inbox", "cancel"):
            self.prepare(folder)
            (self.root / "mtb" / folder / "foreign").touch()
            self.assertEqual(warm.run(self.root, "warm")["reason"], "QUEUE_NOT_EXCLUSIVE")
        self.prepare("enabled")
        self.env["writes"] = True
        self.status()
        self.assertEqual(warm.run(self.root, "warm")["status"], "QUARANTINE")
        self.assertEqual(self.calls, 0)

    def test_stops_on_uncertainty_or_leak(self):
        def timeout(summary):
            raise TimeoutError("never-print")

        for i, change in enumerate((lambda s: s.update(state="INDETERMINATE"),
                                    lambda s: s.update(actor="alice"),
                                    lambda s: s["usage"].update(chunks=1),
                                    lambda s: self.env.update(worldSession="new-session"),
                                    lambda s: self.env["actors"][0].update(write=True),
                                    lambda s: s.update(sha256="0"*64), timeout)):
            self.prepare(str(i))
            self.after = change
            report = warm.run(self.root, "warm")
            self.assertEqual(report["status"], "QUARANTINE")
            self.assertIn("unresolved", report)
            self.assertNotIn("never-print", str(report))
            self.assertEqual(self.calls, i+1)

    def test_result_change_ends_batch(self):
        def change(summary):
            if self.calls == 3:
                summary["results"]["page"]["items"][0]["key"] = "world.other"
        self.after = change
        report = self.batch("warm")
        self.assertEqual(report["reason"], "RESULT_CHANGED")
        self.assertEqual(self.calls, 3)
