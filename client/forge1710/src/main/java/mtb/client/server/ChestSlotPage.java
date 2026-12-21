package mtb.client.server;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import java.util.Map;
import java.util.function.IntFunction;
import mtb.client.Wire;

/** Match only the requested page, never an index or length supplied by the remote client. */
final class ChestSlotPage {
    private ChestSlotPage() {}

    static JsonObject unavailable(String reason) {
        JsonObject out = new JsonObject();
        out.addProperty("state", "UNAVAILABLE");
        out.addProperty("reason", reason);
        return out;
    }

    private static boolean number(JsonObject object, String field, int value) {
        JsonElement element = object.get(field);
        return element != null && element.isJsonPrimitive() && element.getAsJsonPrimitive().isNumber()
                && Integer.toString(value).equals(element.getAsString());
    }

    static JsonObject compare(JsonObject request, JsonObject client, int window, IntFunction<JsonObject> read) {
        int offset = request.has("offset") ? (int) Wire.number(request.get("offset"), 0, 1000000) : 0;
        int limit = request.has("limit") ? (int) Wire.number(request.get("limit"), 1, 64) : 32;
        if (window < 1 || window > 255 || !number(client, "windowId", window)
                || !new JsonPrimitive(true).equals(client.get("activeSingleChest"))) {
            return unavailable("WRONG_WINDOW");
        }
        if (offset >= 63) return unavailable("EMPTY_PAGE");
        int length = Math.min(63 - offset, limit);
        if (!number(client, "slotCount", 63) || !number(client, "offset", offset)
                || !new JsonPrimitive(offset + length < 63).equals(client.get("more"))
                || !client.has("slots") || !client.get("slots").isJsonArray()
                || client.getAsJsonArray("slots").size() != length) return unavailable("INVALID_PAGE");
        JsonArray rows = client.getAsJsonArray("slots");
        for (int i = 0; i < length; i++) {
            if (!rows.get(i).isJsonObject() || !number(rows.get(i).getAsJsonObject(), "slot", offset + i)) {
                return unavailable("INVALID_SLOT_ORDER");
            }
        }
        JsonObject result = new JsonObject();
        result.addProperty("offset", offset);
        result.addProperty("checked", length);
        int changed = 0;
        for (int i = 0; i < length; i++) {
            JsonObject server = read.apply(offset + i);
            JsonObject row = rows.get(i).getAsJsonObject();
            String field = mismatch(server, row);
            if (field == null || ++changed > 1) continue;
            JsonObject first = new JsonObject();
            first.addProperty("slot", offset + i);
            first.addProperty("field", field);
            first.add("server", server);
            result.add("firstDifference", first);
        }
        result.addProperty("differentSlots", changed);
        result.addProperty("state", changed == 0 ? "MATCH" : "DIFFERENCE");
        return result;
    }

    private static String mismatch(JsonObject server, JsonObject row) {
        for (Map.Entry<String,JsonElement> entry : server.entrySet()) {
            JsonElement value = row.get(entry.getKey());
            // Wire numbers are BigDecimal. Gson's numeric equals can lose precision via double.
            if (value == null || !value.isJsonPrimitive()
                    || !entry.getValue().toString().equals(value.toString())) return entry.getKey();
        }
        return server.entrySet().size() == row.entrySet().size() ? null : "extraFields";
    }
}
