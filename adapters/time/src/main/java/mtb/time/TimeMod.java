package mtb.time;

import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.ModContainer;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;
import cpw.mods.fml.common.event.FMLInitializationEvent;
import mtb.forge.Adapters;
import mtb.time.hook.Gate;

@Mod(modid="mtb_time",version="0.5.0",name="MineTestBridge bounded ticks",
     dependencies="required-after:minetestbridge@[0.5.0]",acceptableRemoteVersions="*")
public final class TimeMod {
    private static final String VERSION = "0.5.0";

    private static boolean compatible(boolean experiment) {
        Map<String,String> versions = new HashMap<>();
        for (ModContainer mod : Loader.instance().getActiveModList()) {
            String id = mod.getModId();
            if (!experiment && !Arrays.asList("Forge","FML","mcp","minetestbridge","mtb_time").contains(id))
                return false;
            if (id.startsWith("mtb_") && !"mtb_time".equals(id) && !"mtb_gt".equals(id)) return false;
            versions.put(id,mod.getVersion());
        }
        // The launcher independently verifies all stock JARs against the pinned server ZIP.
        return !experiment || ("21".equals(System.getProperty("java.specification.version"))
                && "10.13.4.1614".equals(versions.get("Forge"))
                && "5.09.54.279".equals(versions.get("gregtech"))
                && "0.11.60".equals(versions.get("gtnhlib"))
                && "2.9.108".equals(versions.get("dreamcraft"))
                && "2.7.229".equals(versions.get("hodgepodge"))
                && "3.1.0".equals(versions.get("lwjgl3ify"))
                && VERSION.equals(versions.get("mtb_gt")));
    }

    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        if (!event.getSide().isServer() || !Boolean.getBoolean("mtb.time.control")
                || !Boolean.getBoolean("mtb.enabled") || !Boolean.getBoolean("mtb.writes")) return;
        boolean experiment = Boolean.getBoolean("mtb.time.gtnh");
        if (!Gate.available() || !compatible(experiment)) {
            System.err.println("MTB_TIME_UNAVAILABLE " + (Gate.available() ? "PROFILE" : "LOOP"));
            return;
        }
        Adapters.register("time",VERSION,() -> new Window(experiment),"time.window");
    }
}
