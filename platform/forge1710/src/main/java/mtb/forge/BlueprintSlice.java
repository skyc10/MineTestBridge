package mtb.forge;

/** Bounded work on one real game tick. Never requests a tick or grants extra operation budget. */
final class BlueprintSlice {
    static final String PROPERTY = "mtb.blueprint.throughput";
    static final int WRITE_LIMIT = 512;
    private static final long DEFAULT_NS = 3_000_000L;
    private static final long BUSY_NS = 35_000_000L;
    private static final long RELAX_NS = 25_000_000L;
    private static final int RAMP_TICKS = 5;

    final boolean enabled;
    private int quiet;
    private boolean widened;
    long limitNs = DEFAULT_NS;
    int cells = 8192;
    int widerTicks, reductions;

    BlueprintSlice(boolean enabled) {
        this.enabled = enabled;
    }

    /** Forge 1.7.10 updates tickTimeArray BEFORE ServerTickEvent.END. Account for our own END work.
     * Other END handlers are not included. Missing or non-contiguous history never widens the slice. */
    static long load(long previous, long lastWork, long current, boolean consecutive, int players) {
        if (players != 0 || !consecutive || previous <= 0 || lastWork < 0 || current <= 0
                || previous > Long.MAX_VALUE - lastWork) return 0L;
        return Math.max(previous + lastWork, current);
    }

    /** Stay conservative if a sample is absent. */
    void begin(long previousTickNs) {
        if (!enabled) return;
        if (previousTickNs <= 0 || previousTickNs >= BUSY_NS) {
            if (widened) reductions++;
            quiet = 0;
            widened = false;
        } else if (!widened) {
            quiet = previousTickNs < RELAX_NS ? quiet + 1 : 0;
            widened = quiet >= RAMP_TICKS;
        }
        limitNs = widened ? 12_000_000L : DEFAULT_NS;
        cells = widened ? 32768 : 8192;
        if (widened) widerTicks++;
    }

    boolean more(int visits, int writes, long elapsedNs) {
        return visits < cells && writes < WRITE_LIMIT && elapsedNs < limitNs;
    }
}
