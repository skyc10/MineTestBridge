package mtb.core;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import static mtb.core.Json.*;

/** Consecutive observed ticks. No interpolation, time acceleration or game-object references. */
public final class ObservationWindow {
    private final int required, timeout;
    private long first = -1, last = -1;
    private int streak, longest, samples;

    public ObservationWindow(JsonObject step) {
        required = num(step,"stable",1);
        timeout = integer(step.get("ticks"));
        if (required < 1 || timeout < 1 || required > timeout + 1L)
            throw new Problem("INVALID_ARGUMENT","Invalid stability window");
    }

    /** Equality retains JSON types. Incompatible values cannot satisfy a not-equal test. */
    public static boolean matches(JsonElement value, JsonElement expected, String compare) {
        if (value==null || expected==null || !value.isJsonPrimitive() || !expected.isJsonPrimitive())
            throw new Problem("FIELD_TYPE","Expected a scalar observation");
        JsonPrimitive a = value.getAsJsonPrimitive(), b = expected.getAsJsonPrimitive();
        if (a.isNumber()!=b.isNumber() || a.isBoolean()!=b.isBoolean())
            throw new Problem("FIELD_TYPE","Incompatible observation and threshold types");
        if ("eq".equals(compare)) return Assertions.equalValues(value,expected);
        if ("ne".equals(compare)) return !Assertions.equalValues(value,expected);
        if (!a.isNumber()) throw new Problem("FIELD_TYPE","Ordered comparisons require numbers");
        int relation = a.getAsBigDecimal().compareTo(b.getAsBigDecimal());
        switch (compare) {
            case "gt": return relation>0;
            case "gte": return relation>=0;
            case "lt": return relation<0;
            case "lte": return relation<=0;
            default: throw new Problem("INVALID_ARGUMENT","Unknown comparison");
        }
    }

    /** The initial observation is at elapsed=0. Check the deadline sample before timing out. */
    public boolean observe(long tick, boolean match, JsonObject reading) {
        if (tick<0 || tick<=last) throw new Problem("INVALID_TICK","Duplicate or reversed observation tick");
        if (samples==0) first=tick;
        if (!match || tick!=last+1) streak=0;
        if (match) streak++;
        longest=Math.max(longest,streak);
        samples++;
        last=tick;
        if (tick-first<=timeout && streak>=required) return true;
        if (tick-first>=timeout) {
            Problem failure = new Problem("CONDITION_TIMEOUT","Timed out waiting for a stable observation");
            failure.details.add("observed",reading);
            failure.details.add("window",progress());
            throw failure;
        }
        return false;
    }

    public JsonObject progress() {
        return obj("firstTick",first,"lastTick",last,"elapsed",last-first,"samples",samples,
                "stable",streak,"required",required,"longest",longest,"missedTicks",last-first+1-samples);
    }
}
