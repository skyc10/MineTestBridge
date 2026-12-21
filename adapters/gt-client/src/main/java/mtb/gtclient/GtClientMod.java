package mtb.gtclient;

import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.ModContainer;
import cpw.mods.fml.common.SidedProxy;
import cpw.mods.fml.common.event.FMLInitializationEvent;

/** Keep all references to the physical client or the MTB server port behind a side-specific proxy. */
@Mod(modid = "mtb_gtclient", name = "MineTestBridge GT Client", version = GtClientMod.VERSION,
        dependencies = "after:minetestbridge;after:mtb_client;after:mtb_gt;after:gregtech;after:modularui2",
        acceptedMinecraftVersions = "[1.7.10]", acceptableRemoteVersions = "*")
public final class GtClientMod {
    public static final String VERSION = "0.2.0";
    public static final String OPEN = "gtclient.open";
    public static final String INSPECT = "gtclient.inspect";
    public static final String CLOSE = "gtclient.close";

    @SidedProxy(clientSide = "mtb.gtclient.visual.ClientSide", serverSide = "mtb.gtclient.server.ServerSide")
    public static Endpoint endpoint;

    public interface Endpoint {
        void register();
    }

    private static boolean present(String id, String version) {
        ModContainer mod = Loader.instance().getIndexedModList().get(id);
        return mod != null && version.equals(mod.getVersion());
    }

    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        if (present("mtb_client", VERSION) && present("gregtech", "5.09.54.279")
                && present("modularui2", "2.3.99-1.7.10")
                && (event.getSide().isClient() || (present("minetestbridge", VERSION) && present("mtb_gt", VERSION)))) {
            endpoint.register();
        }
    }
}
