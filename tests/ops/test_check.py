"""Verify the offline runner without starting Minecraft."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("offline_check", ROOT / "tools/check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class ParallelChecks(unittest.TestCase):
    def test_selection_default_and_optional_suites(self):
        default = check.selection(None, False, False)
        self.assertEqual(default["mode"], "all")
        self.assertEqual(default["missing"], ["mcp", "fixtures"])
        self.assertEqual(default["enabled"], list(check.UNITS[:-2]))
        full = check.selection(None, True, True)
        self.assertEqual(full["enabled"], list(check.UNITS))
        from impact import plan
        delta = check.selection(plan(["tests/qz/test_cards.py"]), False, False)
        self.assertEqual(delta["mode"], "since")
        self.assertEqual(delta["enabled"], ["core", "qz", "client"])
        self.assertEqual(delta["missing"], ["fixtures"])
        self.assertIn("mcp", delta["notSelected"])
        doc = check.selection(plan(["README.md"]), True, True)
        self.assertEqual(doc["enabled"], ["core"])
        self.assertEqual(doc["missing"], [])

    def test_exactly_once_and_bounded_concurrency(self):
        threads, recorded = set(), []
        barrier = threading.Barrier(2, timeout=10)

        def arrive(key):
            threads.add(threading.get_ident())
            barrier.wait()
            recorded.append(key)

        names = ("foo", "python", "fixtures", "qz", "bar", "core")
        check.execute_units({name: lambda n=name: arrive(n) for name in names}, 2)
        self.assertCountEqual(recorded, names)
        self.assertEqual(len(threads), 2)

    def test_serial_order_and_failure_propagation(self):
        called = []
        units = {"gt": lambda: called.append("gt"), "qz": lambda: called.append("qz")}
        check.execute_units(units, 1)
        self.assertEqual(called, ["gt", "qz"])
        for jobs in (1, 2, 4):
            with self.assertRaises(ZeroDivisionError):
                check.execute_units({**units, "failed": lambda: 1 / 0}, jobs)

    def test_digest_includes_real_sources_and_ignores_generated_inputs(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "tests/build").mkdir(parents=True)
            source = root / "tests/test.py"
            source.write_bytes(b"first")
            before = check.source_digest(root)
            (root / "tests/build/generated.json").write_bytes(b"ignored")
            self.assertEqual(before, check.source_digest(root))
            source.write_bytes(b"second")
            self.assertNotEqual(before, check.source_digest(root))
            source.write_bytes(b"first")
            source.rename(root / "tests/new.py")
            self.assertNotEqual(before, check.source_digest(root))


if __name__ == "__main__":
    unittest.main()
