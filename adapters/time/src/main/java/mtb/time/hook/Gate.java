package mtb.time.hook;

/** Single-thread, one-shot permit. Used only by the dedicated server thread.
 * A missing END callback cannot accidentally renew the permit. */
public final class Gate {
    private static Thread loop;
    private static boolean pending, consumed, paced;
    private static int interval, hold;
    private static long issued, grants, lastDelay;

    private Gate() {}

    public static void enter() { loop=Thread.currentThread(); }
    public static boolean available() { return Thread.currentThread()==loop; }
    public static int maxRate() { return Boolean.getBoolean("mtb.time.gtnh") ? 3 : 10; }
    public static long grants() { return grants; }
    public static long lastDelay() { return lastDelay; }

    public static void arm(int rate, int holdMs) {
        if (!available() || pending || rate<1 || rate>maxRate() || holdMs<0 || holdMs>1000)
            throw new IllegalStateException("Invalid time window");
        interval=(50+rate-1)/rate;
        hold=holdMs;
        issued=System.nanoTime();
        pending=true;
    }

    public static void reset() { pending=false; paced=false; }

    // Tick just returned. Discard catch-up credit including any preceding pause.
    public static long residual(long normal) {
        boolean drop=pending || consumed;
        consumed=false;
        return drop ? 0 : normal;
    }

    // Keep the original Thread.sleep and outer loop so stop requests still run.
    public static long delay(long normal) {
        if (!pending) return normal;
        long work=(System.nanoTime()-issued)/1000000L;
        lastDelay=hold+Math.max(1L,interval-work);
        paced=true;
        return lastDelay;
    }

    // 51 is the minimum credit for exactly one iteration of while (credit > 50).
    public static long credit(long normal) {
        if (!pending || !paced) return normal;
        reset();
        grants++;
        consumed=true;
        return 51L;
    }
}
