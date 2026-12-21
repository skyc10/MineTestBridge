package mtb.biotech.server;

import mtb.biotech.BioTechMod;
import mtb.forge.Adapters;

public final class ServerSide implements BioTechMod.Endpoint {
    @Override public void register() {
        Adapters.register("biotech", BioTechMod.VERSION, ManualAdapter::new,
                BioTechMod.OPEN, BioTechMod.INSPECT, BioTechMod.TURN, BioTechMod.CLOSE);
    }
}
