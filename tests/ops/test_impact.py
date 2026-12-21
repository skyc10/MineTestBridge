"""Incremental offline selection against a disposable local repository."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from impact import UNITS, checkout_plan, plan


class Rules(unittest.TestCase):
    def test_base_guards(self):
        for paths in ([], ["AGENTS.md", "docs/new.md", "README.md", "DEVLOG.md"]):
            self.assertEqual(plan(paths)["units"], ["core"])
        for path in ("protocol/actions.json", "core/Main.java", "sdk-python/mtb/example.py",
                     "tools/build.py", "tools/check.py", "platform/forge1710/file.java",
                     "docs/../other.md", "unknown", "tests/live/demo.py", "scenarios/box.json"):
            self.assertTrue(plan([path])["full"], path)

    def test_mapping_and_deduplication(self):
        result = plan(["tools/cloud.py", r"tools\cloud.py", "scenarios/gt-client/stage.json"])
        self.assertEqual(result["pathCount"], 2)
        self.assertEqual(result["units"], ["core", "python", "ops", "client", "gt"])
        self.assertEqual(result["notSelected"], ["blueprint", "qz", "actor", "mcp", "fixtures"])
        for path, required in [
                ("tests/python/test.py", {"python", "mcp"}),
                ("tools/freeze.py", {"ops"}),
                ("tools/spatial.py", {"blueprint", "ops"}),
                ("scenarios/industry/glass-line.json", {"python", "ops", "actor"}),
                ("scenarios/time/baseline.json", {"core", "python", "ops"}),
                ("scenarios/client/chest.json", {"actor", "client", "ops", "python"}),
                ("adapters/qz/cards.py", {"qz", "fixtures"}),
                ("scenarios/blueprint/small.json", {"blueprint", "ops"}),
                ("client/forge1710/src/Example.java", {"client", "gt", "qz"}),
                ("tests/actors/ActorChecks.java", {"actor"})]:
            self.assertTrue(required.issubset(plan([path])["units"]), path)


@unittest.skipUnless(shutil.which("git"), "Local Git unavailable")
class Checkout(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.git("init", "--quiet")
        for path in (".gitignore", "tests/gt/del.py", "tests/python/move.py", "tests/ops/t.py"):
            self.write(path, "ignored/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git", "-c", "user.name=Local", "-c", "user.email=local@example.invalid",
                        "-c", "core.hooksPath=" + str(self.root / ".git" / "empty-hooks"), *args],
                       cwd=self.root, env=env, check=True, capture_output=True)

    def write(self, name, text="x"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_all_change_layers(self):
        self.write("ignored/tmp")
        self.assertEqual(checkout_plan(self.root, "HEAD")["pathCount"], 0)
        self.git("rm", "tests/gt/del.py")
        self.git("commit", "-qm", "delete")
        self.git("mv", "tests/python/move.py", "README.md")
        self.write("tests/ops/t.py", "staged")
        self.git("add", "tests/ops/t.py")
        self.write("tests/ops/t.py", "ignored/\n")
        self.write("tests/actors/新 场景.json")
        result = checkout_plan(self.root, "HEAD~1")
        self.assertEqual(result["pathCount"], 5)
        self.assertNotEqual(result["headCommit"], result["baseCommit"])
        self.assertEqual(result["units"], ["core", "python", "ops", "gt", "actor", "mcp"])
        self.assertNotIn("move.py", str(result))
        self.write("README.md", "changed")
        self.git("reset", "-q", "HEAD", "--", "tests/ops/t.py")
        self.write("tests/ops/t.py", "unstaged")
        self.assertIn("ops", checkout_plan(self.root, "HEAD")["units"])

    def test_fail_closed(self):
        for ref in ("", "--help", "HEAD:tests", "a..b", "HEAD; echo", "missing"):
            with self.assertRaises(ValueError):
                checkout_plan(self.root, ref)
        with self.assertRaises(ValueError):
            checkout_plan(self.root / "tests", "HEAD")


if __name__ == "__main__":
    unittest.main()
