package mtb.gt;

import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.ModContainer;
import cpw.mods.fml.common.event.FMLInitializationEvent;

/** Optional plugin. This entry point resolves neither MTB nor GT when either mod is absent. */
@Mod(modid = "mtb_gt", version = GtModule.VERSION, name = "MineTestBridge GregTech",
        acceptableRemoteVersions = "*", dependencies = "after:minetestbridge;after:gregtech")
public final class GtModule {
    static final String VERSION = "0.2.1";
    static final String TARGET = "5.09.54.279";

    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        if (!event.getSide().isServer() || !Loader.isModLoaded("minetestbridge")) return;
        ModContainer gt = Loader.instance().getIndexedModList().get("gregtech");
        if (gt != null && TARGET.equals(gt.getVersion())) GtAdapter.register();
    }
}
