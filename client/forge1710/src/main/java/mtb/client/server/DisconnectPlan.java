package mtb.client.server;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.Map;
import java.util.UUID;
import java.util.WeakHashMap;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;

/** One authorization and at most one disconnect per adapter. Server tick thread only. */
public final class DisconnectPlan {
    static final String ACTOR = "viewer";
    static final String TEST_UUID = "5c600f7e-4923-3064-94cd-f39f84421167";
    private static final long WAIT_TICKS = 100;
    private static final Map<Object,String> LABELS = new WeakHashMap<>();
    private final long started;
    private long requested = -1;
    private boolean done;

    public DisconnectPlan(long tick) { started = tick; }

    /** Opaque, local observation only. No address, authentication data, or connection selector. */
    public static String label(Object connection) {
        if (connection == null) throw new IllegalArgumentException("Expected live connection");
        return LABELS.computeIfAbsent(connection, ignored -> UUID.randomUUID().toString());
    }

    public static void owner(String actor, String uuid, boolean offline, String[] whitelist, int count) {
        if (!ACTOR.equals(actor) || !TEST_UUID.equals(uuid) || !offline || count != 1
                || whitelist.length != 1 || !ACTOR.equals(whitelist[0])) {
            throw new ClientFailure("PERMISSION_DENIED", "Only the isolated single offline viewer can disconnect");
        }
    }

    public long requestedTick() { return requested; }

    public static boolean allowedAfter(String op) {
        return "assert.equal".equals(op) || "assert.delta".equals(op)
                || "assert.total".equals(op) || "assert.range".equals(op);
    }

    public void awaiting(long tick) {
        if (requested >= 0) throw new ClientFailure("CLIENT_SEQUENCE", "Disconnect already attempted");
        if (tick < started || tick - started >= WAIT_TICKS) {
            throw new ClientFailure("CLIENT_TIMEOUT", "No timely client authorization to disconnect");
        }
    }

    private static boolean yes(JsonElement value) {
        return value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isBoolean() && value.getAsBoolean();
    }

    public JsonObject authorize(long tick, JsonObject client) {
        awaiting(tick);
        if (tick == started || client == null || !yes(client.get("authorized")) || !yes(client.get("idle"))) {
            throw new ClientFailure("PERMISSION_DENIED", "Missing idle client authorization");
        }
        JsonObject receipt = new JsonObject();
        receipt.addProperty("authorized", true);
        receipt.addProperty("idle", true);
        try {
            receipt.addProperty("clientTick", Wire.number(client.get("clientTick"), 1, Long.MAX_VALUE));
            receipt.addProperty("worldTick", Wire.number(client.get("worldTick"), 0, Long.MAX_VALUE));
        } catch (IllegalArgumentException | ArithmeticException ex) {
            throw new ClientFailure("CLIENT_PROTOCOL", "Malformed disconnect authorization");
        }
        // Latch before invoking the vanilla primitive. Even an exception must never lead to a retry.
        requested = tick;
        return receipt;
    }

    public boolean observe(long tick, boolean originalListed, boolean replaced, int online, boolean closed) {
        if (done || requested < 0 || tick <= requested) {
            throw new ClientFailure("CLIENT_SEQUENCE", "Invalid disconnect observation");
        }
        if (replaced || online != (originalListed ? 1 : 0)) {
            throw new ClientFailure("CLIENT_RECONNECTED", "Unexpected client while awaiting logout");
        }
        if (tick - requested > WAIT_TICKS) {
            throw new ClientFailure("DISCONNECT_UNCONFIRMED", "Logout unconfirmed after 100 server ticks");
        }
        done = closed && !originalListed;
        return done;
    }
}
