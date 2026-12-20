package mtb.client.api;

import com.google.gson.JsonObject;

/** An optional in-game operation. Instances live for one step on the client thread. */
public interface ClientAction {
    /** Return null to resume next client tick. No I/O or unbounded waiting. */
    JsonObject execute(JsonObject step);

    /** Called after completion, cancellation, timeout or disconnect. */
    default void close() {}
}
