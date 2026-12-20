package mtb.core;

import com.google.gson.JsonObject;
import java.util.Map;
import java.util.function.Consumer;

/** Platform port. All calls to these methods are confined to the game thread. */
public interface Session extends AutoCloseable {
    interface Factory {
        Session open(JsonObject input, Map<String,JsonObject> results, Consumer<JsonObject> progress);
    }

    /** Return a detached snapshot, or null to resume this operation next tick. */
    JsonObject step(long tick, JsonObject action);
    default JsonObject failureEvidence() { return new JsonObject(); }
    default JsonObject usage() { return new JsonObject(); }
    @Override void close();
}
