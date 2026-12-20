package mtb.forge;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Supplier;

/** Register from a mod's init event. No platform discovery by class name. */
public final class Adapters {
    static final Map<String, String> VERSIONS = new LinkedHashMap<>();
    static final Map<String, Supplier<? extends ForgeAdapter>> FACTORIES = new LinkedHashMap<>();

    private Adapters() {}

    public static synchronized void register(String namespace, String version,
            Supplier<? extends ForgeAdapter> factory, String... operations) {
        if (!namespace.matches("[a-z][a-z0-9_]{0,31}") || factory == null || version == null
                || VERSIONS.containsKey(namespace) || operations.length == 0) {
            throw new IllegalArgumentException("Invalid or duplicate MTB adapter " + namespace);
        }
        for (String op : operations) {
            if (!op.startsWith(namespace + ".") || FACTORIES.containsKey(op)) {
                throw new IllegalArgumentException("Invalid or duplicate adapter operation " + op);
            }
        }
        VERSIONS.put(namespace, version);
        for (String op : operations) FACTORIES.put(op, factory);
    }
}
