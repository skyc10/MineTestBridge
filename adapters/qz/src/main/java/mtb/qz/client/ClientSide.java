package mtb.qz.client;

import mtb.qz.QzMod;

public final class ClientSide implements QzMod.Endpoint {
    @Override public void register() {
        QzAction.register();
    }
}
