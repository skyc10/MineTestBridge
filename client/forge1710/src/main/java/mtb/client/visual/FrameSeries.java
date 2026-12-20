package mtb.client.visual;

import com.google.gson.JsonObject;
import java.util.Arrays;

/** Measures whole presentation intervals including frame throttling, not GPU-only costs. */
final class FrameSeries {
    private final long[] nanos;
    private long previous;
    private long total;
    private long peakBytes;
    private int count = -1;

    FrameSeries(int frames) {
        if (frames < 1 || frames > 1800) throw new IllegalArgumentException("Expected 1..1800 frame intervals");
        nanos = new long[frames];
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
        return summary;
    }
}
