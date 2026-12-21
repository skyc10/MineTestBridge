package mtb.core;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import static mtb.core.Json.*;

/** Consecutive end-of-tick observations. A threshold stops only this observation. */
public final class TickTrace {
    public static final int MAX_SAMPLES = 1201;
    private final int requested;
    private final long threshold;
    private final JsonArray rows = new JsonArray();
    private long firstTick, lastTick, firstNs, lastNs, maxGap, lastWorld;
    private int lastServer, anomalies;
    private boolean stopped;

    public TickTrace(int count, int stopAtGapMs) {
        if (count < 2 || count > MAX_SAMPLES || stopAtGapMs < 0 || stopAtGapMs > 60000)
            throw new Problem("INVALID_ARGUMENT", "Invalid clock window");
        requested = count;
        threshold = stopAtGapMs * 1000000L;
    }

    public boolean add(long tick, int server, long world, long nanos) {
        boolean initial = rows.size() == 0;
        if (tick < 0 || stopped || rows.size() >= requested || (!initial && tick != lastTick + 1)) {
            Problem failure = new Problem("OBSERVATION_GAP", "Expected consecutive bridge ticks");
            failure.details.add("progress", progress());
            failure.details.addProperty("observedTick", tick);
            throw failure;
        }
        long gap = initial ? 0 : nanos - lastNs;
        if (gap < 0) throw new Problem("INVALID_OBSERVATION", "Monotonic clock moved backwards");
        if (initial) {
            firstNs = nanos;
            firstTick = tick;
        } else {
            // The underlying signed 32-bit server counter may wrap.
            if (server != lastServer + 1 || world != lastWorld + 1) anomalies++;
            maxGap = Math.max(maxGap, gap);
            stopped = threshold > 0 && gap >= threshold;
        }
        rows.add(obj("tick",tick,"serverTick",server,"worldTick",world,"elapsedNs",nanos-firstNs));
        lastTick = tick;
        lastServer = server;
        lastWorld = world;
        lastNs = nanos;
        return stopped || rows.size() == requested;
    }

    public JsonObject progress() {
        return obj("requested",requested,"count",rows.size(),"firstTick",firstTick,"lastTick",lastTick,
                "elapsedNs",lastNs-firstNs,"maxGapNs",maxGap,"discontinuities",anomalies);
    }

    public JsonObject result() {
        if (!stopped && rows.size() != requested) throw new Problem("INCOMPLETE_SERIES","Missing clock sample");
        JsonObject data = progress();
        data.addProperty("stopReason", stopped ? "GAP" : "COMPLETE");
        data.addProperty("mode","real_ticks");
        data.add("samples", rows);
        return data;
    }
}
