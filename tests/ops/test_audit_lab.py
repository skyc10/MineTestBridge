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

    def test_receipt_consistency_is_not_gameplay_acceptance(self):
        data = self.collect()
        self.assertEqual("CONSISTENT", data["status"])
        self.assertEqual("lab_receipts_only", data["scope"])
        self.assertEqual({"PASS":1}, data["counts"])
        text = audit.markdown(data)
        self.assertIn(self.task, text)
        self.assertNotIn(str(self.root), text)

    def test_missing_and_never_started(self):
        self.lab.update(serverStarted=False, tasks=[], matched=False, blocked="MEMORY_SHORTFALL")
        self.save()
        data = self.collect("trial","other")
        self.assertEqual("REVIEW",data["status"])
        self.assertEqual(["NOT_STARTED","NOT_RUN"], [r["state"] for r in data["labs"]])
        self.assertEqual([self.task], data["labs"][0]["missing"])
        self.assertEqual("MEMORY_SHORTFALL",data["labs"][0]["blocked"])

    def test_preserve_expected_failure(self):
        self.summary.update(verdict="FAIL",assertions=0,firstDifference={"code":"ASSERTION_FAILED","xyz":[8,80,8]})
        self.lab["planned"][0].update(expected="FAIL",code="ASSERTION_FAILED")
        self.lab["tasks"][0].update(verdict="FAIL",assertions=0)
        self.save()
        data = self.collect()
        self.assertEqual("CONSISTENT",data["status"])
        self.assertEqual({"FAIL":1},data["counts"])
        self.assertIn("[8, 80, 8]",audit.markdown(data))
        self.lab["planned"][0]["code"] = "OTHER"
        self.save()
        self.assertEqual("REVIEW", self.collect()["status"])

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

    def test_release_input_requires_all_six_module_hashes(self):
        proof = self.root / "RELEASE.json"
        packages = {f"dist/{name}-{audit.VERSION}.jar":"a"*64 for name,_ in audit.MODS.values()}
        data = {"project":"MineTestBridge","version":audit.VERSION,"protocol":"1.0",
                "sourceCommit":self.target["commit"],"artifacts":packages}
        put(proof,data)
        self.assertEqual(6,len(audit.release_info(proof)["jars"]))
        packages["dist/"+self.jar] = "not-a-digest"
        put(proof,data)
        with self.assertRaises(ValueError):
            audit.release_info(proof)


if __name__ == "__main__":
    unittest.main()
