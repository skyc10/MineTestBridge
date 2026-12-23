package mtb.biotech;

import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.ModContainer;
import cpw.mods.fml.common.SidedProxy;
import cpw.mods.fml.common.event.FMLInitializationEvent;

@Mod(modid = "mtb_biotech", name = "MineTestBridge BioTech manual", version = BioTechMod.VERSION,
        dependencies = "after:minetestbridge;after:mtb_client;after:biotech;after:modularui2",
        acceptedMinecraftVersions = "[1.7.10]", acceptableRemoteVersions = "*")
public final class BioTechMod {
    public static final String VERSION = "1.0.0";
    public static final String TARGET = "0.2.0-preview.1";
    public static final String OPEN = "biotech.open";
    public static final String INSPECT = "biotech.inspect";
    public static final String TURN = "biotech.turn";
    public static final String CLOSE = "biotech.close";

    public interface Endpoint { void register(); }

    @SidedProxy(clientSide = "mtb.biotech.visual.ClientSide", serverSide = "mtb.biotech.server.ServerSide")
    public static Endpoint endpoint;

    private static boolean present(String id, String version) {
        ModContainer mod = Loader.instance().getIndexedModList().get(id);
        return mod != null && version.equals(mod.getVersion());
    }

    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        if (present("mtb_client", VERSION) && present("biotech", TARGET)
                && present("modularui2", "2.3.99-1.7.10")
                && (event.getSide().isClient() || present("minetestbridge", VERSION))) {
            endpoint.register();
        }
    }
}
