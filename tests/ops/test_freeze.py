"""Exercise freeze against an isolated synthetic repository, without a real build."""
from argparse import Namespace
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import freeze


class Fixture(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.digest = hashlib.sha256(b"ok").hexdigest()

    def write(self, name, data=b"ok"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def inputs(self):
        lock = {"test.jar": self.digest}
        self.write("tools/deps.lock.json", json.dumps(lock).encode())
        self.write("adapters/gt/deps.py", f"LOCK = [('g', 1, 'a', 'test.jar', '{self.digest}')]".encode())
        self.write("adapters/qz/deps.lock.json", json.dumps(
            {"base": lock, "historicalReader": {"old.jar": self.digest}}).encode())
        for folder in ("deps", "gt/deps", "qz"):
            self.write(f".local/{folder}/test.jar")
        self.write(".local/qz/personal.json")
        self.write(".local/gt/deps/other.jar")
        self.write(".local/qz/old.jar")

    def jars(self, commit, *, dirty=False):
        artifacts = {}
        meta = {"sourceCommit": commit, "sourceDirty": dirty, "sourceSha256": self.digest, "version": "1"}
        (self.root / "dist").mkdir(exist_ok=True)
        for key, prefix in freeze.MODULES.items():
            path = self.root / "dist" / (prefix + "-1.jar")
            with zipfile.ZipFile(path, "w") as archive:
                name = "mtb/build.json" if key == "main" else f"mtb/{key}/build.json"
                archive.writestr(name, json.dumps(meta))
            artifacts[path.name] = {**meta, "sha256": freeze.sha(path)}
        return {"artifacts": artifacts, "verdict": "PASS", "skips": 0}


class Guards(Fixture):
    def test_frozen_audit_requires_intact_report_and_jars(self):
        import audit_lab
        commit = "1" * 40
        report = self.jars(commit)
        report["scope"] = "offline-all"
        path = self.write("build/check.json", json.dumps(report).encode())
        pin = {"stage":"complete", "commit":commit, "scope":"offline-all", "verdict":"PASS",
               "checkSha256":freeze.sha(path),
               "artifacts":{k:v["sha256"] for k,v in report["artifacts"].items()}}
        self.write("build/freeze.json", json.dumps(pin).encode())
        with patch.object(audit_lab, "VERSION", "1"):
            self.assertEqual(audit_lab.frozen_info(self.root)["jars"], pin["artifacts"])
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaises(ValueError):
                audit_lab.frozen_info(self.root)
            path.write_bytes(json.dumps(report).encode())
            pin["artifacts"]["MineTestBridge-1.jar"] = "f"*64
            self.write("build/freeze.json", json.dumps(pin).encode())
            with self.assertRaises(ValueError):
                audit_lab.frozen_info(self.root)

    def test_artifacts(self):
        commit = "1" * 40
        bad = self.jars(commit, dirty=True)
        with self.assertRaises(ValueError):
            freeze.verify_jars(self.root, bad, commit)
        report = self.jars(commit)
        self.assertEqual(len(freeze.verify_jars(self.root, report, commit)), len(freeze.MODULES))
        with self.assertRaises(ValueError):
            freeze.verify_jars(self.root, report, "2" * 40)
        self.write("dist/mtb_client-1.jar", (self.root / "dist/mtb_client-1.jar").read_bytes() + b"x")
        with self.assertRaises(ValueError):
            freeze.verify_jars(self.root, report, commit)
        self.write("dist/extra.jar")
        with self.assertRaises(ValueError):
            freeze.verify_jars(self.root, report, commit)

    def test_paths_and_hashes(self):
        for name in ("../outside", "./here", "/absolute", "a:b", r"..\x"):
            with self.assertRaises(ValueError):
                freeze.direct(self.root, name, create=True)
        self.inputs()
        self.write(".local/deps/test.jar", b"changed")
        with self.assertRaisesRegex(ValueError, "Changed input"):
            self.copy()

    def copy(self, fixtures=False):
        target = self.root / "new"
        shutil.copytree(self.root / "tools", target / "tools")
        shutil.copytree(self.root / "adapters", target / "adapters")
        return freeze.copy_inputs(self.root, target, fixtures)

    def test_optional_private_files(self):
        self.inputs()
        self.write(freeze.HANDOFF + "fixtures/index.json")
        self.write(freeze.HANDOFF + "fixtures/other.json")
        manifest = self.write(freeze.INDEX, json.dumps({"index.json": self.digest}).encode())
        with patch.object(freeze, "PINNED", {freeze.INDEX: freeze.sha(manifest)}):
            entries = self.copy(True)
        self.assertIn(".local/qz/old.jar", entries)
        self.assertIn(freeze.HANDOFF + "fixtures/index.json", entries)
        self.assertFalse((self.root / "new" / freeze.HANDOFF / "fixtures/other.json").exists())

    def test_reject_hardlinks(self):
        path = self.write("regular")
        (self.root / "linked").hardlink_to(path)
        with self.assertRaises(ValueError):
            freeze.direct(self.root, "linked")

    def test_reject_indirect_ancestors(self):
        self.write("other/file")
        try:
            (self.root / "link").symlink_to(self.root / "other", target_is_directory=True)
        except OSError:
            # Windows may disallow symlink creation. Exercise a simulated junction instead.
            (self.root / "link").mkdir()
            fake = Namespace(st_file_attributes=freeze.stat.FILE_ATTRIBUTE_REPARSE_POINT)
            patched = patch.object(Path, "lstat", return_value=fake)
            patched.start()
            self.addCleanup(patched.stop)
        with self.assertRaises(ValueError):
            freeze.direct(self.root, "link/file")
        with self.assertRaises(ValueError):
            freeze.direct(self.root, "link/file", create=True)


@unittest.skipUnless(shutil.which("git"), "Local Git unavailable")
class Checkout(Fixture):
    def test_detached_isolation_success_and_failure(self):
        self.inputs()
        self.write(".gitignore", b"/.local/\n/build/\n/dist/\n")
        # A tiny checked-in runner records its own argv without running checks.
        self.write("tools/check.py", b"import sys, pathlib\npathlib.Path('build/args').write_text(repr(sys.argv))\n")
        env = freeze.environment()
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        with patch.object(freeze, "environment", return_value=env), contextlib.redirect_stdout(io.StringIO()):
            freeze.git(self.root, "init", "-q")
            freeze.git(self.root, "add", ".")
            freeze.git(self.root, "-c", "user.name=Local", "-c", "user.email=local@example.invalid",
                       "commit", "-qm", "base")
            commit = freeze.git(self.root, "rev-parse", "HEAD").decode()
            self.write("tools/check.py", b"raise RuntimeError('wrong checkout')")
            args = Namespace(commit=commit[:12], since=commit, mcp_python=Path(sys.executable),
                             jobs=2, with_fixtures=False)
            for value in ("HEAD", "-h", "../", "deadbeef", "f" * 40):
                with self.assertRaises(ValueError):
                    freeze.resolve(self.root, value)
            # The runner starts in the detached tree. Missing output must fail and leave a record.
            with self.assertRaises(FileNotFoundError):
                freeze.freeze(self.root, args)
            first, = (self.root / "build").glob("verify-*")
            self.assertEqual(json.loads((first / "build/freeze.json").read_bytes())["verdict"], "FAIL")
            self.assertIn("--mcp-python", (first / "build/args").read_text())
            self.assertFalse((first / ".local/qz/personal.json").exists())
            self.assertFalse((first / ".local/qz/old.jar").exists())
            self.assertFalse((first / ".local/gt/deps/other.jar").exists())
            original = subprocess.run

            def fake_run(cmd, **kwargs):
                if cmd[0] != sys.executable:
                    return original(cmd, **kwargs)
                self.assertEqual(cmd[1:5], ["-B", "tools/check.py", "--out", "build/check.json"])
                self.assertEqual(cmd[cmd.index("--since") + 1], commit)
                with patch.object(self, "root", kwargs["cwd"]):
                    report = self.jars(commit)
                    report.update(scope="offline-since", selection={"baseCommit": commit, "headCommit": commit})
                    self.write("build/check.json", json.dumps(report).encode())

            with patch.object(subprocess, "run", side_effect=fake_run):
                second = freeze.freeze(self.root, args)
            self.assertNotEqual(first, second)
            freeze.clean(second, commit)
            self.assertEqual(json.loads((second / "build/freeze.json").read_bytes())["verdict"], "PASS")
            self.assertTrue((self.root / "tools/check.py").read_bytes().startswith(b"raise"))
            (second / "tools/check.py").write_bytes(b"edited")
            with self.assertRaises(ValueError):
                freeze.clean(second, commit)


if __name__ == "__main__":
    unittest.main()
