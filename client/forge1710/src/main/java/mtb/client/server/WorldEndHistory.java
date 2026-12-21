package mtb.client.server;

import com.google.gson.JsonObject;
import mtb.client.TickHistory;

/** Pair a single WORLD END observation with SERVER END by the native counter on the same thread.
 * Only detached scalar observations enter this class. The opening tick has no preceding listener. */
final class WorldEndHistory {
    private final TickHistory history = new TickHistory(TickHistory.SERVER_ROWS);
    private boolean started;
    private int firstCounter, lastCounter, bufferedCounter, callbacks;
    private long bufferedTime;
    private JsonObject buffered;
    private int missing, duplicate, mismatch, unreadable;

    void observe(int nativeTick, long worldTime, JsonObject state) {
        if (++callbacks != 1) return;
        bufferedCounter = nativeTick;
        bufferedTime = worldTime;
        buffered = state;
    }

    void commit(long tick, int nativeTick) {
        if (!started) {
            started = true;
            firstCounter = nativeTick;
        } else {
            JsonObject sample = null;
            if (callbacks == 0) missing++;
            else if (callbacks > 1) duplicate++;
            else if (bufferedCounter != nativeTick) mismatch++;
            else if (buffered == null || buffered.has("unavailable")) unreadable++;
            else sample = buffered;
            if (sample == null) {
                JsonObject absent = new JsonObject();
                absent.addProperty("unavailable", true);
                history.add(tick, -1, absent);
            } else {
                history.add(tick, bufferedTime, sample);
            }
        }
        lastCounter = nativeTick;
        callbacks = 0;
        buffered = null;
    }

    JsonObject snapshot() {
        JsonObject out = history.snapshot();
        out.addProperty("openingCounter", Integer.toUnsignedLong(firstCounter));
        out.addProperty("lastCounter", Integer.toUnsignedLong(lastCounter));
        JsonObject gaps = new JsonObject();
        gaps.addProperty("missing", missing);
        gaps.addProperty("duplicate", duplicate);
        gaps.addProperty("mismatch", mismatch);
        gaps.addProperty("unreadable", unreadable);
        out.add("gaps", gaps);
        return out;
    }
}
