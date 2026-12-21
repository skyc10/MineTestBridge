"""Queue-only batch tests. All receipts here are synthetic, never game evidence."""
import threading
from unittest.mock import patch

from mtb_test_support import QueueTest, complete, sample_status
from mtb import canonical, loads, preflight_batch, run_batch, scenario
from mtb.protocol import digest
from mtb_mcp.tools import call, check_arguments


def cases(run="trial"):
    read = dict(id="peek", op="world.get", at=[8, 80, 8])
    check = dict(id="verify", op="assert.equal", field="peek.block", expected="minecraft:air")
    return [
        dict(scenario=scenario("qa-session-01", run, "watch", [read]), expected="OBSERVED"),
        dict(scenario=scenario("qa-session-01", run, "again", [read, check]), after=["watch"], expected="PASS"),
    ]


class BatchTest(QueueTest):
    def setUp(self):
        super().setUp()
        self.status(instance="fixture", side="dedicated_server", world="MTB_Test", profile="forge")
        self.items = cases()
        self.submit = self.bridge.run

    def finish(self, scene, *, change=None, **options):
        receipt = self.submit(scene, **options)
        task = receipt["taskId"]
        (self.root / "inbox" / (task + ".ready")).unlink()
        results = {"peek": {"block":"minecraft:air"}}
        if scene["requestId"] == "again":
            results["verify"] = {"passed":True}
        log = complete(self.root, task, completed=len(results), results=results, actor="alice",
                       actorKind="server_actor", mode="real_ticks", assertions=len(results)-1,
                       verdict="PASS" if len(results) == 2 else "OBSERVED")
        (log/"environment.json").write_bytes((self.root/"status.json").read_bytes())
        if change:
            change(log)
        return receipt

    def test_preview_freezes_digest_without_io(self):
        plan = preflight_batch(self.bridge, self.items)
        self.assertEqual(digest(canonical(self.items)), plan["sha256"])
        self.assertEqual(3, plan["steps"])
        self.assertEqual(800, plan["limits"]["ticks"])
        self.assertEqual(["status.json"], [p.name for p in self.root.iterdir()])

    def test_expected_block_must_identify_incomplete_step(self):
        def edited(log):
            data = loads((log/"summary.json").read_bytes())
            data.update(verdict="BLOCKED",firstDifference=dict(code="UNLOADED",step="peek"))
            (log/"summary.json").write_bytes(canonical(data))
        self.items[0].update(expected="BLOCKED",code="UNLOADED")
        with patch.object(self.bridge,"run",side_effect=lambda s,**kw:self.finish(s,change=edited,**kw)):
            res = run_batch(self.bridge,self.items)
        self.assertEqual("INVALID_REPORT",res["reason"])
        self.assertIs(res["tasks"][1]["submitted"],False)

    def test_busy_or_late_foreign_marker_prevents_writes(self):
        self.submit(self.box)
        result = run_batch(self.bridge,self.items)
        self.assertEqual("BATCH_BUSY",result["reason"])
        self.assertTrue(all(not row["submitted"] for row in result["tasks"]))

    def test_bad_tail_never_submits_prefix(self):
        tail = self.items[1]["scenario"]
        for field, value, error in [
            ("worldSession","stale","STALE_SESSION"), ("runId","other","INVALID_BATCH"),
            ("requestId","WATCH","INVALID_BATCH"), ("requires",["unavailable"],"UNSUPPORTED"),
            ("actor",{"id":"charlie","kind":"server_actor"},"PERMISSION_DENIED"),
        ]:
            with self.subTest(field=field), patch.dict(tail,{field:value}):
                details = self.error(error,run_batch,self.bridge,self.items)
                self.assertEqual(details["caseIndex"],1)
        tail["steps"][0]["at"][1] = -1
        self.error("OUT_OF_BOUNDS",run_batch,self.bridge,self.items)
        self.assertFalse((self.root/"requests").exists())
        self.assertFalse((self.root/"batches").exists())

    def test_strict_dependencies_and_expectations(self):
        for bad in [{"expected":"PASS"},{"expected":"FAIL"},{"expected":"BLOCKED"},{"code":"ABC"},
                    {"after":["watch"]},{"after":["again"]},{"after":"watch"},{"debug":True}]:
            with self.subTest(bad=bad), patch.dict(self.items[0],bad):
                self.error("INVALID_BATCH",run_batch,self.bridge,self.items)
        self.items[1]["after"] *= 2
        self.error("INVALID_BATCH",run_batch,self.bridge,self.items)
        self.assertFalse((self.root/"requests").exists())

    def test_bounds_and_conflicting_orders(self):
        for invalid in [[], self.items * 17, [None]]:
            self.error("INVALID_BATCH",run_batch,self.bridge,invalid)
        for seconds in (True,0,-1,7201,float("nan")):
            self.error("INVALID_BATCH",run_batch,self.bridge,self.items,timeout=seconds)
        more = self.items + [dict(scenario=scenario("qa-session-01","trial","more",self.items[0]["scenario"]["steps"]),
                                  expected="OBSERVED")]
        for case in more:
            case["scenario"]["limits"]["seconds"] = 3600
        self.error("BUDGET_EXCEEDED",run_batch,self.bridge,more)
        self.submit(self.items[1]["scenario"])
        self.error("REQUEST_CONFLICT",run_batch,self.bridge,self.items)
        self.assertFalse((self.root/"requests/trial.watch.json").exists())

    def test_mcp_selects_exactly_one_mode(self):
        for args in [{},{"batch":self.items,"scenario":self.box},{"batch":self.items,"strictCapabilities":False},
                     {"batch":[]},{"scenario":self.box,"waitSeconds":61}]:
            with self.assertRaises(ValueError):
                check_arguments("mtb_run",args)
        with patch.object(self.bridge,"run",side_effect=self.finish):
            res = call(self.bridge,"mtb_run",{"batch":self.items,"waitSeconds":120})
        self.assertEqual("MATCHED",res["status"])
        self.assertTrue(res["matched"])
        self.assertNotIn("verdict",res)
        self.assertEqual(["OBSERVED","PASS"],[r["verdict"] for r in res["tasks"]])
        self.assertTrue(all(r["submitted"] for r in res["tasks"]))
        self.assertEqual(self.items,loads((self.root/"batches/trial.json").read_bytes()))
        self.assertEqual(res,loads((self.root/"batches/trial.result.json").read_bytes()))
        self.error("REQUEST_CONFLICT",run_batch,self.bridge,self.items)
        self.assertFalse(list((self.root/"batches").glob("*.lock")))

    def test_negative_is_not_promoted_and_must_match(self):
        def reject(log):
            data = loads((log/"summary.json").read_bytes())
            data.update(verdict="BLOCKED",completed=0,results={},firstDifference=dict(code="UNLOADED",step="peek",
                                                                                   xyz=[8,80,8]))
            (log/"summary.json").write_bytes(canonical(data))
        self.items[0].update(expected="BLOCKED",code="UNLOADED")
        with patch.object(self.bridge,"run",side_effect=lambda s, **kw: self.finish(
                s,change=reject if s["requestId"]=="watch" else None,**kw)):
            res = run_batch(self.bridge,self.items)
        self.assertEqual("MATCHED",res["status"])
        self.assertEqual("BLOCKED",res["tasks"][0]["verdict"])
        self.assertEqual([8,80,8],res["tasks"][0]["firstDifference"]["xyz"])

    def test_mismatch_and_followup_quarantine(self):
        self.items[0].update(expected="BLOCKED",code="UNLOADED")
        with patch.object(self.bridge,"run",side_effect=self.finish):
            res = run_batch(self.bridge,self.items)
        self.assertEqual("UNEXPECTED_RESULT",res["reason"])
        self.assertTrue(res["quarantined"])
        self.assertEqual("OBSERVED",res["tasks"][0]["verdict"])
        self.assertEqual("NOT_RUN",res["tasks"][1]["state"])
        self.assertFalse((self.root/"requests/trial.again.json").exists())
        self.error("BATCH_BUSY",run_batch,self.bridge,cases("new"))

    def test_other_session_cannot_continue(self):
        def turnover(log):
            self.status(instance="fixture",side="dedicated_server",world="MTB_Test",worldSession="other")
        with patch.object(self.bridge,"run",side_effect=lambda s,**kw:self.finish(s,change=turnover,**kw)):
            res = run_batch(self.bridge,self.items)
        self.assertEqual("STALE_SESSION",res["reason"])
        self.assertEqual("trial.again",res["stoppedAt"])
        self.assertIs(res["tasks"][1]["submitted"], False)

    def test_edited_environment_rejected(self):
        def edit(log):
            (log/"environment.json").write_bytes(canonical(sample_status(worldSession="other")))
        with patch.object(self.bridge,"run",side_effect=lambda s,**kw:self.finish(s,change=edit,**kw)):
            res = run_batch(self.bridge,self.items)
        self.assertEqual("INVALID_REPORT",res["reason"])
        self.assertEqual("trial.watch",res["unresolved"])
        self.assertEqual("UNVERIFIED",res["tasks"][0]["state"])
        self.assertNotIn("verdict",res["tasks"][0])

    def test_missing_assertion_cannot_pass(self):
        def edit(log):
            if log.name.endswith("again"):
                data = loads((log/"summary.json").read_bytes())
                data["results"]["verify"]["passed"] = False
                (log/"summary.json").write_bytes(canonical(data))
        with patch.object(self.bridge,"run",side_effect=lambda s,**kw:self.finish(s,change=edit,**kw)):
            res = run_batch(self.bridge,self.items)
        self.assertEqual("INVALID_REPORT",res["reason"])
        self.assertEqual("trial.again",res["unresolved"])
        self.assertNotIn("verdict",res["tasks"][1])

    def test_cancellation_prevents_followup(self):
        stop = threading.Event()
        with patch.object(self.bridge,"run",side_effect=lambda s,**kw:self.finish(s,change=lambda _:stop.set(),**kw)):
            res = call(self.bridge,"mtb_run",{"batch":self.items},cancelled=stop)
        self.assertEqual("CALL_CANCELLED",res["reason"])
        self.assertFalse((self.root/"requests/trial.again.json").exists())

    def test_uncertain_publication_and_timeout(self):
        with patch("mtb.store.Store.marker",side_effect=OSError("interrupted")):
            result = run_batch(self.bridge,self.items)
        self.assertEqual("IO_ERROR",result["reason"])
        self.assertIsNone(result["tasks"][0]["submitted"])
        self.assertEqual("trial.watch",result["unresolved"])
        self.assertFalse((self.root/"requests/trial.again.json").exists())

    def test_transport_timeout_is_not_game_failure(self):
        res = run_batch(self.bridge,self.items,timeout=.25)
        self.assertEqual("WAIT_TIMEOUT",res["reason"])
        self.assertEqual("PENDING",res["tasks"][0]["state"])
        self.assertNotIn("verdict",res["tasks"][0])
        self.assertFalse((self.root/"cancel").exists())
        self.assertFalse((self.root/"requests/trial.again.json").exists())
