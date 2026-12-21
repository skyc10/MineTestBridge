"""Offline lab receipts only. The synthetic version fingerprint is deliberately local to each test."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT / "tools"))
import audit_lab as audit
from mtb import canonical
from mtb.protocol import digest


def put(path, data):
    path.write_bytes(canonical(data))


class LabAuditTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.jar = f"MineTestBridge-{audit.VERSION}.jar"
        self.client = f"mtb_client-{audit.VERSION}.jar"
        self.target = {"commit":"c"*40, "jars":{self.jar:"a"*64, self.client:"b"*64}}
        self.case = json.loads((ROOT / "scenarios/box.json").read_bytes())
        self.case.update(runId="trial",requestId="box")
        self.task = "trial.box"
        self.lab = {"runId":"trial","profile":"forge","instance":"offline-example",
                    "worldSession":self.case["worldSession"],"adapters":{}, "serverStarted":True,
                    "planned":[{"taskId":self.task,"expected":"PASS","code":None}],
                    "checks":{"suite":False,"mcp":False,"gt":[]},
                    "matched":True,"serverExit":0,"clean":True,
                    "build":{"version":audit.VERSION,"sourceCommit":self.target["commit"],"sourceDirty":False},
                    "jarSha256":self.target["jars"][self.jar],
                    "artifacts":{self.jar:self.target["jars"][self.jar]}, "clientArtifacts":{}}
        self.env = {k:self.lab[k] for k in ("instance","profile","worldSession","adapters","build","jarSha256")}
        self.env.update(world="MTB_Test", side="dedicated_server", mode="real_ticks")
        summary = {k:self.case[k] for k in ("worldSession","protocol","runId","requestId")}
        summary.update(taskId=self.task,sha256=digest(canonical(self.case)),mode="real_ticks",state="FINISHED",
                       verdict="PASS",assertions=1,firstDifference=None,completed=len(self.case["steps"]),
                       results={s["id"]:{"passed":True} if s["op"]=="assert.equal" else {} for s in self.case["steps"]})
        self.summary = summary
        self.lab["tasks"] = [{**{k:summary[k] for k in ("taskId","worldSession","state","verdict","sha256","assertions")},
                              "matched":True}]
        self.batch = self.root / "group/one/supervisor/lab-trial"
        self.batch.mkdir(parents=True)
        self.run = self.root / "group/one/mtb/runs" / self.task
        self.run.mkdir(parents=True)
        self.save()

    def save(self):
        put(self.batch / "lab.json", self.lab)
        for key, data in (("scenario", self.case), ("environment",self.env), ("summary",self.summary)):
            put(self.run / (key+".json"),data)

    def collect(self, *expected):
        return audit.collect(self.root, self.target, list(expected or ["trial"]))

    def never_started(self, code):
        for key in ("worldSession", "adapters", "build", "jarSha256", "serverExit", "clean"):
            self.lab.pop(key, None)
        self.lab.update(serverStarted=False, tasks=[], matched=False, blocked=code, error="diagnostic omitted")

    def launcher(self):
        self.lab.update(launchId="0f233520-5482-43de-849c-63286be49cbb", launcherStarted=True, launcherExit=0,
                        portCheck={"host":"127.0.0.1","port":25741,"status":"AVAILABLE","attempts":2,
                                   "waitMs":1000,"waitSeconds":75})

    def ref(self, name, *, fixture="box", diff=None):
        """Create a separate synthetic on-disk task, bound to this test's world and build."""
        run, request = name.split(".")
        scene = json.loads((ROOT / "scenarios" / (fixture+".json")).read_bytes())
        scene.update(runId=run, requestId=request, worldSession=self.env["worldSession"])
        results, count = {}, 0
        for step in scene["steps"]:
            if diff and step["id"] == diff["step"]:
                break
            test = step["op"] in audit.ASSERTIONS
            results[step["id"]] = {"passed":True} if test else {}
            count += int(test)
        summary = {**self.summary, "runId":run, "requestId":request, "taskId":name,
                   "sha256":digest(canonical(scene)), "results":results, "completed":len(results),
                   "assertions":count, "firstDifference":diff,
                   "verdict":"BLOCKED" if diff else ("PASS" if count else "OBSERVED")}
        dest = self.run.parent / name
        dest.mkdir()
        for key, data in (("scenario", scene), ("environment",self.env), ("summary",summary)):
            put(dest / (key+".json"),data)
        return {**{k:summary[k] for k in ("taskId","worldSession","state","verdict","sha256",
                                          "assertions","firstDifference")}, "matched":not diff}

    def test_phase_timing_review_preserves_task_receipts(self):
        self.lab["phaseMs"] = {"preflight": 10, "startup": 50, "cases": 20, "cleanup": 7}
        self.save()
        row, = self.collect()["labs"]
        self.assertEqual(row["phaseMs"], self.lab["phaseMs"])
        self.assertEqual(row["state"], "CONSISTENT")
        for key, value in (("unexpected", 1), ("startup", False), ("cleanup", -1)):
            self.lab["phaseMs"][key] = value
            self.save()
            row, = self.collect()["labs"]
            self.assertNotIn("phaseMs", row)
            self.assertEqual(row["state"], "REVIEW")
            self.assertEqual(row["issues"], ["TIMING_EVIDENCE"])
            self.assertEqual(row["tasks"][0]["verdict"], "PASS")
            del self.lab["phaseMs"][key]

    def test_receipt_consistency_is_not_gameplay_acceptance(self):
        data = self.collect()
        self.assertEqual("CONSISTENT", data["status"])
        self.assertEqual("lab_receipts_only", data["scope"])
        self.assertEqual({"PASS":1}, data["counts"])
        text = audit.markdown(data)
        self.assertIn(self.task, text)
        self.assertNotIn(str(self.root), text)

    def test_missing_and_never_started(self):
        self.never_started("MEMORY_SHORTFALL")
        self.save()
        data = self.collect("trial","other")
        self.assertEqual("REVIEW",data["status"])
        self.assertEqual(["NOT_STARTED","NOT_RUN"], [r["state"] for r in data["labs"]])
        self.assertEqual([self.task], data["labs"][0]["missing"])
        self.assertEqual("MEMORY_SHORTFALL",data["labs"][0]["blocked"])

    def test_false_server_started_must_not_hide_post_launch_evidence(self):
        old = self.lab.copy()
        self.never_started("MEMORY_UNKNOWN")
        for field in ("worldSession","adapters","build","jarSha256","serverExit","clean","matched","tasks"):
            put(self.batch/"lab.json", {**self.lab, field:old[field]})
            row = self.collect()["labs"][0]
            self.assertEqual("REVIEW", row["state"], field)
            self.assertIn("LAUNCH_EVIDENCE", row["issues"], field)
        for field, value in (("clientExit",0), ("peerExit",1), ("clean",False), ("session",{}),
                             ("launcherExit",0), ("serverStarted",0), ("serverStarted",None), ("gt",["discover"]),
                             ("suite",True), ("mcp","PASS"), ("memory",{"maxRss":{"server":40}})):
            put(self.batch/"lab.json", {**self.lab, field:value})
            self.assertEqual("REVIEW", self.collect()["labs"][0]["state"], field)
        self.save()
        put(self.batch/"suite.json", {"matched":False})
        self.assertIn("LAUNCH_EVIDENCE", self.collect()["labs"][0]["issues"])

    def test_jar_refusal_is_before_start_and_commit_cannot_drift(self):
        self.launcher()
        pin = {"release": True, "expectedVersion": audit.VERSION, "sourceCommit": self.target["commit"],
               "status": "READY"}
        self.lab["jarPreflight"] = pin
        self.save()
        self.assertEqual("CONSISTENT", self.collect()["status"])
        pin["sourceCommit"] = "e" * 40
        self.save()
        self.assertIn("RELEASE_MISMATCH", self.collect()["labs"][0]["issues"])
        self.never_started("MTB_JAR_MISMATCH")
        self.lab.update(launcherStarted=False)
        self.lab.pop("launcherExit")
        pin.update(status="BLOCKED", code="MTB_JAR_MISMATCH")
        self.save()
        self.assertIn("LAUNCH_EVIDENCE", self.collect()["labs"][0]["issues"])
        self.lab.pop("portCheck")
        self.save()
        self.assertEqual("NOT_STARTED", self.collect()["labs"][0]["state"])

    def test_started_launcher_and_jvm_need_separate_receipts(self):
        self.launcher()
        self.save()
        self.assertEqual("CONSISTENT", self.collect()["status"])
        for field, value in (("launcherStarted",False), ("launcherExit",False), ("launcherExit",1),
                             ("launchId","invalid"), ("serverExit",False), ("blocked","PORT_BUSY"),
                             ("portCheck",{**self.lab["portCheck"],"host":"0.0.0.0"}),
                             ("portCheck",{**self.lab["portCheck"],"attempts":200}), ("portRecheck",{})):
            put(self.batch/"lab.json", {**self.lab, field:value})
            self.assertEqual("REVIEW", self.collect()["status"], field)
        put(self.batch/"lab.json", {k:v for k,v in self.lab.items() if k != "launcherExit"})
        self.assertIn("PROCESS_EVIDENCE", self.collect()["labs"][0]["issues"])

    def test_busy_port_before_launcher_or_on_child_recheck(self):
        self.never_started("PORT_BUSY")
        self.launcher()
        self.lab.update(launcherExit=75, portRecheck={"status":"BLOCKED","waitSeconds":0,"code":"PORT_BUSY"},
                        memory={"samples":1,"maxRss":{}})
        self.save()
        data = self.collect()
        row = data["labs"][0]
        self.assertEqual("NOT_STARTED", row["state"])
        self.assertTrue(row["launcherStarted"])
        self.assertFalse(row["serverStarted"])
        self.assertEqual(row["portRecheck"], self.lab["portRecheck"])
        for value in ("PORT_BUSY","portCheck","portRecheck","port=25741","是 / 75","attempts=2","waitMs=1000"):
            self.assertIn(value, audit.markdown(data))
        for edit in ({"launcherExit":0}, {"launcherExit":76}, {"launcherStarted":False}, {"portRecheck":None}):
            put(self.batch/"lab.json", {**self.lab, **edit})
            self.assertIn("LAUNCH_EVIDENCE", self.collect()["labs"][0]["issues"])
        for field in ("portRecheck","launcherExit","memory"):
            del self.lab[field]
        self.lab["launcherStarted"] = False
        self.lab["portCheck"].update(status="BLOCKED", attempts=76, waitMs=75000, errno=98, code="PORT_BUSY")
        self.save()
        result = self.collect()
        self.assertEqual("NOT_STARTED", result["labs"][0]["state"])
        self.assertIn("errno=98", audit.markdown(result))
        self.lab["blocked"] = "PORT_BIND_FAILED"
        self.save()
        self.assertIn("LAUNCH_EVIDENCE", self.collect()["labs"][0]["issues"])

    def test_preflight_refusal_precedes_any_port_check_and_hides_raw_messages(self):
        self.never_started("MCP_CLIENT_UNAVAILABLE")
        self.lab["checks"].update(mcp=True,suite=True)
        self.lab.update(launchId="0f233520-5482-43de-849c-63286be49cbb",launcherStarted=False,
                        error="private | ERROR\n# title", mcpPreflight={"installed":True,"status":"BLOCKED",
                        "expectedVersion":audit.VERSION,"code":"MCP_CLIENT_UNAVAILABLE","stderr":"private detail"})
        self.save()
        result = self.collect()
        self.assertEqual("NOT_STARTED", result["labs"][0]["state"])
        text = audit.markdown(result)
        self.assertIn("mcpPreflight", text)
        self.assertIn("MCP_CLIENT_UNAVAILABLE", text)
        self.assertNotIn("private", text)
        for change in ({"checks":{**self.lab["checks"],"mcp":False}}, {"portCheck":{}},
                       {"mcpPreflight":{**self.lab["mcpPreflight"],"status":"READY"}},
                       {"blocked":"MEMORY_SHORTFALL"}):
            put(self.batch/"lab.json", {**self.lab, **change})
            self.assertIn("LAUNCH_EVIDENCE", self.collect()["labs"][0]["issues"])

    def test_successful_preflight_must_match_mcp_receipt(self):
        self.launcher()
        self.lab["checks"]["mcp"] = True
        self.lab["mcp"] = "PASS"
        self.lab["mcpPreflight"] = {"status":"READY","installed":True,"expectedVersion":audit.VERSION,
                                    "sdkVersion":"1.30.1","warning":"MCP_SDK_NOT_REFERENCE",
                                    "referenceVersion":audit.REFERENCE_MCP, "bridgeVersion":audit.VERSION,
                                    "packageVersion":audit.VERSION,"serverVersion":audit.VERSION}
        self.save()
        mcp = {"verdict":"PASS","bridgeVersion":audit.VERSION,"sdkVersion":"1.30.1","installed":True,
               "environment":self.env,"scenario":self.lab["tasks"][0],"calls":[]}
        put(self.batch/"mcp.json", mcp)
        data = self.collect()
        self.assertEqual("CONSISTENT", data["status"])
        self.assertIn("MCP_SDK_NOT_REFERENCE", audit.markdown(data))
        put(self.batch/"mcp.json", {**mcp, "installed":False})
        self.assertEqual(["mcp"], self.collect()["labs"][0]["missingChecks"])
        put(self.batch/"mcp.json", mcp)
        self.lab["mcpPreflight"]["serverVersion"] = "99.9.9"
        self.save()
        self.assertIn("LAUNCH_EVIDENCE", self.collect()["labs"][0]["issues"])

    def test_preserve_expected_failure(self):
        self.summary.update(verdict="FAIL",assertions=0,firstDifference={"code":"ASSERTION_FAILED","xyz":[8,80,8]})
        self.lab["planned"][0].update(expected="FAIL",code="ASSERTION_FAILED")
        self.lab["tasks"][0].update(verdict="FAIL",assertions=0)
        self.save()
        data = self.collect()
        self.assertEqual("CONSISTENT",data["status"])
        self.assertEqual({"FAIL":1},data["counts"])
        item = data["labs"][0]["tasks"][0]
        self.assertEqual("FAIL", item["expected"])
        self.assertIs(item["matched"], True)
        self.assertIn("[8, 80, 8]",audit.markdown(data))
        self.lab["tasks"][0]["expected"] = "PASS"
        self.save()
        contradictory = self.collect()["labs"][0]
        self.assertIn("EXPECTATION_MISMATCH:" + self.task, contradictory["issues"])
        self.assertNotIn("matched", contradictory["tasks"][0])
        self.lab["tasks"][0]["expected"] = "FAIL"
        self.lab["planned"][0]["code"] = "OTHER"
        self.save()
        self.assertEqual("REVIEW", self.collect()["status"])
        self.assertIs(self.collect()["labs"][0]["tasks"][0]["matched"], False)

    def test_receipt_must_keep_original_failure_step_and_xyz(self):
        diff = {"step":"check","code":"ASSERTION_FAILED","xyz":[8,80,8]}
        self.summary.update(verdict="FAIL", firstDifference=diff)
        self.lab["planned"][0].update(expected="FAIL",code="ASSERTION_FAILED")
        self.lab["tasks"][0].update(verdict="FAIL", firstDifference=dict(diff))
        self.save()
        self.assertEqual("CONSISTENT", self.collect()["status"])
        for key, wrong in (("step","other"), ("xyz",[8,80,9]), ("code","NO_CHANGE")):
            self.lab["tasks"][0]["firstDifference"] = {**diff, key:wrong}
            self.save()
            self.assertIn("RECEIPT_MISMATCH:" + self.task, self.collect()["labs"][0]["issues"])
            self.assertIs(self.collect()["labs"][0]["tasks"][0]["matched"], False)

    def test_mcp_pages_are_deduplicated_but_verdict_must_match(self):
        self.lab["checks"]["mcp"] = True
        self.lab["mcp"] = "PASS"
        self.save()
        receipt = {"verdict":"PASS","bridgeVersion":audit.VERSION,
                   "environment":self.env,"scenario":self.lab["tasks"][0],
                   "calls":[{"taskId":None}, {"taskId":self.task, "verdict":None},
                            {"taskId":self.task, "verdict":"PASS"}]}
        put(self.batch/"mcp.json",receipt)
        result = self.collect()
        self.assertEqual("CONSISTENT",result["status"])
        self.assertEqual({"PASS":1}, result["counts"])
        receipt["calls"][-1]["verdict"] = "OBSERVED"
        put(self.batch/"mcp.json",receipt)
        self.assertIn("RECEIPT_MISMATCH:" + self.task, self.collect()["labs"][0]["issues"])

    def test_completed_suite_survives_missing_mcp_and_partial_suite_keeps_its_prefix(self):
        suite = {k:self.lab[k] for k in ("matched","worldSession","jarSha256","adapters")}
        suite["cases"] = self.lab["tasks"]
        suite["guards"] = [self.ref("trial-guards.other")]
        self.lab["checks"].update(suite=True,mcp=True)
        self.lab.update(tasks=[], planned=[], matched=False, suite=True)
        self.save()
        put(self.batch/"suite.json", suite)
        data = self.collect()
        self.assertEqual("REVIEW", data["status"])
        self.assertEqual([self.task,"trial-guards.other"], [item["taskId"] for item in data["labs"][0]["tasks"]])
        self.assertEqual(["mcp"], data["labs"][0]["missingChecks"])
        self.assertEqual({"PASS":2}, data["counts"])
        self.assertIn("trial-guards.other", audit.markdown(data))
        del self.lab["suite"]
        self.save()
        put(self.batch/"suite.json", {**suite,"matched":False,"guards":[{},*suite["guards"]]})
        data = self.collect()
        self.assertEqual(["suite","mcp"], data["labs"][0]["missingChecks"])
        self.assertEqual({"PASS":2}, data["counts"])
        put(self.batch/"suite.json", {**suite,"worldSession":"different"})
        self.assertEqual({}, self.collect()["counts"])

    def test_mcp_prefix_deduplicated_even_with_invalid_suite(self):
        self.lab["checks"].update(suite=True,mcp=True)
        self.lab.update(matched=False, tasks=[], planned=[])
        self.save()
        put(self.batch/"suite.json", {"matched":False})
        primary = self.ref("trial-mcp.primary")
        observed = self.ref("trial-mcp.read",fixture="gt/discovery")
        audit_data = {"verdict":"BLOCKED","bridgeVersion":audit.VERSION,"environment":self.env,"scenario":primary,
                      "calls":[{"taskId":None}, primary, {"taskId":"../invalid"}, observed, observed]}
        put(self.batch/"mcp.json", audit_data)
        data = self.collect()
        self.assertEqual("REVIEW", data["status"])
        self.assertEqual(["suite","mcp"], data["labs"][0]["missingChecks"])
        self.assertEqual({"PASS":1,"OBSERVED":1}, data["counts"])
        self.assertNotIn("../invalid", audit.markdown(data))

    def test_gt_completed_prefix_only_no_inferred_group_ids(self):
        self.lab["checks"].update(gt=["discover","fixtures","reload","ports"])
        self.lab.update(gt=["discover","fixtures"], gtRuns={"discover":"group","fixtures":"group"},
                        matched=False, tasks=[], planned=[])
        self.save()
        self.ref("group.discovery", fixture="gt/discovery")
        self.ref("group.fixtures", fixture="gt/fixtures")
        for request, xyz, code in (("occupied",[104,120,104],"GT_OCCUPIED"),
                                   ("forbidden",[108,120,108],"INVALID_ARGUMENT")):
            self.ref("group."+request, fixture="gt/"+request, diff={"code":code,"step":"deny","xyz":xyz})
        self.ref("group.reload", fixture="gt/reload")  # Not referenced by lab.py, never guess from the previous group.
        data = self.collect()
        self.assertEqual({"OBSERVED":1,"PASS":1,"BLOCKED":2}, data["counts"])
        self.assertEqual(["gt:reload","gt:ports"], data["labs"][0]["missingChecks"])
        text = audit.markdown(data)
        for name in ("group.discovery","group.fixtures","group.occupied","group.forbidden","gt:reload","gt:ports"):
            self.assertIn(name, text)
        self.assertNotIn("group.reload", text)
        del self.lab["gtRuns"]["discover"]
        self.save()
        row = self.collect()["labs"][0]
        self.assertIn("GT_PHASE_MISMATCH", row["issues"])
        self.assertEqual(["gt:discover","gt:reload","gt:ports"], row["missingChecks"])
        self.assertEqual(["group.fixtures","group.occupied","group.forbidden"], [r["taskId"] for r in row["tasks"]])

    def test_frame_overlap_interruption_has_ordered_unreached_suffix(self):
        suffix = ["trial.reject-multiview","trial.parallel-empty","trial.parallel-race"]
        self.lab.update(matched=False, error="do not publish raw diagnostic")
        self.lab["planned"] += [{"taskId":"trial.parallel","expected":"PASS","code":None},
                                {"taskId":suffix[0],"expected":"BLOCKED","code":"CAPTURE_PRIVATE"},
                                {"taskId":suffix[1],"expected":"BLOCKED","code":"STACK_MISMATCH"},
                                {"taskId":suffix[2],"expected":"PASS","code":None}]
        diff = {"step":"sample","code":"NO_FRAME_OVERLAP","message":"private frame diagnostics"}
        self.lab["tasks"].append(self.ref("trial.parallel", fixture="client/parallel", diff=diff))
        self.save()
        data = self.collect()
        row = data["labs"][0]
        self.assertEqual(("REVIEW", suffix, suffix), (row["state"],row["missing"],row["notReached"]))
        self.assertEqual({"PASS":1,"BLOCKED":1}, data["counts"])
        text = audit.markdown(data)
        self.assertIn("trial.parallel | FINISHED | BLOCKED | 0 | sample | NO_FRAME_OVERLAP", text)
        self.assertIn("、".join(suffix), text)
        self.assertNotIn("CLIENT_DESYNC", text)
        self.assertNotIn("diagnostic", text)
        # A conflicting receipt or an interrupted wait does not establish where execution stopped.
        self.lab["tasks"][-1]["firstDifference"]["step"] = "other"
        self.save()
        self.assertEqual([], self.collect()["labs"][0]["notReached"])
        self.lab["tasks"].pop()
        self.save()
        row = self.collect()["labs"][0]
        self.assertEqual(["trial.parallel", *suffix], row["missing"])
        self.assertEqual([], row["notReached"])

    def test_race_desync_is_an_executed_failure_with_step_and_coordinates(self):
        diff = {"step":"dual","code":"CLIENT_DESYNC","xyz":[360,96,344],"participant":"viewer2"}
        self.lab["planned"] += [{"taskId":"trial."+name,"expected":"PASS","code":None}
                                for name in ("parallel","parallel-race")]
        self.lab["tasks"].extend([self.ref("trial.parallel", fixture="client/parallel"),
                                  self.ref("trial.parallel-race", fixture="client/parallel-race", diff=diff)])
        self.lab["matched"] = False
        self.save()
        data = self.collect()
        row = data["labs"][0]
        self.assertEqual(("REVIEW",[],[]), (row["state"], row["missing"], row["notReached"]))
        self.assertEqual({"PASS":2,"BLOCKED":1}, data["counts"])
        self.assertIn("UNEXPECTED_RESULT:trial.parallel-race", row["issues"])
        text = audit.markdown(data)
        self.assertIn("trial.parallel-race | FINISHED | BLOCKED | 1 | dual | CLIENT_DESYNC | [360, 96, 344]", text)
        self.assertNotIn("NO_FRAME_OVERLAP", text)
        self.assertNotIn("viewer2", text)

    def test_markdown_rejects_untrusted_diagnostic_payloads(self):
        self.launcher()
        hostile = "private | [path](local)\n# title"
        self.lab.update(blocked=hostile, error=hostile, portRecheck={"status":hostile,"code":hostile},
                        mcpPreflight={"sdkVersion":hostile,"secret":hostile,"installed":hostile})
        self.lab["portCheck"].update(host=hostile, port=hostile, errno=hostile)
        self.lab["checks"]["gt"] = [hostile]
        diff = {"code":hostile, "step":hostile, "xyz":[1,hostile,2]}
        self.summary.update(verdict="FAIL", firstDifference=diff)
        self.lab["tasks"][0].update(verdict="FAIL", firstDifference=diff)
        self.save()
        data = self.collect()
        self.assertEqual("REVIEW", data["status"])
        text = audit.markdown(data)
        for token in ("private","[path]","# title","secret"):
            self.assertNotIn(token, text)

    def test_reject_changed_or_incomplete_artifacts(self):
        for field, value in [("serverExit",1),("clean",False),("clientForced",True),
                             ("worldSession","other"),("jarSha256","d"*64),("tasks",[])]:
            old = self.lab[field] if field in self.lab else None
            self.lab[field] = value
            self.save()
            self.assertEqual("REVIEW", self.collect()["status"], field)
            self.lab[field] = old
        self.lab["build"]["sourceDirty"] = True
        self.save()
        self.assertIn("RELEASE_MISMATCH", self.collect()["labs"][0]["issues"])

    def test_client_digest_must_match(self):
        self.lab.update(clientLogin={"viewer":{}}, clientExit=0, clientArtifacts={"viewer":{self.client:"e"*64}})
        self.lab["artifacts"][self.client] = self.target["jars"][self.client]
        self.save()
        self.assertIn("CLIENT_JAR_MISMATCH", self.collect()["labs"][0]["issues"])
        self.lab["clientArtifacts"]["viewer"][self.client] = self.target["jars"][self.client]
        self.save()
        self.assertEqual("CONSISTENT",self.collect()["status"])

    def test_tampering_and_missing_auxiliary_records(self):
        self.summary["results"]["check"] = {"passed":False}
        self.save()
        self.assertEqual({"UNVERIFIED":1}, self.collect()["counts"])
        self.summary["results"]["check"] = {"passed":True}
        self.lab["checks"]["mcp"] = True
        self.save()
        self.assertIn("MISSING_AUXILIARY_CHECK",self.collect()["labs"][0]["issues"])
        self.lab["checks"]["mcp"] = False
        self.case["steps"][0]["count"] = 2
        self.save()
        self.assertEqual({"UNVERIFIED":1}, self.collect()["counts"])

    def test_refuse_duplicate_world_and_missing_suite_job(self):
        self.lab["checks"]["suite"] = self.lab["suite"] = True
        self.save()
        suite = {k:self.lab[k] for k in ("matched","worldSession","jarSha256","adapters")}
        suite["cases"] = [{"taskId":"trial.missing"}]
        put(self.batch/"suite.json", suite)
        self.assertIn("TASK_EVIDENCE:trial.missing",self.collect()["labs"][0]["issues"])
        shutil.copytree(self.root/"group/one", self.root/"second")
        labs = self.collect()["labs"]
        self.assertEqual(2,len(labs))
        self.assertTrue(all("DUPLICATE_BATCH_OR_SESSION" in row["issues"] for row in labs))

    def test_window_summary_must_prove_resume(self):
        self.target["jars"]["mtb_time-"+audit.VERSION+".jar"]="e"*64
        self.lab["artifacts"]["mtb_time-"+audit.VERSION+".jar"]="e"*64
        self.lab["timeControl"]=True
        self.lab["adapters"]["time"]=audit.VERSION
        self.case["requires"]=["time.window"]
        self.case["steps"]=[dict(op="time.window",id="pause",ticks=1,rate=1,holdMs=80)]
        self.summary.update(sha256=digest(canonical(self.case)),mode="controlled_ticks",assertions=0,
                            verdict="OBSERVED",completed=1,results={"pause":dict(mode="controlled_ticks",
                            resumed=True,requestedRate=1,holdMs=80,ticks=1,grants=1,worldDelta=1,
                            stopReason="LIMIT",startTick=5,endTick=6,resumeTick=7,elapsedNs=120000000,
                            firstIntervalNs=120000000)})
        self.lab["tasks"][0].update(verdict="OBSERVED",sha256=self.summary["sha256"],assertions=0)
        self.lab["planned"][0]["expected"]="OBSERVED"
        self.save()
        self.assertEqual("CONSISTENT",self.collect()["status"])
        for field, altered in (("resumed",False),("grants",2),("resumeTick",6),("firstIntervalNs",1)):
            original=self.summary["results"]["pause"][field]
            self.summary["results"]["pause"][field]=altered
            self.save()
            self.assertNotEqual("CONSISTENT",self.collect()["status"])
            self.summary["results"]["pause"][field]=original
        self.summary["mode"]="real_ticks"
        self.save()
        self.assertNotEqual("CONSISTENT",self.collect()["status"])

    def test_release_input_requires_all_module_hashes(self):
        proof = self.root / "RELEASE.json"
        packages = {f"dist/{name}-{audit.VERSION}.jar":"a"*64 for name,_ in audit.MODS.values()}
        data = {"project":"MineTestBridge","version":audit.VERSION,"protocol":"1.0",
                "sourceCommit":self.target["commit"],"artifacts":packages}
        put(proof,data)
        self.assertEqual(len(audit.MODS),len(audit.release_info(proof)["jars"]))
        time_jar = "dist/mtb_time-" + audit.VERSION + ".jar"
        saved = packages.pop(time_jar)
        put(proof,data)
        with self.assertRaises(ValueError):
            audit.release_info(proof)
        packages[time_jar] = saved
        packages["dist/"+self.jar] = "not-a-digest"
        put(proof,data)
        with self.assertRaises(ValueError):
            audit.release_info(proof)


if __name__ == "__main__":
    unittest.main()
