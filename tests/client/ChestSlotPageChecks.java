package mtb.client.server;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.math.BigDecimal;
import mtb.client.Wire;

/** Synthetic client receipts. A live GUI requires a separate paired test. */
public final class ChestSlotPageChecks {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError("Unexpected single chest page comparison");
    }

    private static JsonObject slot(int index) {
        if (index < 0 || index >= 63) throw new AssertionError("Out of range server read");
        JsonObject row = new JsonObject();
        row.addProperty("slot", index);
        row.addProperty("local", index < 27 ? index : index < 54 ? index - 18 : index - 54);
        row.addProperty("player", index >= 27);
        row.addProperty("x", 8 + (index % 9) * 18);
        row.addProperty("y", index < 27 ? 18 + index / 9 * 18 : index < 54 ? 85 + (index - 27) / 9 * 18 : 143);
        row.addProperty("count", index == 0 ? 1 : 0);
        if (index == 0) {
            row.addProperty("item", "minecraft:stone");
            row.addProperty("meta", 0);
            row.addProperty("hasNbt", false);
        }
        return row;
    }

    private static JsonObject page(int offset, int limit) throws Exception {
        JsonObject c = new JsonObject();
        c.addProperty("windowId", 5);
        c.addProperty("activeSingleChest", true);
        c.addProperty("slotCount", 63);
        c.addProperty("offset", offset);
        c.addProperty("more", offset + limit < 63);
        JsonArray rows = new JsonArray();
        for (int i = offset; i < Math.min(offset + limit, 63); i++) rows.add(slot(i));
        c.add("slots", rows);
        return Wire.decode(Wire.encode(c));
    }

    private static void unavailable(JsonObject q, JsonObject client, String reason) {
        JsonObject r = ChestSlotPage.compare(q, client, 5, i -> { throw new AssertionError("Premature slot read"); });
        check("UNAVAILABLE".equals(r.get("state").getAsString()) && reason.equals(r.get("reason").getAsString()));
    }

    public static void run() throws Exception {
        JsonObject q = new JsonObject();
        JsonObject c = page(0, 32);
        JsonObject r = ChestSlotPage.compare(q, c, 5, ChestSlotPageChecks::slot);
        check("MATCH".equals(r.get("state").getAsString()) && r.get("checked").getAsInt() == 32);
        JsonObject first = c.getAsJsonArray("slots").get(0).getAsJsonObject();
        first.addProperty("count", new BigDecimal("1.00000000000000000000001"));
        c.getAsJsonArray("slots").get(1).getAsJsonObject().addProperty("x", 77);
        r = ChestSlotPage.compare(q, c, 5, ChestSlotPageChecks::slot);
        check("DIFFERENCE".equals(r.get("state").getAsString()) && r.get("differentSlots").getAsInt() == 2);
        JsonObject diff = r.getAsJsonObject("firstDifference");
        check(diff.get("slot").getAsInt() == 0 && "count".equals(diff.get("field").getAsString())
                && diff.getAsJsonObject("server").get("count").getAsInt() == 1);
        c = page(0, 32);
        c.getAsJsonArray("slots").get(1).getAsJsonObject().addProperty("slot", 0);
        unavailable(q, c, "INVALID_SLOT_ORDER");
        unavailable(q, page(0, 31), "INVALID_PAGE");
        c = page(0, 32);
        c.addProperty("activeSingleChest", "true");
        unavailable(q, c, "WRONG_WINDOW");
        c.addProperty("activeSingleChest", true);
        c.addProperty("windowId", 4);
        unavailable(q, c, "WRONG_WINDOW");
        q.addProperty("limit", 64);
        c = page(0, 64);
        r = ChestSlotPage.compare(q, c, 5, ChestSlotPageChecks::slot);
        check("MATCH".equals(r.get("state").getAsString()) && r.get("checked").getAsInt() == 63);
        q.addProperty("offset", 62);
        c = page(62, 64);
        r = ChestSlotPage.compare(q, c, 5, ChestSlotPageChecks::slot);
        check("MATCH".equals(r.get("state").getAsString()) && r.get("checked").getAsInt() == 1);
        c.getAsJsonArray("slots").get(0).getAsJsonObject().addProperty("local", 62);
        r = ChestSlotPage.compare(q, c, 5, ChestSlotPageChecks::slot);
        check("local".equals(r.getAsJsonObject("firstDifference").get("field").getAsString()));
        q.addProperty("offset", 63);
        unavailable(q, page(63, 64), "EMPTY_PAGE");
    }
}
