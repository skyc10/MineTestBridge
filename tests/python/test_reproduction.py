import tempfile
import unittest
from pathlib import Path

from mtb_test_support import QueueTest, cli, complete, reproduction_fixture
from mtb import Bridge, canonical, loads, validate
from mtb.protocol import digest
from mtb_mcp.tools import TOOLS, call


class ReproductionTest(QueueTest):
    def setUp(self):
        super().setUp()
        self.run_dir = reproduction_fixture(self.root)
        self.task = self.run_dir.name
        self.path = self.run_dir / "repro.json"

    def test_confirmed_prefix_is_independently_valid_and_read_only(self):
        prefix = self.bridge.report(self.task, "repro.json")
        validate(prefix)
        self.assertEqual(self.bridge.export(self.task, through_failure=True), prefix)
        self.assertEqual([s["id"] for s in prefix["steps"]], ["prepare", "move"])
        self.assertEqual(self.box["limits"], prefix["limits"])
        self.assertEqual(self.box["requires"], prefix["requires"])
        explain = self.bridge.reproduction(self.task).metadata
        self.assertEqual(4, explain["originalSteps"])
        self.assertEqual(2, explain["includedSteps"])
        self.assertEqual(2, explain["omittedSteps"])
        self.assertEqual("NOT_VERIFIED", explain["minimality"])
        self.assertFalse(explain["automaticReplay"])
        self.assertEqual(digest(self.path.read_bytes()), explain["reproSha256"])
        self.assertEqual(digest((self.run_dir / "scenario.json").read_bytes()), explain["originalSha256"])
        self.assertFalse((self.root / "inbox").exists())

    def test_mcp_uses_existing_report_tool_and_pagination(self):
        self.assertEqual(9, len(TOOLS))
        args = {"taskId": self.task, "name": "repro.json", "limit": 73}
        parts = []
        while True:
            page = call(self.bridge, "mtb_report", args)
            self.assertEqual("move", page["reproduction"]["failureStep"])
            self.assertEqual("player.transfer", page["reproduction"]["operation"])
            parts.append(page["text"])
            if page["complete"]:
                break
            args["offset"] = page["nextOffset"]
        raw = "".join(parts).encode("utf-8")
        self.assertEqual(digest(raw), page["textSha256"])
        self.assertEqual(loads(self.path.read_bytes()), loads(raw))
        self.assertFalse((self.root / "inbox").exists())

    def test_cli_prefix_and_provenance(self):
        report = cli(self.root, "report", self.task, "--name", "repro.json")
        self.assertEqual(0, report.returncode, report.stderr)
        self.assertEqual(loads(report.stdout), loads(self.path.read_bytes()))
        info = cli(self.root, "report", self.task, "--name", "repro.json", "--explain")
        self.assertEqual(0, info.returncode, info.stderr)
        self.assertEqual("move", loads(info.stdout)["failureStep"])
        self.assertFalse((self.root / "inbox").exists())

    def test_digest_and_legacy_behavior(self):
        self.path.unlink()
        self.error("INVALID_REPRO", self.bridge.report, self.task, "repro.json")
        self.error("INVALID_REPRO", self.bridge.export, self.task, through_failure=True)
        complete(self.root, self.task, verdict="BLOCKED", firstDifference={"step": "move"})
        self.error("NOT_FOUND", self.bridge.report, self.task, "repro.json")
        self.assertEqual(2, len(self.bridge.export(self.task, through_failure=True)["steps"]))
        self.path.write_bytes(b"{}")
        self.error("INVALID_REPRO", self.bridge.report, self.task, "repro.json")
        self.error("INVALID_REPRO", self.bridge.export, self.task, through_failure=True)
        reproduction_fixture(self.root)
        self.path.write_bytes(self.path.read_bytes().strip())
        self.error("INVALID_REPRO", self.bridge.report, self.task, "repro.json")
        reproduction_fixture(self.root)
        (self.run_dir / "scenario.json").write_bytes(b"{}")
        self.error("INVALID_REPORT", self.bridge.report, self.task, "repro.json")

    def test_even_matching_sha_must_equal_the_exact_prefix(self):
        for change in (
            lambda p: p.update(worldSession="other"),
            lambda p: p["limits"].update(maxBlocks=32),
            lambda p: p["steps"][0].update(count=2),
            lambda p: p["steps"][0].update(execute="anything"),
            lambda p: p["steps"].pop(),
            lambda p: p["steps"].reverse(),
            lambda p: p["steps"].append(self.box["steps"][2]),
        ):
            reproduction_fixture(self.root, change=change)
            self.error("INVALID_REPRO", self.bridge.report, self.task, "repro.json")
            self.error("INVALID_REPRO", self.bridge.replay, self.task, "fresh", "test",
                       world_session="other", through_failure=True)
        self.assertFalse((self.root / "inbox").exists())

    def test_pending_or_unresolved_failure_is_not_replayed(self):
        for state in ("TIMED_OUT", "INDETERMINATE", "CANCELLED", "REJECTED"):
            reproduction_fixture(self.root, summary_extra={"state": state})
            self.error("NO_FAILURE_STEP", self.bridge.reproduction, self.task)
            self.error("UNSAFE_REPLAY", self.bridge.replay, self.task, "copy", "one",
                       world_session="other", through_failure=True)
        reproduction_fixture(self.root, summary_extra={"firstDifference": {"step": "move", "pendingIntent": True}})
        self.error("UNSAFE_REPLAY", self.bridge.replay, self.task, "copy", "one", world_session="other")
        reproduction_fixture(self.root, summary_extra={"completed": 0})
        self.error("INVALID_REPRO", self.bridge.reproduction, self.task)
        self.assertFalse((self.root / "inbox").exists())

    def test_cold_replay_applies_target_policy_and_new_identity(self):
        with tempfile.TemporaryDirectory() as restored:
            target = Path(restored)
            info = self.bridge.status()
            info.update(worldSession="restored", writes=False)
            (target / "status.json").write_bytes(canonical(info))
            fresh = Bridge(target)
            opts = {"world_session": "restored", "through_failure": True, "source": self.bridge}
            self.error("UNSAFE_REPLAY", fresh.replay, self.task, "offline", "failure", **opts)
            self.error("PERMISSION_DENIED", fresh.replay, self.task, "new", "prefix", **opts)
            self.assertFalse((target / "requests").exists())
            info["writes"] = True
            (target / "status.json").write_bytes(canonical(info))
            receipt = fresh.replay(self.task, "new", "prefix", **opts)
            self.assertFalse(receipt["duplicate"])
            self.assertTrue(fresh.replay(self.task, "new", "prefix", **opts)["duplicate"])
            request = loads((target / "requests/new.prefix.json").read_bytes())
            self.assertEqual("restored", request["worldSession"])
            self.assertEqual(self.box["steps"][:2], request["steps"])
            self.assertEqual(self.box["actors"] if "actors" in self.box else [], request.get("actors", []))
            self.assertFalse((self.root / "inbox").exists())


if __name__ == "__main__":
    unittest.main()
