from mtb_test_support import OBSERVATION, QueueTest, cli, observation_fixture
from mtb import canonical, loads, validate
from mtb.discovery_plan import discovery_plan
from mtb.protocol import MAX_LIMITS, digest


class DiscoveryPlanTest(QueueTest):
    def plan(self, **kwargs):
        return discovery_plan(self.bridge, OBSERVATION, **kwargs)

    def registry(self, keys, **overrides):
        step = {"id": "source", "op": "discover", "kind": "mods", "limit": 100}
        page = {"source": "server_registry", "kind": "mods", "namespace": "", "offset": 0, "limit": 100,
                "items": [{"key": k, "version": "never include"} for k in keys], "total": len(keys),
                "nextOffset": None, **overrides}
        return observation_fixture(self.root, steps=[step], results={"source": page})

    def test_namespace_reuse_no_side_effects(self):
        observation_fixture(self.root)
        self.status(writes=False, worldSession="new", capabilities=["discover", "world.set"])
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        plan = self.plan(limit=2)
        self.assertEqual(["minecraft"], plan["namespaces"])
        self.assertEqual(1, plan["pages"][0]["nextOffset"])
        self.assertEqual({"steps": 3, "scenarios": 1, "maxReturnedRows": 6}, plan["budget"])
        self.assertIn({"op": "gt.discover", "code": "UNSUPPORTED"}, plan["unavailable"])
        self.assertTrue(plan["observationOnly"])
        self.assertFalse(plan["automaticSubmission"])
        item, = plan["scenarios"]
        scene = item["scenario"]
        validate(scene, self.bridge.status(), strict_capabilities=True)
        self.assertEqual(item["sha256"], digest(canonical(scene)))
        self.assertEqual(scene["worldSession"], "new")
        self.assertNotEqual(scene["worldSession"], plan["source"]["worldSession"])
        self.assertEqual(scene["actor"], {"id": "observer", "kind": "server_actor"})
        self.assertEqual(["blocks", "items", "recipes"], [s["kind"] for s in scene["steps"]])
        self.assertTrue(all(s["op"] == "discover" and s["namespace"] == "minecraft" for s in scene["steps"]))
        self.assertNotIn(b"never include", canonical(plan))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_archive_cli_and_bounded_selection(self):
        self.registry([f"demo{i:02}" for i in range(70)] + ["demo00", "../unsafe", "a; b", "a:b"])
        (self.root / "status.json").unlink()
        cmd = ["discovery-plan", OBSERVATION, "--archived"]
        plan = loads(cli(self.root, *cmd).stdout)
        self.assertEqual((70, 64), (plan["namespaceCount"], len(plan["namespaces"])))
        self.assertEqual(3, plan["pages"][0]["ignoredRows"])
        self.assertEqual({"steps": 30, "scenarios": 6, "maxReturnedRows": 240}, plan["budget"])
        self.assertIn({"code": "SCENARIO_LIMIT", "deferred": 64}, plan["unavailable"])
        self.assertNotIn(b"unsafe", canonical(plan))
        self.assertNotIn(b"never include", canonical(plan))
        emitted = cli(self.root, *cmd, "--namespace", "demo69", "--scene", "1")
        scene = loads(emitted.stdout)
        validate(scene)
        self.assertTrue(all(s["namespace"] == "demo69" for s in scene["steps"]))
        self.assertEqual(2, cli(self.root, *cmd, "--scene", "0").returncode)
        self.assertFalse((self.root / "inbox").exists())

    def test_gt_maps_only_explicit_verified_selection(self):
        step = {"op": "gt.discover", "kind": "maps", "id": "tables", "limit": 3}
        page = {"source": "gregtech.registry", "kind": "maps", "offset": 0, "limit": 3, "hasMore": False,
                "items": [{"name": "gt.recipe.demo", "ownerMod": "sample"},
                          {"name": "bad / map", "ownerMod": "sample"}, {"name": "independent"}]}
        observation_fixture(self.root, steps=[step], results={"tables": page})
        default = self.plan()
        self.assertEqual(["gt.recipe.demo", "independent"], default["maps"])
        self.assertFalse(any("map" in step for step in default["scenarios"][0]["scenario"]["steps"]))
        explicit = self.plan(maps=["gt.recipe.demo"])
        self.assertEqual([{"id": "recipes", "op": "gt.discover", "kind": "recipes", "map": "gt.recipe.demo",
                           "limit": 8}], explicit["scenarios"][0]["scenario"]["steps"])
        self.error("INVALID_REFERENCE", self.plan, maps=["bad / map"])
        self.error("INVALID_REFERENCE", self.plan, maps=["never.observed"])
        self.error("INVALID_REFERENCE", self.plan, namespaces=["sample", "sample"])
        self.status(capabilities=["discover"])
        blocked = self.plan(maps=["gt.recipe.demo"])
        self.assertEqual([], blocked["scenarios"])
        self.assertIn({"op": "gt.discover", "code": "UNSUPPORTED"}, blocked["unavailable"])
        observation_fixture(self.root, steps=[{**step, "namespace": "other"}], results={"tables": page})
        self.error("INVALID_OBSERVATION", self.plan, maps=["gt.recipe.demo"])

    def test_unavailable_and_budget(self):
        self.registry(["sample"])
        self.status(capabilities=["world.set", "fake.discover"])
        self.assertEqual([], self.plan()["scenarios"])
        self.status(actors=[])
        self.assertIn({"kind": "server_actor", "code": "UNSUPPORTED"}, self.plan()["unavailable"])
        self.assertEqual([], self.plan()["scenarios"])
        self.status(limits={**MAX_LIMITS, "ticks": 5})
        self.error("BUDGET_EXCEEDED", self.plan)
        for limit in (True, 0, 9):
            self.error("INVALID_ARGUMENT", self.plan, limit=limit)

    def test_invalid_page_and_evidence(self):
        self.registry(["demo"], total=2)
        self.error("INVALID_OBSERVATION", self.plan)
        self.registry(["demo"], source="fake.registry")
        self.error("INVALID_OBSERVATION", self.plan)
        directory = self.registry(["demo"])
        path = directory / "summary.json"
        summary = loads(path.read_bytes())
        summary["results"]["source"]["items"][0]["key"] = "changed"
        path.write_bytes(canonical(summary))
        self.error("INVALID_OBSERVATION", self.plan)
        summary.update(verdict="PASS", assertions=1)
        path.write_bytes(canonical(summary))
        self.error("NOT_OBSERVATION", self.plan)
