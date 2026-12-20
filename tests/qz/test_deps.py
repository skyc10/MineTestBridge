"""Check guarded, opt-in acquisition without making a network request."""
import importlib.util
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qz_deps", ROOT / "adapters/qz/check_deps.py")
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)


class DependencyTest(unittest.TestCase):
    def test_bad_release_digest(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with patch.object(deps, "download", return_value=b"not a release"):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    deps.fetch_missing(folder)
            self.assertEqual(list(folder.iterdir()), [])

    def test_wrong_local_file_never_overwritten(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            wrong = folder / next(iter(deps.LOCK["base"]))
            wrong.write_bytes(b"operator file")
            with patch.object(deps, "download") as download:
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    deps.fetch_missing(folder)
                download.assert_not_called()
            self.assertEqual(wrong.read_bytes(), b"operator file")

    def test_historical_reader_is_offline_only(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            deps.check(ROOT, installed=True, historical=True)

    @unittest.skipUnless((deps.CACHE / deps.ARCHIVE).is_file()
                         and all((deps.CACHE / name).is_file() for name in deps.RELEASE),
                         "full optional dependency cache absent")
    def test_cache_and_original_bundle(self):
        def cached(name, digest):
            data = (deps.CACHE / name).read_bytes()
            deps.verify_bytes(name, data, digest)
            return data

        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with patch.object(deps, "download", side_effect=cached):
                deps.fetch_missing(folder, lwjgl3=True, extensions=True, historical=True)
            self.assertEqual(len(deps.check(folder, lwjgl3=True, extensions=True, historical=True)), 9)
            with patch.object(deps, "CACHE", folder):
                self.assertEqual(len(list(deps.compile_paths())), 4)


if __name__ == "__main__":
    unittest.main()
