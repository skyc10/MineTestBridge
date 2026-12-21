package mtb.client.server;

import com.google.gson.JsonObject;
import mtb.client.Wire;

/** Server-thread barrier for two loopback renderers sharing this host's wall clock. */
final class FrameBarrier {
    static final int WARMUP = 8;
    static final long LEAD_MS = 500;
    private final String[] names;
    private final int requested;
    private Round ready, frames, current;

    FrameBarrier(String[] names, int requested) {
        this.names = names.clone();
        this.requested = requested;
    }

    void dispatch(long tick, long now) {
        if (ready == null) {
            current = ready = new Round("ready", WARMUP, tick, now, 0);
        } else {
            if (frames != null || !ready.complete() || tick <= ready.completedTick || now < ready.completedMs) {
                throw new IllegalArgumentException("Expected both warm-up replies and a later server tick");
            }
            current = frames = new Round("frames", requested, tick, now, Math.addExact(now, LEAD_MS));
        }
    }

    JsonObject command(String id) {
        JsonObject step = new JsonObject();
        step.addProperty("id", id);
        step.addProperty("op", "client.frames");
        step.addProperty("frames", current.count);
        step.addProperty("framePhase", current.phase);
        if (current == frames) step.addProperty("releaseMs", frames.releaseMs);
        return step;
    }

    void received(int actor, JsonObject client, long tick, long now) {
        Round r = current;
        JsonObject other = r.receipts[1 - actor];
        if (other != null && (tick < other.get("replyTick").getAsLong() || now < other.get("replyMs").getAsLong())) {
            throw new IllegalArgumentException("Server clock changed during paired sampling");
        }
        if (r.receipts[actor] != null || tick <= r.dispatchedTick || !r.phase.equals(Wire.string(client, "framePhase"))
                || !"RenderTickEvent.END interval".equals(Wire.string(client, "clock"))) {
            throw new IllegalArgumentException("Unexpected frame receipt");
        }
        long count = Wire.number(client.get("frames"), r.count, r.count);
        long accepted = Wire.number(client.get("acceptedMs"), r.dispatchedMs, now);
        long start = Wire.number(client.get("startedMs"), Math.max(accepted, r.releaseMs), now);
        long end = Wire.number(client.get("endedMs"), start, now);
        long clientTick = Wire.number(client.get("clientTick"), 1, Long.MAX_VALUE);
        JsonObject row = new JsonObject();
        if (r == frames) {
            Wire.number(client.get("releaseMs"), r.releaseMs, r.releaseMs);
            if (clientTick <= ready.receipts[actor].get("clientTick").getAsLong()) {
                throw new IllegalArgumentException("Stale measurement");
            }
            row.addProperty("startLagMs", start - r.releaseMs);
        }
        row.addProperty("state", "complete");
        row.addProperty("frames", count);
        row.addProperty("acceptedMs", accepted);
        row.addProperty("startedMs", start);
        row.addProperty("endedMs", end);
        row.addProperty("clientTick", clientTick);
        row.addProperty("replyTick", tick);
        row.addProperty("replyMs", now);
        r.receipts[actor] = row; // Complete before publishing. Never mutate a published receipt.
        if (r.complete()) {
            r.completedTick = tick;
            r.completedMs = now;
        }
    }

    long overlap() {
        if (frames == null || !frames.complete()) throw new IllegalArgumentException("Missing measurement");
        return ParallelChecks.overlap(frames.releaseMs, frames.completedMs,
                frames.start(0), frames.end(0), frames.start(1), frames.end(1));
    }

    JsonObject snapshot() {
        JsonObject out = new JsonObject();
        out.addProperty("version", 1);
        out.addProperty("requestedFrames", requested);
        out.addProperty("warmupFrames", WARMUP);
        out.addProperty("leadMs", LEAD_MS);
        if (ready != null) out.add("ready", ready.snapshot(names));
        if (frames != null) out.add("frames", frames.snapshot(names));
        return out;
    }

    private static final class Round {
        final String phase;
        final int count;
        final long dispatchedTick, dispatchedMs, releaseMs;
        final JsonObject[] receipts = new JsonObject[2];
        long completedTick, completedMs;

        Round(String phase, int count, long tick, long now, long releaseMs) {
            this.phase = phase;
            this.count = count;
            this.dispatchedTick = tick;
            this.dispatchedMs = now;
            this.releaseMs = releaseMs;
        }

        boolean complete() { return receipts[0] != null && receipts[1] != null; }
        long start(int i) { return receipts[i].get("startedMs").getAsLong(); }
        long end(int i) { return receipts[i].get("endedMs").getAsLong(); }

        JsonObject snapshot(String[] names) {
            JsonObject row = new JsonObject();
            row.addProperty("dispatchedTick", dispatchedTick);
            row.addProperty("dispatchedMs", dispatchedMs);
            if (releaseMs != 0) row.addProperty("releaseMs", releaseMs);
            for (int i = 0; i < 2; i++) {
                JsonObject reply = receipts[i];
                if (reply == null) {
                    reply = new JsonObject();
                    reply.addProperty("state", "waiting");
                }
                row.add(names[i], reply);
            }
            if (complete()) {
                row.addProperty("completedTick", completedTick);
                row.addProperty("completedMs", completedMs);
                if (releaseMs != 0) {
                    row.addProperty("signedOverlapMs", Math.min(end(0), end(1)) - Math.max(start(0), start(1)));
                }
            }
            return row;
        }
    }
}
