package mtb.client.server;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

/** Detached callbacks, including missing events and a signed tick counter rollover. */
public final class WorldEndChecks {
    private static void check(boolean value, String test) {
        if (!value) throw new AssertionError(test);
    }

    private static JsonObject state(int count) {
        JsonObject state = new JsonObject();
        state.addProperty("slot0", count);
        return state;
    }

    public static void run() {
        WorldEndHistory h = new WorldEndHistory();
        h.commit(200, -2);
        JsonObject opened = h.snapshot();
        check(opened.get("samples").getAsInt() == 0, "no inferred world sample at open");
        h.observe(-1, 45, state(1));
        h.commit(201, -1);
        h.observe(0, 46, state(1));
        h.commit(202, 0);
        h.commit(203, 1);
        h.observe(2, 48, state(0));
        h.observe(2, 48, state(0));
        h.commit(204, 2);
        h.observe(2, 48, state(0));
        h.commit(205, 3);
        JsonObject invalid = new JsonObject();
        invalid.addProperty("unavailable", true);
        h.observe(4, 50, invalid);
        h.commit(206, 4);
        h.observe(5, 51, state(0));
        h.commit(207, 5);
        JsonObject out = h.snapshot();
        check(out.get("openingCounter").getAsLong() == 4294967294L && out.get("lastCounter").getAsInt() == 5,
                "unsigned counter");
        check(out.get("samples").getAsInt() == 7 && opened.get("samples").getAsInt() == 0, "stable snapshots");
        for (String gap : new String[]{"missing", "duplicate", "mismatch", "unreadable"}) {
            check(out.getAsJsonObject("gaps").get(gap).getAsInt() == 1, gap);
        }
        JsonArray rows = out.getAsJsonArray("runs");
        check(rows.size() == 3 && rows.get(0).getAsJsonObject().get("last").getAsLong() == 202, "paired prefix");
        JsonObject bad = rows.get(1).getAsJsonObject();
        check(bad.getAsJsonObject("state").get("unavailable").getAsBoolean()
                && bad.get("first").getAsInt() == 203 && bad.get("last").getAsInt() == 206
                && bad.get("worldFirst").getAsInt() == -1 && bad.get("worldLast").getAsInt() == -1, "no stale samples");
        check(rows.get(2).getAsJsonObject().get("worldFirst").getAsInt() == 51, "recovery after gap");
        for (int i = 1; i <= 80; i++) {
            h.observe(5 + i, 51 + i, state(i % 2));
            h.commit(207 + i, 5 + i);
        }
        check(h.snapshot().getAsJsonArray("runs").size() == 32 && h.snapshot().get("omittedTicks").getAsInt() == 51,
                "bounded rows");
    }
}
