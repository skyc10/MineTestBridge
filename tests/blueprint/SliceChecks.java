package mtb.forge;

/** Exercise the real slice policy with a deterministic clock. No block or game result is simulated. */
public final class SliceChecks {
    private static void expect(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }

    private static int blocks(boolean enabled, int total, int nanosPerVisit, boolean writes) {
        BlueprintSlice slice = new BlueprintSlice(enabled);
        int cursor = 0, ticks = 0;
        long previous = 7_000_000;
        while (cursor < total) {
            slice.begin(previous);
            int work = 0;
            do {
                cursor++;
                work++;
            } while (cursor < total && slice.more(work, writes ? work : 0, (long) work * nanosPerVisit));
            expect(work <= (writes ? 512 : enabled ? 32768 : 8192), "hard operations bound");
            previous = 7_000_000L + (long) work * nanosPerVisit;
            ticks++;
        }
        expect(cursor == total, "no lost visits");
        return ticks;
    }

    public static void main(String[] args) {
        expect(BlueprintSlice.load(23, 14, 5, true, 0) == 37, "previous END included");
        expect(BlueprintSlice.load(23, 14, 42, true, 0) == 42, "react to current busy tick");
        expect(BlueprintSlice.load(23, 14, 5, false, 0) == 0, "gap in feedback");
        expect(BlueprintSlice.load(23, 14, 5, true, 1) == 0, "connected player");
        expect(BlueprintSlice.load(0, 14, 5, true, 0) == 0, "missing prior tally");
        expect(BlueprintSlice.load(5, 14, 0, true, 0) == 0, "missing current tally");
        expect(BlueprintSlice.load(5, Long.MAX_VALUE, 5, true, 0) == 0, "invalid overflow");
        BlueprintSlice feedback = new BlueprintSlice(true);
        for (int i = 0; i < 5; i++) feedback.begin(BlueprintSlice.load(19_000_000, 3_000_000, 12_000_000, true, 0));
        expect(feedback.cells == 32768, "quiet tally and END");
        feedback.begin(BlueprintSlice.load(23_000_000, 12_000_000, 7_000_000, true, 0));
        expect(feedback.cells == 8192 && feedback.reductions == 1, "reduce on measured combined load");
        BlueprintSlice normal = new BlueprintSlice(false);
        for (int i = 0; i < 10; i++) normal.begin(1);
        expect(normal.more(8191, 511, 2_999_999L) && !normal.more(8192, 0, 0)
                && !normal.more(1, 512, 0) && !normal.more(1, 1, 3_000_000L), "default limits");
        BlueprintSlice opt = new BlueprintSlice(true);
        for (int i = 0; i < 4; i++) opt.begin(1);
        expect(opt.cells == 8192, "insufficient history");
        opt.begin(25_000_000L);
        for (int i = 0; i < 4; i++) opt.begin(1);
        expect(opt.cells == 8192, "quiet interval restarted");
        opt.begin(24_999_999L);
        expect(opt.more(32767, 511, 11_999_999L) && !opt.more(1, 512, 0)
                && !opt.more(32768, 0, 0) && !opt.more(1, 0, 12_000_000L), "bounded opt-in");
        opt.begin(34_999_999L);
        expect(opt.widerTicks == 2, "hysteresis");
        for (long bad : new long[]{35_000_000L, 0, -1, Long.MAX_VALUE}) {
            opt.begin(bad);
            expect(opt.cells == 8192 && opt.limitNs == 3_000_000L, "fall back immediately");
            for (int i = 0; i < 5; i++) opt.begin(5_000_000L);
        }
        expect(opt.reductions == 4, "every reduction counted");
        int writes = blocks(false, 202955, 150000, true), widerWrites = blocks(true, 202955, 150000, true);
        int scans = blocks(false, 3477969, 100, false), widerScans = blocks(true, 3477969, 100, false);
        expect(writes == 10148 && widerWrites == 2540, "fixed work time gate");
        expect(scans == 425 && widerScans == 110, "fixed visit gate");
        expect(blocks(true, 2048, 1, true) == 4, "fast writes still capped");
        expect(blocks(true, 9, 110000000, true) == 9, "no catch-up");
        System.out.println("Synthetic slices (default, opt-in): writes=" + writes + "," + widerWrites
                + " reads=" + scans + "," + widerScans);
    }
}
