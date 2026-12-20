package mtb.qz;

import cpw.mods.fml.common.Loader;

public final class ServerSide implements QzMod.Endpoint {
    @Override public void register() {
        if (Loader.isModLoaded("minetestbridge")) QzAdapter.register();
    }
}
