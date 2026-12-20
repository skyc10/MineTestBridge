package mtb.core;

import com.google.gson.*;
import java.util.*;

import static mtb.core.Json.*;

final class Assertions {
    private Assertions() {}

    static JsonObject equal(JsonObject step, Map<String,JsonObject> results) {
        String field = step.get("field").getAsString();
        String[] parts = field.split("\\.");
        JsonObject source = results.get(parts[0]);
        JsonElement actual = source;
        for (int i = 1; i < parts.length && actual != null; i++) {
            if (actual.isJsonObject()) actual = actual.getAsJsonObject().get(parts[i]);
            else if (actual.isJsonArray() && parts[i].matches("0|[1-9][0-9]{0,7}")) {
                int n = Integer.parseInt(parts[i]);
                actual = n < actual.getAsJsonArray().size() ? actual.getAsJsonArray().get(n) : null;
            } else actual = null;
        }
        JsonElement expected = step.get("expected");
        if (actual == null || !equalValues(actual, expected)) {
            Problem failure = new Problem(actual == null ? "FIELD_UNAVAILABLE" : "ASSERTION_FAILED",
                    actual == null ? "The observation has no such field" : "Observed value differs from expectation");
            failure.details.addProperty("field", field);
            failure.details.add("expected", expected);
            failure.details.add("actual", actual);
            if (source != null) {
                JsonObject evidence = source;
                if (source.has("firstDifference") && source.get("firstDifference").isJsonObject()) {
                    evidence = source.getAsJsonObject("firstDifference");
                    failure.details.add("difference", evidence);
                }
                if (evidence.has("xyz")) failure.details.add("xyz", evidence.get("xyz"));
            }
            throw failure;
        }
        return obj("field", field, "expected", expected, "actual", actual, "passed", true);
    }

    /** Gson 2.2.4 compares some JSON numbers as doubles. Keep large counts exact. */
    static boolean equalValues(JsonElement a, JsonElement b) {
        if (a == null || b == null) return a == b;
        if (a.isJsonArray() && b.isJsonArray()) {
            JsonArray x = a.getAsJsonArray(), y = b.getAsJsonArray();
            if (x.size() != y.size()) return false;
            for (int i = 0; i < x.size(); i++) if (!equalValues(x.get(i), y.get(i))) return false;
            return true;
        }
        if (a.isJsonObject() && b.isJsonObject()) {
            JsonObject x = a.getAsJsonObject(), y = b.getAsJsonObject();
            if (x.entrySet().size() != y.entrySet().size()) return false;
            for (Map.Entry<String,JsonElement> e : x.entrySet())
                if (!equalValues(e.getValue(), y.get(e.getKey()))) return false;
            return true;
        }
        if (a.isJsonPrimitive() && b.isJsonPrimitive() && a.getAsJsonPrimitive().isNumber()
                && b.getAsJsonPrimitive().isNumber()) return a.getAsBigDecimal().compareTo(b.getAsBigDecimal()) == 0;
        return a.equals(b);
    }
}
