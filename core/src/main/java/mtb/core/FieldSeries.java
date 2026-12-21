package mtb.core;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.nio.charset.StandardCharsets;

import static mtb.core.Json.*;

/** A bounded row per real tick. A column's index is its position in the requested fields list. */
public final class FieldSeries {
    private final JsonArray fields;
    private final int length;
    private final JsonArray rows = new JsonArray();
    private final int[] changes;
    private JsonArray previous;
    private long first = -1, last = -1;
    private int bytes;

    public FieldSeries(JsonObject step) {
        fields = step.getAsJsonArray("fields");
        length = integer(step.get("ticks"));
        if (fields.size()<1 || fields.size()>8 || length<1 || length>200 || length*fields.size()>1024)
            throw new Problem("BUDGET_EXCEEDED","Invalid series dimensions");
        changes = new int[fields.size()];
    }

    public boolean add(long tick, JsonArray values) {
        if (tick<0 || (last>=0 && tick!=last+1) || rows.size()>=length) {
            Problem failure = new Problem("OBSERVATION_GAP","Expected consecutive server ticks");
            failure.details.add("progress",progress());
            failure.details.addProperty("observedTick",tick);
            throw failure;
        }
        if (values.size()!=fields.size()) throw new Problem("INVALID_OBSERVATION","Incomplete sample");
        for (int i=0; i<values.size(); i++) {
            JsonElement value = values.get(i);
            if (!value.isJsonPrimitive()) throw new Problem("INVALID_OBSERVATION","Expected a scalar");
        }
        JsonObject row = obj("tick",tick,"values",values);
        bytes += GSON.toJson(row).getBytes(StandardCharsets.UTF_8).length;
        if (bytes>256*1024) throw new Problem("BUDGET_EXCEEDED","Series exceeds 256 KiB. Shorten the sample window.");
        if (previous!=null) {
            for (int i=0; i<values.size(); i++)
                if (!Assertions.equalValues(values.get(i),previous.get(i))) changes[i]++;
        } else first=tick;
        last=tick;
        rows.add(row);
        previous=values;
        return rows.size()==length;
    }

    public JsonObject progress() {
        return obj("firstTick",first,"lastTick",last,"count",rows.size(),"requested",length,"changes",changes);
    }

    public JsonObject result() {
        if (rows.size()!=length) throw new Problem("INCOMPLETE_SERIES","Missing observation");
        JsonObject result = progress();
        result.add("fields",fields);
        result.add("samples",rows);
        return result;
    }
}
