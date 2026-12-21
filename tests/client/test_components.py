"""Regression checks for the optional two-sided mod, with no Minecraft process."""
from pathlib import Path
import re
import subprocess
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "client/forge1710/src/main/java/mtb/client"
JAR = ROOT / "dist/mtb_client-0.5.0.jar"


class ComponentChecks(unittest.TestCase):
    def test_event_handlers_are_public(self):
        # FML emits a wrapper in another package and class loader. Both must be public.
        handlers = set()
        for source in SRC.rglob("*.java"):
            code = source.read_text(encoding="utf-8")
            if "@SubscribeEvent" not in code:
                continue
            handlers.add(source.stem)
            self.assertRegex(code, rf"public (?:final )?class {source.stem}\b")
            methods = re.findall(r"@SubscribeEvent(?:\([^)]*\))?\s+public void \w+\(", code)
            self.assertEqual(len(methods), code.count("@SubscribeEvent"), source.name)
        self.assertIn("ScreenReader", handlers)
        self.assertIn("ClientProxy", handlers)
        self.assertIn("ServerProxy", handlers)

    def test_disconnect_opt_in_only(self):
        registration = (SRC / "server/ClientAdapter.java").read_text(encoding="utf-8")
        self.assertRegex(registration, r'if \(Boolean\.getBoolean\(DisconnectAdapter\.ENABLE\)\) \{\s*'
                                       r'Adapters\.register\("fault", [^;]*"fault\.disconnect"\);')
        route = (SRC / "visual/ClientProxy.java").read_text(encoding="utf-8")
        self.assertNotIn("authorizeDisconnect", route, "Internal consent must use the allowActions route")
        adapter = (SRC / "server/DisconnectAdapter.java").read_text(encoding="utf-8")
        self.assertEqual(adapter.count(".kickPlayerFromServer("), 1)
        self.assertLess(adapter.index("plan.authorize("), adapter.index(".kickPlayerFromServer("))
        self.assertNotIn("kickPlayerFromServer", adapter.split("void close(")[-1])

    @unittest.skipUnless(JAR.exists(), "Build the optional JAR to inspect SRG classes")
    def test_installed_jar_side_boundaries(self):
        with zipfile.ZipFile(JAR) as z:
            render = z.read("mtb/client/visual/RenderAction.class")
            for entry in (b"func_72938_d", b"field_76636_d", b"field_71454_w",
                          b"net/minecraft/world/chunk/EmptyChunk", b"net/minecraft/client/gui/GuiDownloadTerrain"):
                self.assertIn(entry, render, "Mapped client terrain readiness checks")
            self.assertIn(b"mtb/client/server/FrameBarrier", z.read("mtb/client/server/ParallelAction.class"))
            action = z.read("mtb/client/visual/GameAction.class")
            self.assertIn(b"func_82869_a", action, "Map Slot.canTakeStack")
            self.assertIn(b"func_78753_a", action, "Map PlayerControllerMP.windowClick")
            for key in (b"slotCanTake", b"clickReturnedStack", b"immediateCounts", b"predictedCounts"):
                self.assertIn(key, action)
            self.assertIn(b"func_78765_e", action, "Map the vanilla updateController synchronization path")
            self.assertIn(b"field_70461_c", action, "Map InventoryPlayer.currentItem")
            self.assertIn(b"client.emptyHand", z.read("mtb/client/server/ClientAdapter.class"))
            fault = z.read("mtb/client/server/DisconnectAdapter.class")
            for entry in (b"mtb.client.allowDisconnect", b"client.authorizeDisconnect", b"func_147360_c",
                          b"func_150724_d", b"func_152612_a", b"func_152685_a", b"func_71233_x", b"pendingConfirmation"):
                self.assertIn(entry, fault)
            for entry in (b"java/lang/reflect/", b"io/netty/", b"net/minecraft/network/play/",
                          b"java/lang/Process", b"func_72367_e", b"func_150718_a"):
                self.assertNotIn(entry, fault)
            self.assertIn(b"client.authorizeDisconnect", action)
            self.assertNotIn(b"func_147360_c", action)
            cache = z.read("mtb/client/ChestSample.class")
            self.assertIn(b"field_75153_a", cache, "Map Container.inventoryItemStacks")
            self.assertIn(b"func_75129_b", cache, "Map Container.isPlayerNotUsingContainer")
            listener = z.read("mtb/client/server/ServerChestTimeline.class")
            self.assertIn(b"field_71137_h", listener, "Map EntityPlayerMP.isChangingQuantityOnly")
            self.assertIn(b"PlayerOpenContainerEvent", listener)
            self.assertIn(b"func_71259_af", listener, "Use the native server tick counter")
            self.assertIn(b"func_82737_E", listener, "Map the world observation clock")
            self.assertIn(b"WorldEndHistory", listener)
            proxy = z.read("mtb/client/server/ServerProxy.class")
            self.assertIn(b"TickEvent$WorldTickEvent", proxy)
            self.assertIn(b"FMLCommonHandler", proxy)
            self.assertIn(b"isServer", proxy)
            slots = z.read("mtb/client/visual/ClientSlotTrace.class")
            for entry in (b"func_110134_a", b"func_110132_b", b"func_76316_a"):
                self.assertIn(entry, slots)
            self.assertIn(b"ThreadLocal", listener)
            self.assertIn(b"remove", listener)
            hand = z.read("mtb/client/HandCheck.class")
            self.assertIn(b"hasEmptySlot", hand)
            self.assertNotIn(b"net/minecraft/nbt/", hand, "Never inspect item tags for hand diagnostics")
            self.assertNotIn(b"func_82833_r", hand, "Never read stack display names")
            for path in z.namelist():
                if not path.endswith(".class"):
                    continue
                bytecode = z.read(path)
                if any(key in path for key in ("ChestTimeline", "ChestSample", "WorldEndHistory", "ClientSlotTrace")):
                    for forbidden in (b"java/lang/reflect/", b"io/netty/", b"net/minecraft/network/play/",
                                      b"setResult", b"setCanceled", b"func_75128_a", b"func_75132_a", b"func_75142_b",
                                      b"func_75144_a", b"func_71120_a", b"func_78753_a", b"func_82869_a"):
                        self.assertNotIn(forbidden, bytecode, "Timeline observer must stay passive: " + path)
                self.assertEqual(int.from_bytes(bytecode[6:8], "big"), 52, path)
                if "/visual/" not in path:
                    self.assertNotIn(b"net/minecraft/client/", bytecode, path)
                    self.assertNotIn(b"org/lwjgl/", bytecode, path)
                if "/server/" not in path:
                    self.assertNotIn(b"mtb/forge/", bytecode, path)
                    self.assertNotIn(b"mtb/core/", bytecode, path)
        report = subprocess.check_output(
            ["javap", "-public", "-cp", str(JAR), "mtb.client.visual.ClientProxy", "mtb.client.visual.ScreenReader",
             "mtb.client.server.ServerProxy"],
            text=True, errors="replace")
        for cls in ("ClientProxy", "ScreenReader"):
            self.assertIn("public final class mtb.client.visual." + cls, report)
        self.assertIn("public final class mtb.client.server.ServerProxy", report)
        for method in ("onTick", "onRender", "onInit", "onDraw", "onContainerCheck", "onWorldEnd"):
            self.assertIn("public void " + method + "(", report)


if __name__ == "__main__":
    unittest.main()
