package mtb.core;

import com.google.gson.*;
import com.google.gson.stream.*;
import java.io.*;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.security.*;
import java.util.*;

/** Shared codec. Gson 2.2.4's JsonParser silently enables lenient parsing and accepts duplicate keys. */
public final class Json {
    public static final Gson GSON = new GsonBuilder().serializeNulls().disableHtmlEscaping().create();
    public static final int MAX_BYTES = 8 * 1024 * 1024;

    private Json() {}

    public static JsonElement value(Object v) {
        return v instanceof JsonElement ? (JsonElement)v : GSON.toJsonTree(v);
    }

    public static JsonObject obj(Object... pairs) {
        if ((pairs.length & 1) != 0) throw new IllegalArgumentException("Expected key/value pairs");
        JsonObject j = new JsonObject();
        for (int i = 0; i < pairs.length; i += 2) j.add((String)pairs[i], value(pairs[i+1]));
        return j;
    }

    public static JsonArray arr(Object... values) {
        JsonArray j = new JsonArray();
        for (Object v : values) j.add(value(v));
        return j;
    }

    public static int[] pos(JsonObject j, String field) {
        JsonArray a = j.getAsJsonArray(field);
        if (a == null || a.size() != 3) throw new Problem("INVALID_POSITION", field);
        return new int[] {integer(a.get(0)), integer(a.get(1)), integer(a.get(2))};
    }

    public static int integer(JsonElement e) {
        if (e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
            try { return Integer.parseInt(e.getAsString()); }
            catch (NumberFormatException ignored) {}
        }
        throw new Problem("INVALID_INTEGER", "Expected a 32 bit integer");
    }

    public static String str(JsonObject j, String field, String fallback) {
        return j.has(field) ? j.get(field).getAsString() : fallback;
    }

    public static int num(JsonObject j, String field, int fallback) {
        return j.has(field) ? integer(j.get(field)) : fallback;
    }

    public static boolean flag(JsonObject j, String field) {
        return j.has(field) && j.get(field).getAsBoolean();
    }

    public static String sha256(byte[] b) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(b);
            StringBuilder sb = new StringBuilder(64);
            for (byte x : d) sb.append(Integer.toHexString((x & 255) + 256).substring(1));
            return sb.toString();
        } catch (NoSuchAlgorithmException e) { throw new AssertionError(e); }
    }

    public static JsonObject parse(byte[] bytes) {
        if (bytes.length > MAX_BYTES || (bytes.length > 2 && bytes[0] == (byte)239 &&
                bytes[1] == (byte)187 && bytes[2] == (byte)191))
            throw new Problem("INVALID_JSON", "Oversized input or UTF-8 BOM");
        try {
            String s = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
            // Old Gson silently accepts raw control characters inside quoted strings.
            for (int i = 0; i < s.length(); i++) {
                char c = s.charAt(i);
                if (c < 32 && c != '\t' && c != '\r' && c != '\n') throw new IOException();
                if (c != '"') continue;
                while (++i < s.length() && s.charAt(i) != '"') {
                    if (s.charAt(i) < 32) throw new IOException();
                    if (s.charAt(i) == '\\' && (++i >= s.length() ||
                            "\"\\/bfnrtu".indexOf(s.charAt(i)) < 0)) throw new IOException();
                }
            }
            try (JsonReader r = new JsonReader(new StringReader(s))) {
                r.setLenient(false);
                JsonElement e = read(r, 0);
                if (!e.isJsonObject() || r.peek() != JsonToken.END_DOCUMENT) throw new IOException();
                return e.getAsJsonObject();
            }
        } catch (IOException | IllegalStateException | NumberFormatException e) {
            throw new Problem("INVALID_JSON", "Malformed JSON object");
        }
    }

    private static String unicode(String value) throws IOException {
        for (int i = 0; i < value.length(); i++) {
            if (Character.isHighSurrogate(value.charAt(i))) {
                if (++i == value.length() || !Character.isLowSurrogate(value.charAt(i))) throw new IOException();
            } else if (Character.isLowSurrogate(value.charAt(i))) throw new IOException();
        }
        return value;
    }

    private static JsonElement read(JsonReader r, int depth) throws IOException {
        if (depth > 32) throw new Problem("INVALID_JSON", "Excessive nesting");
        switch (r.peek()) {
            case BEGIN_OBJECT:
                JsonObject o = new JsonObject();
                r.beginObject();
                while (r.hasNext()) {
                    String k = unicode(r.nextName());
                    if (o.has(k) || k.length() > 256) throw new Problem("INVALID_JSON", "Duplicate or long key");
                    o.add(k, read(r, depth + 1));
                }
                r.endObject();
                return o;
            case BEGIN_ARRAY:
                JsonArray a = new JsonArray();
                r.beginArray();
                while (r.hasNext()) {
                    if (a.size() >= 262144) throw new Problem("INVALID_JSON", "Excessive array");
                    a.add(read(r, depth + 1));
                }
                r.endArray();
                return a;
            case STRING: return new JsonPrimitive(unicode(r.nextString()));
            case NUMBER:
                String token = r.nextString();
                if (token.length() > 64) throw new IOException();
                if (token.indexOf('.') < 0 && token.indexOf('e') < 0 && token.indexOf('E') < 0)
                    return new JsonPrimitive(Long.parseLong(token));
                BigDecimal decimal = new BigDecimal(token);
                if (Math.abs((long)decimal.scale()) > 308) throw new IOException();
                // Preserve decimal syntax even when an exponent cancels the scale (1e0).
                // Network codecs can separately represent genuine integers with BigDecimal.
                return new JsonPrimitive(decimal.scale() == 0 ? decimal.setScale(1) : decimal);
            case BOOLEAN: return new JsonPrimitive(r.nextBoolean());
            case NULL: r.nextNull(); return JsonNull.INSTANCE;
            default: throw new IOException();
        }
    }

    public static JsonObject resource(String name) throws IOException {
        try (InputStream in = Json.class.getResourceAsStream("/" + name)) {
            if (in == null) throw new IOException("Missing " + name);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int len;
            while ((len = in.read(buf)) != -1) out.write(buf, 0, len);
            return parse(out.toByteArray());
        }
    }
}
