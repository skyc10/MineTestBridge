package mtb.client.server;

import com.google.gson.JsonObject;
import java.util.Arrays;
import mtb.client.api.ClientFailure;

/** Pure decision rules for dual network sessions. Timestamps are from the same host only. */
public final class ParallelChecks {
    private ParallelChecks() {}

    public static boolean distinct(String a, String b) {
        return ("viewer".equals(a) && "viewer2".equals(b)) || ("viewer2".equals(a) && "viewer".equals(b));
    }

    public static long overlap(long start, long end, long leftStart, long leftEnd, long rightStart, long rightEnd) {
        long common = Math.min(leftEnd, rightEnd) - Math.max(leftStart, rightStart);
        if (start <= 0 || Math.min(leftStart, rightStart) < start || Math.max(leftEnd, rightEnd) > end || common <= 0) {
            throw new ClientFailure("NO_FRAME_OVERLAP", "The clients did not report overlapping frame samples");
        }
        return common;
    }

    public static int winner(int[] initial, int[] observed) {
        int a = observed[0] - initial[0], b = observed[1] - initial[1];
        if (initial[2] == 1 && observed[2] == 0) {
            if (a == 1 && b == 0) return 0;
            if (a == 0 && b == 1) return 1;
        }
        throw new ClientFailure("TRANSFER_UNCONFIRMED", "Expected one winner and exactly one stone conserved");
    }

    public static final class Ticks {
        private long[] values = new long[128];
        private int n;

        public void add(long ns) {
            if (ns <= 0 || n >= 72000) throw new ClientFailure("TICK_TIMING", "Missing server tick timing");
            if (n == values.length) values = Arrays.copyOf(values, values.length * 2);
            values[n++] = ns;
        }

        public JsonObject report() {
            if (n == 0) throw new ClientFailure("TICK_TIMING", "No completed server ticks");
            long[] sorted = Arrays.copyOf(values, n);
            Arrays.sort(sorted);
            double sum = 0;
            for (long value : sorted) sum += value;
            JsonObject data = new JsonObject();
            data.addProperty("clock", "MinecraftServer.tickTimeArray");
            data.addProperty("samples", n);
            data.addProperty("meanMspt", sum / n / 1e6);
            data.addProperty("p95Mspt", sorted[(int) Math.ceil(n * .95D) - 1] / 1e6);
            data.addProperty("maxMspt", sorted[n - 1] / 1e6);
            return data;
        }
    }
}
