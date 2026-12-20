package mtb.blueprint;

import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mtb.core.Problem;

/** Immutable row-major RLE. Holes have no material and are never implicit air writes. */
public final class VoxelPlan {
    public static final int MAX_VOLUME = 4194304;
    public static final int MAX_RUNS = 131072;
    private static final Pattern KEY = Pattern.compile("[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+");

    public final int width, height, depth, volume;
    public final String sourceSha256;
    private final String[] keys;
    private final int[] metas, counts, starts, ends, indexes;
    private int specified;

    private VoxelPlan(JsonObject data, int runCount) {
        fields(data, "size", "palette", "runs", "sourceSha256");
        JsonArray size = array(data.get("size"), 3, 3, "size");
        width = integer(size.get(0), 1, 4096, "width");
        height = integer(size.get(1), 1, 4096, "height");
        depth = integer(size.get(2), 1, 4096, "depth");
        if ((long) width * height * depth > MAX_VOLUME) {
            throw invalid("Plan volume exceeds " + MAX_VOLUME);
        }
        volume = width * height * depth;
        if (runCount > volume) throw invalid("More runs than cells");
        if (data.has("sourceSha256")) {
            sourceSha256 = string(data.get("sourceSha256"), "sourceSha256");
            if (!sourceSha256.matches("[0-9a-f]{64}")) throw invalid("Invalid declared source SHA-256");
        } else {
            sourceSha256 = null;
        }
        JsonArray palette = array(data.get("palette"), 1, 256, "palette");
        keys = new String[palette.size()];
        metas = new int[keys.length];
        counts = new int[keys.length];
        Set<String> seen = new HashSet<>();
        for (int i = 0; i < keys.length; i++) {
            if (!palette.get(i).isJsonObject()) throw invalid("Expected palette object");
            JsonObject entry = palette.get(i).getAsJsonObject();
            fields(entry, "block", "meta");
            String key = string(entry.get("block"), "block");
            if (key.length() > 160 || !KEY.matcher(key).matches()) throw invalid("Invalid material key");
            keys[i] = key;
            metas[i] = integer(entry.get("meta"), 0, 15, "meta");
            if (!seen.add(material(i))) throw invalid("Duplicate material " + material(i));
        }
        starts = new int[runCount];
        ends = new int[runCount];
        indexes = new int[runCount];
    }

    /** Decode one row segment at a time, so large requests can yield to the host. */
    public static final class Decoder {
        private final JsonArray runs;
        private final VoxelPlan plan;
        private int index;

        public Decoder(JsonObject data) {
            runs = array(data.get("runs"), 1, MAX_RUNS, "runs");
            plan = new VoxelPlan(data, runs.size());
        }

        public int position() { return index; }
        public int size() { return runs.size(); }

        public void advance() {
            if (index >= runs.size()) throw new IllegalStateException("Plan already decoded");
            JsonArray row = array(runs.get(index), 5, 5, "run");
            int y = integer(row.get(0), 0, plan.height - 1, "run.y");
            int z = integer(row.get(1), 0, plan.depth - 1, "run.z");
            int x = integer(row.get(2), 0, plan.width - 1, "run.x");
            int length = integer(row.get(3), 1, plan.width - x, "run.length");
            int material = integer(row.get(4), 0, plan.keys.length - 1, "run.material");
            int start = (y * plan.depth + z) * plan.width + x;
            if (index > 0 && start < plan.ends[index - 1]) {
                throw invalid("Overlapping or unsorted run " + index);
            }
            plan.starts[index] = start;
            plan.ends[index] = start + length;
            plan.indexes[index] = material;
            plan.counts[material] += length;
            plan.specified += length;
            index++;
        }

        public VoxelPlan result() {
            if (index != runs.size()) throw new IllegalStateException("Incomplete plan");
            for (int i = 0; i < plan.keys.length; i++) {
                if (plan.count(i) == 0) throw invalid("Unused palette entry " + i);
            }
            return plan;
        }
    }

    public int materials() { return keys.length; }
    public String key(int i) { return keys[i]; }
    public int meta(int i) { return metas[i]; }
    public String material(int i) { return keys[i] + "@" + metas[i]; }
    public int count(int i) { return counts[i]; }
    /** Zero-based occurrence in stable Y,Z,X order, for diagnosing exhausted supplies. */
    public int occurrence(int material, int ordinal) {
        if (ordinal < 0 || ordinal >= count(material)) throw invalid("Material occurrence outside plan");
        for (int i = 0; i < starts.length; i++) {
            if (indexes[i] != material) continue;
            int length = ends[i] - starts[i];
            if (ordinal < length) return starts[i] + ordinal;
            ordinal -= length;
        }
        throw new IllegalStateException("Plan material count mismatch");
    }
    public int specified() { return specified; }
    public int x(int offset) { return offset % width; }
    public int y(int offset) { return offset / (depth * width); }
    public int z(int offset) { return offset / width % depth; }

    /** Forward iterator. The sparse mode performs no work proportional to the holes. */
    public final class Cursor {
        private final boolean sparse;
        private int run;
        private int offset;

        public Cursor(boolean sparse) {
            this.sparse = sparse;
            offset = sparse ? starts[0] : 0;
        }

        public boolean hasCell() { return offset < volume; }
        public int offset() { return offset; }
        public int material() { return run < starts.length && starts[run] <= offset ? indexes[run] : -1; }

        public void advance() {
            offset++;
            if (run < ends.length && offset == ends[run]) {
                run++;
                if (sparse) offset = run < starts.length ? starts[run] : volume;
            }
        }
    }

    static Problem invalid(String message) { return new Problem("INVALID_BLUEPRINT", message); }

    private static void fields(JsonObject obj, String... allowed) {
        for (Map.Entry<String, JsonElement> field : obj.entrySet()) {
            boolean known = false;
            for (String name : allowed) known |= name.equals(field.getKey());
            if (!known) throw invalid("Unexpected plan field");
        }
    }

    private static String string(JsonElement value, String field) {
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isString()) {
            throw invalid("Expected string in " + field);
        }
        return value.getAsString();
    }

    public static JsonArray array(JsonElement value, int min, int max, String field) {
        if (value == null || !value.isJsonArray()) throw invalid("Expected array in " + field);
        JsonArray result = value.getAsJsonArray();
        if (result.size() < min || result.size() > max) throw invalid("Invalid length of " + field);
        return result;
    }

    public static int integer(JsonElement value, int min, int max, String field) {
        if (value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isNumber()) {
            String text = value.getAsString();
            if (text.length() <= 11) {
                try {
                    int n = Integer.parseInt(text);
                    if (n >= min && n <= max) return n;
                } catch (NumberFormatException ignored) {
                    // JsonPrimitive#getAsInt would truncate decimals and wrap oversized numbers.
                }
            }
        }
        throw invalid("Invalid integer in " + field + " (expected " + min + ".." + max + ")");
    }
}
