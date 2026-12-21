package mtb.client.server;

import com.google.gson.JsonObject;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import mtb.client.visual.ClientChecks;

/** Simulated callbacks and authenticated reply order; no game, GL or network claims. */
public final class FrameBarrierChecks {
    private static void check(boolean value, String test) {
        if (!value) throw new AssertionError(test);
    }

    private static void reject(Runnable action) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("Invalid frame transition or receipt accepted");
    }

    private static JsonObject render(FrameBarrier barrier, long accepted, long start, long end, long tick)
            throws Exception {
        JsonObject command = Wire.decode(Wire.encode(barrier.command("sample")));
        JsonObject client = ClientChecks.render(command, accepted, start, end, tick);
        return Wire.decode(Wire.encode(client));
    }

    private static FrameBarrier start() throws Exception {
        FrameBarrier b = new FrameBarrier(new String[]{"viewer", "viewer2"}, 120);
        b.dispatch(5, 1000);
        check(!b.snapshot().has("frames") && !b.command("sample").has("releaseMs"), "warm-up only");
        reject(() -> b.dispatch(6, 1050));
        JsonObject warm = render(b, 1010, 1030, 1090, 20);
        b.received(1, warm, 8, 1150);
        JsonObject partial = b.snapshot();
        reject(() -> b.received(1, warm, 8, 1150));
        reject(() -> b.received(0, warm, 9, 1149));
        reject(() -> b.dispatch(9, 1200));
        // Slow first renderer becomes ready long after the second. Warm-ups need not overlap.
        b.received(0, render(b, 5000, 5200, 5300, 125), 92, 5350);
        check("waiting".equals(partial.getAsJsonObject("ready").getAsJsonObject("viewer")
                .get("state").getAsString()), "published progress stable");
        reject(() -> b.dispatch(92, 5350));
        reject(() -> b.dispatch(93, 5300));
        b.dispatch(93, 5400);
        check(b.command("sample").get("releaseMs").getAsLong() == 5900, "common future release");
        reject(b::overlap);
        return b;
    }

    public static void run() throws Exception {
        FrameBarrier b = start();
        JsonObject first = render(b, 5420, 5910, 6810, 150);
        for (String key : new String[]{"frames", "releaseMs", "acceptedMs", "startedMs", "endedMs",
                "clientTick", "framePhase", "clock"}) {
            JsonObject invalid = Wire.decode(Wire.encode(first));
            invalid.remove(key);
            reject(() -> b.received(0, invalid, 122, 6850));
        }
        for (long[] values : new long[][]{{119, 5900, 5910, 6810, 150}, {120, 5899, 5910, 6810, 150},
                {120, 5900, 5899, 6810, 150}, {120, 5900, 5910, 5909, 150},
                {120, 5900, 5910, 6900, 150}, {120, 5900, 5910, 6810, 125}}) {
            JsonObject invalid = Wire.decode(Wire.encode(first));
            int i = 0;
            for (String key : new String[]{"frames", "releaseMs", "startedMs", "endedMs", "clientTick"}) {
                invalid.addProperty(key, values[i++]);
            }
            reject(() -> b.received(0, invalid, 122, 6850));
        }
        b.received(0, first, 122, 6850);
        JsonObject partial = b.snapshot().getAsJsonObject("frames");
        check(!partial.has("signedOverlapMs") && !partial.has("completedTick")
                && partial.getAsJsonObject("viewer").get("startLagMs").getAsLong() == 10
                && !partial.getAsJsonObject("viewer2").has("frames"), "timeout preserves only known windows");
        b.received(1, render(b, 6050, 6100, 6900, 147), 124, 6950);
        check(b.overlap() == 710, "late receipt with positive overlap");
        check(!partial.has("signedOverlapMs"), "earlier snapshot not overwritten");
        reject(() -> b.dispatch(125, 7000));
        for (long gap : new long[]{0, 240}) {
            FrameBarrier failed = start();
            failed.received(0, first, 122, 6850);
            failed.received(1, render(failed, 6810 + gap, 6810 + gap, 7100 + gap, 158), 134, 7450);
            try {
                failed.overlap();
                throw new AssertionError("Disjoint or touching windows passed");
            } catch (ClientFailure expected) {
                check("NO_FRAME_OVERLAP".equals(expected.code), "preserve verdict");
            }
            JsonObject frame = failed.snapshot().getAsJsonObject("frames");
            check(frame.get("signedOverlapMs").getAsLong() == -gap
                    && frame.getAsJsonObject("viewer").get("startedMs").getAsLong() == 5910
                    && frame.getAsJsonObject("viewer").get("endedMs").getAsLong() == 6810
                    && frame.getAsJsonObject("viewer2").get("startedMs").getAsLong() == 6810 + gap
                    && frame.getAsJsonObject("viewer2").get("endedMs").getAsLong() == 7100 + gap,
                    "both actual windows retained");
            reject(() -> failed.dispatch(135, 7500));
        }
    }
}
