package mtb.gtclient.server;

import mtb.forge.Adapters;
import mtb.gtclient.GtClientMod;

/** The registration itself is deferred until the optional dependencies have been checked. */
public final class ServerSide implements GtClientMod.Endpoint {
    @Override public void register() {
        Adapters.register("gtclient", GtClientMod.VERSION, FurnaceAdapter::new,
                GtClientMod.OPEN, GtClientMod.INSPECT, GtClientMod.CLOSE);
    }
}
