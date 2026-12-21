package mtb.client.visual;

import com.google.gson.JsonObject;
import java.util.Arrays;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;

/** Measures whole presentation intervals including frame throttling, not GPU-only costs. */
final class FrameSeries {
    private final long[] nanos;
    private final String phase;
    private final long acceptedMs, releaseMs;
    private long previous;
    private long total;
    private long peakBytes;
    private int count = -1;

    FrameSeries(int frames) {
        this(frames, null, 0, 0);
    }

    FrameSeries(JsonObject step, long now) {
        this((int) Wire.number(step.get("frames"), 1, 1800),
                step.has("framePhase") ? Wire.string(step, "framePhase") : null, now,
                step.has("releaseMs") ? Wire.number(step.get("releaseMs"), 1, Long.MAX_VALUE) : 0);
    }

    private FrameSeries(int frames, String phase, long acceptedMs, long releaseMs) {
        if (frames < 1 || frames > 1800) throw new IllegalArgumentException("Expected 1..1800 frame intervals");
        if ((phase != null && !"ready".equals(phase) && !"frames".equals(phase))
                || "frames".equals(phase) != (releaseMs != 0)) {
            throw new IllegalArgumentException("Invalid frame phase");
        }
        this.phase = phase;
        this.acceptedMs = acceptedMs;
        this.releaseMs = releaseMs;
        nanos = new long[frames];
    }

    boolean paired() { return phase != null; }

    // Wait only before the first baseline. Never skip or restart an interval after sampling starts.
    boolean eligible(long now, boolean worldReady) {
        if (!paired() || worldReady && now >= releaseMs) return true;
        if (count < 0) return false;
        throw new ClientFailure("CLIENT_RENDER", "World renderer or frame clock changed during paired sampling");
    }

    boolean mark(long now, long usedBytes) {
        if (count < 0) {
            count = 0;
        } else {
            long interval = now - previous;
            if (interval <= 0 || count == nanos.length) throw new IllegalStateException("Frame clock discontinuity");
            nanos[count++] = interval;
            total += interval;
        }
        peakBytes = Math.max(peakBytes, usedBytes);
        previous = now;
        return count == nanos.length;
    }

    JsonObject result() {
        if (count != nanos.length) throw new IllegalStateException("Incomplete frame sample");
        long[] sorted = nanos.clone();
        Arrays.sort(sorted);
        JsonObject summary = new JsonObject();
        summary.addProperty("unit", "ms");
        summary.addProperty("clock", "RenderTickEvent.END interval");
        summary.addProperty("frames", count);
        summary.addProperty("medianMs", (sorted[(count - 1) / 2] + sorted[count / 2]) / 2000000D);
        summary.addProperty("p95Ms", sorted[(int)Math.ceil(count * 0.95D) - 1] / 1000000D);
        summary.addProperty("maxMs", sorted[count - 1] / 1000000D);
        summary.addProperty("durationMs", total / 1000000D);
        summary.addProperty("meanFps", count * 1000000000D / total);
        summary.addProperty("peakHeapBytes", peakBytes);
        if (paired()) {
            summary.addProperty("framePhase", phase);
            summary.addProperty("acceptedMs", acceptedMs);
            if (releaseMs != 0) summary.addProperty("releaseMs", releaseMs);
        }
        return summary;
    }
}
