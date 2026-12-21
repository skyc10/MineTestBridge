package mtb.qz;

import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.ModContainer;
import cpw.mods.fml.common.SidedProxy;
import cpw.mods.fml.common.event.FMLInitializationEvent;

/** Separate optional JAR. A missing host must not prevent ordinary MTB scenarios. */
@Mod(modid = "mtb_qz", name = "MineTestBridge Qz", version = "0.4.0",
        dependencies = "after:minetestbridge;after:mtb_client;after:qz_architect", acceptableRemoteVersions = "*")
public final class QzMod {
    @SidedProxy(clientSide = "mtb.qz.client.ClientSide", serverSide = "mtb.qz.ServerSide")
    public static Endpoint endpoint;

    public interface Endpoint {
        void register();
    }

    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        ModContainer host = Loader.instance().getIndexedModList().get("qz_architect");
        if (host != null && "0.1.0-beta3".equals(host.getVersion()) && Loader.isModLoaded("mtb_client")) {
            endpoint.register();
        }
    }
}
