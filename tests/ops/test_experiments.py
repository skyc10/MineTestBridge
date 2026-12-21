"""Offline gates for bounded GTNH scheduling, reuse and batched receipts."""
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import audit_lab
import instance
import lab
from mtb import BridgeError, canonical, loads, validate
from mtb.protocol import digest


class Experiments(unittest.TestCase):
    def test_explicit_opt_in(self):
        def parse(*opts):
            return lab.arguments(["--run-id","check","--server","s","--java","j",*opts])
        for flags in [("--gt-time-experiment",),("--reuse-check",),("--writes","--reuse-check","--time-control"),
                      ("--writes","--time-control","--gt-fixtures"),
                      ("--writes","--time-control","--gt-time-experiment","--game","g"),
                      ("--writes","--reuse-check","--session-seconds","60")]:
            with self.assertRaises(ValueError):
                parse(*flags)
        self.assertTrue(parse("--writes","--gt-time-experiment","--time-control","--gt-fixtures").gt_time_experiment)
        self.assertTrue(parse("--writes","--reuse-check").reuse_check)

    def test_stock_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            mods=root/"mods"
            mods.mkdir()
            for name in ("MineTestBridge","mtb_time","mtb_gt"):
                (mods/f"{name}-{lab.VERSION}.jar").write_bytes(b"fixture")
            with self.assertRaises(ValueError):
                instance.check_scheduler_mods(root,True)
            (mods/"pack.jar").write_bytes(b"p")
            with patch.object(instance,"GT_TIME_MODS",digest(canonical({"pack.jar":instance.sha(mods/"pack.jar")}))):
                instance.check_scheduler_mods(root,True)
                with self.assertRaises(ValueError):
                    instance.check_scheduler_mods(root,False)
                (mods/"pack.jar").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    instance.check_scheduler_mods(root,True)
                (mods/"pack.jar").write_bytes(b"p")
                (mods/"external.jar").write_bytes(b"third party")
                with self.assertRaises(ValueError):
                    instance.check_scheduler_mods(root,True)

    def test_ambiguous_batch_size(self):
        scene=loads((ROOT/"scenarios/gt/power.json").read_bytes())
        setup=next(s for s in scene["steps"] if s["op"]=="gt.powerSetup")
        setup.update(shortBatch=True,fullStack=True)
        with self.assertRaises(BridgeError):
            validate(scene)
        setup.update(fullStack=False)
        validate(scene)

    def test_batch_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            (root/"batches").mkdir()
            batches=[]
            for n in range(2):
                run=f"test{n}"
                cases=[]
                rows=[]
                for j in range(2):
                    scene=dict(runId=run,worldSession="session",requestId=f"case{j}")
                    want="BLOCKED" if n and not j else ("PASS" if j else "OBSERVED")
                    cases.append(dict(scenario=scene,expected=want))
                    row=dict(taskId=f"{run}.case{j}",sha256=digest(canonical(scene)),submitted=not(n and j),
                             expected=want,state="NOT_RUN" if n and j else "FINISHED",matched=not n)
                    if row["submitted"]:
                        row["verdict"]="PASS" if j else "OBSERVED"
                    rows.append(row)
                batch=dict(runId=run,worldSession="session",status="STOPPED" if n else "MATCHED",
                           matched=not n,quarantined=bool(n),tasks=rows,sha256=digest(canonical(cases)))
                (root/"batches"/(run+".json")).write_bytes(canonical(cases))
                (root/"batches"/(run+".result.json")).write_bytes(canonical(batch))
                batches.append(batch)
            self.assertEqual(len(audit_lab.mcp_batch_records(root,batches,"session")),3)
            (root/"runs/test1.case1").mkdir(parents=True)
            with self.assertRaises(ValueError):
                audit_lab.mcp_batch_records(root,batches,"session")
