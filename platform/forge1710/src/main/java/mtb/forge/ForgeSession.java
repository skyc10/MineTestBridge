package mtb.forge;

import com.google.gson.JsonObject;
import java.util.*;
import java.util.function.Supplier;
import mtb.core.*;

import static mtb.core.Json.*;

/** The only action router aware of Forge implementations. */
final class ForgeSession implements Session {
    private final ForgeContext ctx;
    private final BlueprintOps plans = new BlueprintOps();
    private final WorldOps world = new WorldOps();
    private final RegistryOps registry = new RegistryOps();
    private final Map<String,ForgeAdapter> plugins = new LinkedHashMap<>();
    private boolean actorStep;

    ForgeSession(ForgeContext ctx) { this.ctx = ctx; }

    @Override public JsonObject step(long tick, JsonObject action) {
        ctx.tick = tick;
        String op = str(action,"op","");
        actorStep = false;
        Supplier<? extends ForgeAdapter> factory = Adapters.FACTORIES.get(op);
        if (factory != null) {
            String prefix = op.substring(0,op.indexOf('.'));
            return plugins.computeIfAbsent(prefix,k -> factory.get()).execute(ctx,action);
        }
        if ("discover".equals(op)) return registry.execute(ctx,action);
        if (op.startsWith("blueprint.")) return plans.execute(ctx,action);
        if (op.startsWith("player.") || op.startsWith("fixture.") || op.startsWith("inventory.")
                || "fault.denyInteraction".equals(op)) {
            actorStep = true;
            return ctx.actors.execute(ctx,action);
        }
        return world.execute(ctx,action);
    }

    @Override public JsonObject failureEvidence() {
        return actorStep ? ctx.actors.failureEvidence() : obj();
    }

    @Override public JsonObject usage() { return ctx.usage(); }

    @Override public void close() {
        RuntimeException failure = null;
        try {
            for (ForgeAdapter adapter : plugins.values()) {
                try { adapter.close(ctx); }
                catch (RuntimeException e) { failure = e; }
            }
            plans.close(ctx);
        } finally { ctx.release(); }
        if (failure != null) throw failure;
    }
}
