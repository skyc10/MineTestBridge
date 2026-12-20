package mtb.blueprint;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.IntFunction;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

/** Bounded samples and exhaustive counts, including every chunk with differences. */
public final class DifferenceLog {
    public enum Kind {
        MISSING("missing"), WRONG("wrong"), EXTRA("extra"), PRESERVED("preservedChanged"),
        UNLOADED("unloaded"), CHANGED("changed");

        private final String label;
        Kind(String label) { this.label = label; }
    }

    private static final Kind[] KINDS = Kind.values();
    private static final int LIMIT = 64;
    private static final class Counts {
        int total;
        final int[] types = new int[KINDS.length];
        JsonObject first;
        void add(Kind kind) {
            types[kind.ordinal()]++;
            total++;
        }
        void writeTo(JsonObject target) {
            target.addProperty("total", total);
            for (Kind kind : KINDS) target.addProperty(kind.label, types[kind.ordinal()]);
            if (first != null) target.add("firstDifference", first);
        }
    }

    private final Counts all = new Counts();
    private final Map<Long, Counts> byChunk = new LinkedHashMap<>();
    private final JsonArray differences = new JsonArray();
    private final IntFunction<String> display;
    private final VoxelPlan plan;
    private final int skip;

    public DifferenceLog(VoxelPlan plan, IntFunction<String> display, int skip) {
        this.plan = plan;
        this.display = display;
        this.skip = skip;
    }

    public void add(Kind kind, int offset, int x, int y, int z, int expected, int actual) {
        long key = ((long) (x >> 4) << 32) | ((z >> 4) & 0xffffffffL);
        Counts group = byChunk.computeIfAbsent(key, k -> new Counts());
        boolean sample = all.total >= skip && differences.size() < LIMIT;
        if (sample || group.first == null) {
            JsonObject detail = obj("kind", kind.label, "xyz", arr(x, y, z),
                    "local", arr(plan.x(offset), plan.y(offset), plan.z(offset)),
                    "expected", display.apply(expected), "actual", display.apply(actual));
            if (sample) differences.add(detail);
            if (group.first == null) group.first = detail;
            if (all.first == null) all.first = detail;
        }
        group.add(kind);
        all.add(kind);
    }

    public void writeTo(JsonObject result) {
        all.writeTo(result);
        result.addProperty("offset", skip);
        result.addProperty("verified", all.total == 0);
        result.addProperty("truncated", all.total > differences.size());
        if (all.total > skip + differences.size()) result.addProperty("nextOffset", skip + differences.size());
        result.add("differences", differences);
        JsonArray chunks = new JsonArray();
        for (Map.Entry<Long, Counts> entry : byChunk.entrySet()) {
            long key = entry.getKey();
            JsonObject group = obj("chunk", arr((int) (key >> 32), (int) key));
            entry.getValue().writeTo(group);
            chunks.add(group);
        }
        result.add("chunks", chunks);
    }
}
