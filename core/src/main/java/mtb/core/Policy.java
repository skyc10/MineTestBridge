package mtb.core;

import com.google.gson.*;
import java.util.*;

import static mtb.core.Json.*;

/** Operator-owned upper bounds, independent of the platform and any scenario. */
public final class Policy {
    public static final JsonObject CEILING = obj("ticks", 72000, "seconds", 3600,
            "maxBlocks", 4194304, "maxChunks", 256);
    private final int[] min, max;
    private final JsonObject limits;
    private final Map<String, JsonObject> roles = new LinkedHashMap<>();
    private final Set<String> writable = new HashSet<>();
    public final String session;
    public final boolean writes;

    public Policy(JsonObject config, String session, boolean enableWrites) {
        this.session = session;
        this.writes = enableWrites && flag(config, "writes");
        min = pos(config.getAsJsonObject("bounds"), "min");
        max = pos(config.getAsJsonObject("bounds"), "max");
        for (int i = 0; i < 3; i++) {
            if (min[i] > max[i] || min[i] < -30000000 || max[i] > 30000000)
                throw new IllegalArgumentException("Invalid test bounds");
        }
        limits = config.getAsJsonObject("limits");
        budgets(limits, CEILING);
        for (JsonElement role : config.getAsJsonArray("actors")) {
            JsonObject entry = role.getAsJsonObject();
            String id = str(entry, "id", "");
            if (!Contract.id(id) || roles.put(id, entry) != null)
                throw new IllegalArgumentException("Invalid role");
        }
        for (JsonElement key : config.getAsJsonArray("writable")) writable.add(key.getAsString());
    }

    public JsonObject describe() {
        return obj("protocol", Contract.VERSION, "worldSession", session, "writes", writes,
                "bounds", obj("min", min, "max", max), "limits", limits,
                "actors", roles.values(), "writable", new TreeSet<>(writable));
    }

    public void check(int x, int y, int z) {
        if (x < min[0] || x > max[0] || y < min[1] || y > max[1] || z < min[2] || z > max[2])
            throw new Problem("OUT_OF_BOUNDS", "Outside the permitted test volume", x, y, z);
    }

    public void budgets(JsonObject requested) { budgets(requested, limits); }

    private static void budgets(JsonObject requested, JsonObject upper) {
        if (requested == null || requested.entrySet().size() != 4)
            throw new Problem("BUDGET_EXCEEDED", "Expected four positive limits");
        for (Map.Entry<String,JsonElement> cap : upper.entrySet()) {
            int v = integer(requested.get(cap.getKey()));
            if (v <= 0 || v > integer(cap.getValue()))
                throw new Problem("BUDGET_EXCEEDED", "Invalid " + cap.getKey());
        }
    }

    public boolean recognized(String id, String kind) {
        JsonObject role = roles.get(id);
        if (role == null) return false;
        for (JsonElement k : role.getAsJsonArray("kinds")) if (kind.equals(k.getAsString())) return true;
        return false;
    }

    public boolean allowed(String id) { return writes && roles.containsKey(id) && flag(roles.get(id), "write"); }
    public boolean writable(String key) { return writes && writable.contains(key); }
}
