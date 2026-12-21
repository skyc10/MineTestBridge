package mtb.client;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Bounded, run-length encoded END ticks. Input states are detached and immutable after insertion. */
public final class TickHistory {
    public static final int CLIENT_ROWS = 16;
    public static final int SERVER_ROWS = 32;
    private static final Set<String> FIELDS = new HashSet<>(Arrays.asList(
            "acceptedTick", "replyTick", "openCallTick", "clickTick", "closeCallTick", "beforeClick", "afterClick",
            "observations", "samples", "omittedTicks", "runs", "first", "last", "worldFirst", "worldLast", "state",
            "windowId", "cursorOccupied", "playerStone", "slot0", "cachedSlot0", "canClick",
            "chestGui", "guiInits", "unavailable",
            "slotTrace", "initial", "callbacks", "changes", "tick", "localClick", "omittedChanges"));
    private final int limit;
    private final List<Run> runs = new ArrayList<>();
    private int sampled;
    private int dropped;

    private static final class Run {
        final long first, worldFirst;
        final JsonObject state;
        long last, worldLast;

        Run(long tick, long world, JsonObject state) {
            first = last = tick;
            worldFirst = worldLast = world;
            this.state = state;
        }

        JsonObject snapshot() {
            JsonObject row = new JsonObject();
            row.addProperty("first", first);
            row.addProperty("last", last);
            row.addProperty("worldFirst", worldFirst);
            row.addProperty("worldLast", worldLast);
            row.add("state", state);
            return row;
        }
    }

    public TickHistory(int limit) {
        if (limit != CLIENT_ROWS && limit != SERVER_ROWS) throw new IllegalArgumentException("Invalid timeline size");
        this.limit = limit;
    }

    // Restrict supplemental client data before retaining it. Only numeric / boolean observations are permitted.
    // A malformed or legacy diagnostic never changes the outcome of an inventory transaction.
    public static boolean validTrace(JsonElement trace) {
        if (trace == null || !trace.isJsonObject()) return false;
        JsonObject obj = trace.getAsJsonObject();
        return obj.has("acceptedTick") && obj.has("replyTick") && obj.has("observations")
                && validate(trace, 0) && trace.toString().length() <= 8192;
    }

    private static boolean validate(JsonElement value, int depth) {
        if (depth > 6) return false;
        if (value.isJsonObject()) {
            for (Map.Entry<String,JsonElement> field : value.getAsJsonObject().entrySet()) {
                if (!FIELDS.contains(field.getKey()) || !validate(field.getValue(), depth + 1)) return false;
            }
        } else if (value.isJsonArray()) {
            if (value.getAsJsonArray().size() > CLIENT_ROWS) return false;
            for (JsonElement element : value.getAsJsonArray()) {
                if (!validate(element, depth + 1)) return false;
            }
        } else if (value.isJsonPrimitive() && value.getAsJsonPrimitive().isNumber()) {
            try { Wire.number(value, -1, Long.MAX_VALUE); }
            catch (IllegalArgumentException | ArithmeticException e) { return false; }
        } else if (!value.isJsonPrimitive() || !value.getAsJsonPrimitive().isBoolean()) return false;
        return true;
    }

    public void add(long tick, long world, JsonObject state) {
        Run tail = runs.isEmpty() ? null : runs.get(runs.size() - 1);
        if (tail != null && tick <= tail.last) throw new IllegalArgumentException("Non-increasing tick");
        sampled++;
        if (tail != null && tick == tail.last + 1 && tail.state.equals(state)) {
            tail.last = tick;
            tail.worldLast = world;
            return;
        }
        if (runs.size() == limit) {
            Run removed = runs.remove(limit / 2);
            dropped += (int) (removed.last - removed.first + 1);
        }
        runs.add(new Run(tick, world, state));
    }

    public JsonObject latest() {
        return runs.isEmpty() ? null : runs.get(runs.size() - 1).snapshot();
    }

    public JsonObject snapshot() {
        JsonArray rows = new JsonArray();
        for (Run row : runs) rows.add(row.snapshot());
        JsonObject result = new JsonObject();
        result.addProperty("samples", sampled);
        result.addProperty("omittedTicks", dropped);
        result.add("runs", rows);
        return result;
    }
}
