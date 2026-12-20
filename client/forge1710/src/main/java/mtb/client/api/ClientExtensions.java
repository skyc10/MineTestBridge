package mtb.client.api;

import java.util.HashMap;
import java.util.Map;
import java.util.function.Supplier;

/** Register from trusted local mod code during client initialisation only. */
public final class ClientExtensions {
    private static final Map<String, Supplier<? extends ClientAction>> FACTORIES = new HashMap<>();

    private ClientExtensions() {}

    public static synchronized void register(String namespace, Supplier<? extends ClientAction> factory,
                                             String... operations) {
        if (namespace == null || !namespace.matches("[a-z][a-z0-9_]{0,31}") || "client".equals(namespace)
                || factory == null || operations.length == 0) {
            throw new IllegalArgumentException("Invalid client extension");
        }
        for (String op : operations) {
            if (op == null || !op.startsWith(namespace + ".") || !op.matches("[a-z][A-Za-z0-9_.]{1,63}")
                    || FACTORIES.containsKey(op)) throw new IllegalArgumentException("Invalid client operation");
        }
        for (String op : operations) FACTORIES.put(op, factory);
    }

    public static synchronized ClientAction create(String op) {
        Supplier<? extends ClientAction> factory = FACTORIES.get(op);
        if (factory == null) throw new ClientFailure("UNSUPPORTED", "Client extension is not installed");
        return factory.get();
    }
}
