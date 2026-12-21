package mtb.biotech.visual;

import mtb.biotech.BioTechMod;
import mtb.client.api.ClientExtensions;

public final class ClientSide implements BioTechMod.Endpoint {
    @Override public void register() {
        ClientExtensions.register("biotech", ManualAction::new,
                BioTechMod.OPEN, BioTechMod.INSPECT, BioTechMod.TURN, BioTechMod.CLOSE);
    }
}
