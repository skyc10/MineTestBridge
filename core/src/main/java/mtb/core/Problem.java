package mtb.core;

import com.google.gson.JsonObject;

/** An expected, machine-readable refusal. Only bounded diagnostic details cross the bridge. */
public final class Problem extends RuntimeException {
    public final String code;
    public final int[] xyz;
    public final JsonObject details = new JsonObject();

    public Problem(String code, String message) {
        this(code, message, null);
    }

    public Problem(String code, String message, int x, int y, int z) {
        this(code, message, new int[] {x, y, z});
    }

    public Problem(String code, String message, int[] xyz) {
        super(message);
        this.code = code;
        this.xyz = xyz;
    }

    public JsonObject difference(String step) {
        JsonObject out = Json.obj("step", step, "code", code, "message", getMessage());
        if (xyz != null) out.add("xyz", Json.value(xyz));
        details.entrySet().forEach(e -> out.add(e.getKey(), e.getValue()));
        return out;
    }
}
