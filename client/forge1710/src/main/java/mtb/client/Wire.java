package mtb.client;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;
import java.io.IOException;
import java.io.StringReader;
import java.math.BigDecimal;
import java.net.InetSocketAddress;
import java.net.SocketAddress;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.regex.Pattern;

/** Data-only envelopes. Both protocol directions use the same bounds and identifier rules. */
public final class Wire {
    public static final int MAX_BYTES = 24576;
    private static final Pattern ID = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_-]{0,63}");
    private static final Pattern DEVICE = Pattern.compile("(?i)CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]");

    private Wire() {}

    public static boolean loopback(SocketAddress address, int port) {
        if (!(address instanceof InetSocketAddress)) return false;
        InetSocketAddress a = (InetSocketAddress) address;
        return a.getAddress() != null && a.getAddress().isLoopbackAddress()
                && (port == -1 || port == a.getPort());
    }

    public static String id(String value) {
        if (!ID.matcher(value).matches() || DEVICE.matcher(value).matches()) {
            throw new IllegalArgumentException("Invalid identifier");
        }
        return value;
    }

    public static String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isString()) {
            throw new IllegalArgumentException("Expected string");
        }
        return value.getAsString();
    }

    public static long number(JsonElement element, long min, long max) {
        if (element == null || !element.isJsonPrimitive() || !element.getAsJsonPrimitive().isNumber()) {
            throw new IllegalArgumentException("Expected number");
        }
        long value = element.getAsBigDecimal().longValueExact();
        if (value < min || value > max) throw new IllegalArgumentException("Number outside accepted range");
        return value;
    }

    public static byte[] encode(JsonObject object) {
        byte[] bytes = object.toString().getBytes(StandardCharsets.UTF_8);
        if (bytes.length > MAX_BYTES) throw new IllegalArgumentException("Packet too large");
        return bytes;
    }

    public static JsonObject decode(byte[] bytes) throws IOException {
        if (bytes.length == 0 || bytes.length > MAX_BYTES) throw new IOException("Invalid packet size");
        String text = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
        try (JsonReader in = new JsonReader(new StringReader(text))) {
            in.setLenient(false);
            JsonElement value = read(in, 0);
            if (!value.isJsonObject() || in.peek() != JsonToken.END_DOCUMENT) throw new IOException("Invalid envelope");
            return value.getAsJsonObject();
        }
    }

    private static JsonElement read(JsonReader in, int depth) throws IOException {
        if (depth > 16) throw new IOException("Too many levels");
        switch (in.peek()) {
            case BEGIN_OBJECT:
                in.beginObject();
                JsonObject obj = new JsonObject();
                while (in.hasNext()) {
                    String k = in.nextName();
                    if (k.length() > 128 || obj.has(k)) throw new IOException("Invalid object key");
                    obj.add(k, read(in, depth + 1));
                }
                in.endObject();
                return obj;
            case BEGIN_ARRAY:
                in.beginArray();
                JsonArray array = new JsonArray();
                while (in.hasNext()) array.add(read(in, depth + 1));
                in.endArray();
                return array;
            case STRING: return new JsonPrimitive(in.nextString());
            case NUMBER:
                String token = in.nextString();
                if (token.length() > 64) throw new IOException("Number too long");
                BigDecimal value = new BigDecimal(token);
                if (Math.abs((long) value.scale()) > 64) throw new IOException("Number too large");
                return new JsonPrimitive(value);
            case BOOLEAN: return new JsonPrimitive(in.nextBoolean());
            case NULL:
                in.nextNull();
                return JsonNull.INSTANCE;
            default: throw new IOException("Malformed JSON");
        }
    }
}
