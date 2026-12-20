package mtb.forge;

import com.google.gson.JsonObject;

/** Trusted optional mod. One instance per task. Never accept class names from a scenario. */
public interface ForgeAdapter {
    /** Null yields until the next tick. */
    JsonObject execute(ForgeContext ctx, JsonObject step);

    /** Called once on every exit including timeout and cancellation. */
    default void close(ForgeContext ctx) {}
}
