"""Offline tests for the standalone HTML report."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import dashboard


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(taskId="trial.negative", state="FINISHED", verdict="FAIL",
                        code="ASSERTION_FAILED", step="deliberate", xyz=[-1, 25, 30], assertions=1)

    def test_legacy_repeated_attempts(self):
        page = dashboard.render({"tasks": [dict(self.row, archive="alpha", elapsedMs=50),
                                           dict(self.row, archive="bravo", elapsedMs=600),
                                           dict(self.row, state="INDETERMINATE", verdict="BLOCKED",
                                                code="SERVER_STOP")],
                                 "labs": [{"runId":"trial", "profile":"forge", "matched":True}]})
        self.assertIn("已记录任务累计 ms<strong>650", page)
        self.assertIn("1 条缺少耗时", page)
        self.assertIn("不同任务号<strong>1", page)
        self.assertIn("执行结果不确定<strong>1", page)
        self.assertIn("trial.negative</td><td>3", page)
        self.assertIn("[-1, 25, 30]", page)
        self.assertIn("SERVER_STOP", page)
        self.assertEqual(page.count('data-verdict="FAIL"'), 2)
        self.assertNotIn("<td>预期负例</td>", page)

    def test_nested_audit(self):
        page = dashboard.render({"sourceCommit":"1234567890ab" + "0"*28, "status":"REVIEW",
                                 "counts":{"FAIL":1, "UNVERIFIED":1}, "labs":[
            dict(runId="trial", state="REVIEW", phaseMs=dict(preflight=12, startup=20, cleanup=1),
                 tasks=[dict(self.row, expected="FAIL", matched=True),
                        dict(taskId="trial.unread", state="UNVERIFIED", verdict=None)]),
            dict(runId="absent", state="NOT_RUN", tasks=[]),
            dict(runId="blocked", state="NOT_STARTED", blocked="MEMORY_SHORTFALL", tasks=[])]})
        for label in ("<td>预期负例</td>", 'data-verdict="FAIL"', "1234567890ab", "startup 20",
                      "<td>33</td>", "NOT_STARTED", "NOT_RUN", "MEMORY_SHORTFALL", "UNVERIFIED"):
            self.assertIn(label, page)
        self.assertNotIn('data-verdict="PASS"', page)

    def test_no_untrusted_text_or_external_resources(self):
        secret = '</script><img src="https://private/path">'
        page = dashboard.render({"tasks":[dict(self.row, step=secret, code=secret, archive=secret,
                                               sha256=secret, extra=secret)],
                                 "labs":[dict(runId="trial", profile=secret, blocked=secret,
                                              issues=[secret], worldSession=secret)]})
        for marker in ("private/path", "https:", "<img", "innerHTML", "fetch(", "eval("):
            self.assertNotIn(marker, page)
        self.assertEqual(page.count("<script>"), 1)
        self.assertIn("default-src 'none'", page)
        for tag in ("script", "style"):
            content = page.split("<" + tag + ">")[1].split("</" + tag + ">")[0]
            self.assertIn("sha256-" + dashboard.integrity(content), page)

    def test_reject_inconsistent_receipts(self):
        for changes in (dict(matched=True, expected="PASS"), dict(matched=1), dict(expected="fake"),
                        dict(xyz=[True, 1, 2]), dict(assertions=False), dict(state="unknown")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                dashboard.render({"tasks":[dict(self.row, **changes)]})
        for doc in ({"tasks":[self.row], "labs":[dict(runId="trial", tasks=[])]},
                    {"tasks":[self.row], "counts":{"PASS":1}},
                    {"tasks":[dict(self.row, archive="duplicate")]*2}):
            with self.assertRaises(ValueError):
                dashboard.render(doc)

    def test_cli_writes_new_file_only(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()) as stderr:
            root = Path(folder).resolve()
            data, out = root / "index.json", root / "report.html"
            data.write_text(json.dumps({"tasks":[self.row]}), encoding="utf-8")
            args = ["--index",str(data),"--out",str(out)]
            self.assertEqual(dashboard.main(args), 0)
            self.assertIn("实机测试回执", out.read_text(encoding="utf-8"))
            out.write_text("unchanged", encoding="utf-8")
            self.assertEqual(dashboard.main(args), 2)
            self.assertEqual(out.read_text(encoding="utf-8"), "unchanged")
            self.assertNotIn(str(root), stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
