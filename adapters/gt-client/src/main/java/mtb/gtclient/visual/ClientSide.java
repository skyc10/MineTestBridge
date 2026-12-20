package mtb.gtclient.visual;

import mtb.client.api.ClientExtensions;
import mtb.gtclient.GtClientMod;

public final class ClientSide implements GtClientMod.Endpoint {
    @Override public void register() {
        ClientExtensions.register("gtclient", FurnaceAction::new,
                GtClientMod.OPEN, GtClientMod.INSPECT, GtClientMod.CLOSE);
    }
}
