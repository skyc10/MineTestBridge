package mtb.core;

import com.google.gson.*;
import java.math.BigDecimal;
import java.util.*;

import static mtb.core.Json.*;

final class Assertions {
    private Assertions() {}

    static boolean handles(String op) {
        return "assert.equal".equals(op) || "assert.range".equals(op)
                || "assert.delta".equals(op) || "assert.total".equals(op);
    }

    /** Operands are restricted to earlier receipts. No expression language or platform calls. */
    static JsonObject evaluate(JsonObject step, Map<String,JsonObject> results) {
        String op = str(step,"op","");
        JsonElement expected = step.get("expected");
        String field;
        boolean passed;
        JsonObject receipt = obj();
        JsonElement actual;
        switch (op) {
            case "assert.equal":
                field = str(step,"field","");
                actual = read(results, field, expected);
                passed = equalValues(actual,expected);
                break;
            case "assert.range":
                field = str(step,"field","");
                expected = obj("min",step.get("min"),"max",step.get("max"));
                actual = read(results,field,expected);
                BigDecimal observed = number(results,field,actual,expected);
                passed = observed.compareTo(step.get("min").getAsBigDecimal()) >= 0
                        && observed.compareTo(step.get("max").getAsBigDecimal()) <= 0;
                break;
            case "assert.delta":
            case "assert.total":
                boolean delta = "assert.delta".equals(op);
                JsonArray paths = delta ? arr(step.get("before"),step.get("after")) : step.getAsJsonArray("fields");
                field = paths.get(paths.size()-1).getAsString();
                BigDecimal sum = BigDecimal.ZERO;
                JsonArray inputs = new JsonArray();
                for (int i=0; i<paths.size(); i++) {
                    String path = paths.get(i).getAsString();
                    JsonElement v = read(results,path,expected);
                    BigDecimal term = number(results,path,v,expected);
                    sum = delta && i==0 ? sum.subtract(term) : sum.add(term);
                    inputs.add(obj("field",path,"value",v));
                }
                receipt.add("operands",inputs);
                actual = new JsonPrimitive(sum);
                passed = sum.compareTo(expected.getAsBigDecimal()) == 0;
                break;
            default: throw new IllegalArgumentException("Unregistered assertion");
        }
        receipt.addProperty("field",field);
        receipt.add("expected",expected);
        receipt.add("actual",actual);
        if (!passed) {
            Problem error = problem("ASSERTION_FAILED","Observed value differs from expectation",
                    results,field,expected,actual);
            if (receipt.has("operands")) error.details.add("operands",receipt.get("operands"));
            throw error;
        }
        receipt.addProperty("passed",true);
        return receipt;
    }

    private static BigDecimal number(Map<String,JsonObject> results, String field,
                                     JsonElement value, JsonElement expected) {
        if (!value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber())
            throw problem("FIELD_TYPE","Expected a numeric observation",results,field,expected,value);
        return value.getAsBigDecimal();
    }

    private static JsonElement read(Map<String,JsonObject> results, String field, JsonElement expected) {
        String[] parts = field.split("\\.");
        JsonElement current = results.get(parts[0]);
        for (int i=1; i<parts.length && current!=null; i++) {
            if (current.isJsonObject()) current = current.getAsJsonObject().get(parts[i]);
            else if (current.isJsonArray() && parts[i].matches("0|[1-9][0-9]{0,7}")) {
                int n = Integer.parseInt(parts[i]);
                current = n < current.getAsJsonArray().size() ? current.getAsJsonArray().get(n) : null;
            } else current = null;
        }
        if (current==null) throw problem("FIELD_UNAVAILABLE","The observation has no such field",
                results,field,expected,null);
        return current;
    }

    private static Problem problem(String code, String message, Map<String,JsonObject> results,
                                   String field, JsonElement expected, JsonElement actual) {
        Problem failure = new Problem(code,message);
        failure.details.addProperty("field",field);
        failure.details.add("expected",expected);
        failure.details.add("actual",actual);
        JsonObject source = results.get(field.substring(0,field.indexOf('.')));
        if (source != null) {
            JsonObject evidence = source;
            if (source.has("firstDifference") && source.get("firstDifference").isJsonObject()) {
                evidence = source.getAsJsonObject("firstDifference");
                failure.details.add("difference",evidence);
            }
            if (evidence.has("xyz")) failure.details.add("xyz",evidence.get("xyz"));
        }
        return failure;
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
