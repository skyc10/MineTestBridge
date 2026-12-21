package mtb.time;

import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.ModContainer;
import java.util.Arrays;
import cpw.mods.fml.common.event.FMLInitializationEvent;
import mtb.forge.Adapters;
import mtb.time.hook.Gate;

@Mod(modid="mtb_time",version="0.4.0",name="MineTestBridge bounded ticks",
     dependencies="required-after:minetestbridge@[0.4.0]",acceptableRemoteVersions="*")
public final class TimeMod {
    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        for (ModContainer mod : Loader.instance().getActiveModList())
            if (!Arrays.asList("Forge","FML","mcp","minetestbridge","mtb_time").contains(mod.getModId())) return;
        if (event.getSide().isServer() && Boolean.getBoolean("mtb.time.control") && Gate.available())
            Adapters.register("time","0.4.0",Window::new,"time.window");
    }
}
