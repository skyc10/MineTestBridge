package mtb.client.server;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import mtb.client.DisconnectSafety;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import mtb.core.Problem;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.network.NetHandlerPlayServer;
import net.minecraft.server.MinecraftServer;

import static mtb.client.ChestCheck.require;
import static mtb.core.Json.obj;

/** Dedicated, single-viewer fault. Never accepts a target, a reason or a reconnect instruction. */
final class DisconnectAdapter implements ForgeAdapter {
    static final String ENABLE = "mtb.client.allowDisconnect";
    private final ClientRelay relay = new ClientRelay();
    private EntityPlayerMP player;
    private NetHandlerPlayServer connection;
    private DisconnectPlan plan;
    private JsonObject prompt, receipt;
    private String connectionId;

    static void identify(EntityPlayerMP player, JsonObject out) {
        out.addProperty("connectionId", DisconnectPlan.label(player.playerNetServerHandler));
        // Only report the predeclared synthetic viewer's identity, never an arbitrary profile.
        if (DisconnectPlan.ACTOR.equals(player.getCommandSenderName())
                && DisconnectPlan.TEST_UUID.equals(player.getUniqueID().toString())) {
            out.addProperty("actor", DisconnectPlan.ACTOR);
            out.addProperty("uuid", DisconnectPlan.TEST_UUID);
        }
    }

    private void begin(ForgeContext ctx, JsonObject step) {
        require(step.entrySet().size() == 2 && "fault.disconnect".equals(Wire.string(step, "op"))
                && (!ctx.scenario.has("actors") || ctx.scenario.getAsJsonArray("actors").size() == 0),
                "INVALID_ARGUMENT", "Disconnect requires one actor and no parameters");
        String id = Wire.id(Wire.string(step, "id"));
        player = relay.player(ctx);
        connection = player.playerNetServerHandler;
        connectionId = DisconnectPlan.label(connection);
        boolean found = false;
        for (JsonElement item : ctx.scenario.getAsJsonArray("steps")) {
            JsonObject row = item.getAsJsonObject();
            String op = Wire.string(row, "op");
            String key = Wire.string(row, "id");
            if (found) require(DisconnectPlan.allowedAfter(op), "INVALID_ARGUMENT", "Only assertions may follow disconnect");
            else if (id.equals(key)) found = true;
            else if ("client.pose".equals(op)) {
                JsonObject prior = ctx.results.get(key);
                require(prior != null && connectionId.equals(Wire.string(prior.getAsJsonObject("server"), "connectionId")),
                        "CLIENT_RECONNECTED", "Client changed after the earlier pose");
            }
        }
        require(found, "INVALID_ARGUMENT", "Missing disconnect step");
        prompt = obj("op", "client.authorizeDisconnect", "id", id);
        plan = new DisconnectPlan(ctx.tick);
    }

    private void eligible(ForgeContext ctx, MinecraftServer server) {
        require(Boolean.getBoolean(ENABLE) && ctx.allowed(ctx.actorId), "PERMISSION_DENIED", "Disconnect is disabled");
        require(player == relay.player(ctx) && player.playerNetServerHandler == connection,
                "CLIENT_RECONNECTED", "Connection changed before disconnect");
        DisconnectPlan.owner(ctx.actorId, player.getUniqueID().toString(), !server.isServerInOnlineMode(),
                server.getConfigurationManager().func_152599_k().func_152685_a(), server.getCurrentPlayerCount());
        require(DisconnectSafety.idle(player) && !player.isChangingQuantityOnly,
                "UNSAFE_WINDOW", "Viewer must be idle with an empty cursor and no container");
    }

    @Override public JsonObject execute(ForgeContext ctx, JsonObject step) {
        MinecraftServer server = MinecraftServer.getServer();
        try {
            if (plan == null) begin(ctx, step);
            if (plan.requestedTick() >= 0) return observe(ctx, server);
            plan.awaiting(ctx.tick);
            eligible(ctx, server);
            JsonObject answer = relay.exchange(ctx, prompt);
            if (answer == null) return null;
            eligible(ctx, server);
            receipt = plan.authorize(ctx.tick, answer);
            ctx.progress(obj("phase", "disconnect_requested", "connectionId", connectionId,
                    "requestedTick", ctx.tick, "pendingConfirmation", true));
            try {
                connection.kickPlayerFromServer("MTB isolated reconnect test");
            } catch (RuntimeException | LinkageError error) {
                throw new ClientFailure("DISCONNECT_UNCONFIRMED", "Vanilla disconnect failed. Check player state.");
            }
            return null;
        } catch (ClientFailure error) {
            Problem refusal = new Problem(error.code, error.getMessage());
            if (plan != null && plan.requestedTick() >= 0) {
                refusal.details.addProperty("connectionId", connectionId);
                refusal.details.addProperty("requestedTick", plan.requestedTick());
                refusal.details.addProperty("pendingConfirmation", true);
            }
            throw refusal;
        }
    }

    private JsonObject observe(ForgeContext ctx, MinecraftServer server) {
        EntityPlayerMP current = server.getConfigurationManager().func_152612_a(DisconnectPlan.ACTOR);
        boolean replaced = current != null && (current != player || current.playerNetServerHandler != connection);
        int count = server.getCurrentPlayerCount();
        boolean closed = !connection.netManager.isChannelOpen();
        if (!plan.observe(ctx.tick, current == player, replaced, count, closed)) return null;
        return obj("source", "network_client", "client", receipt, "server",
                obj("actor", DisconnectPlan.ACTOR, "uuid", DisconnectPlan.TEST_UUID, "connectionId", connectionId,
                        "requestedTick", plan.requestedTick(), "tick", ctx.tick, "onlineCount", count,
                        "channelClosed", closed, "disconnected", true, "confirmed", true));
    }

    @Override public void close(ForgeContext ctx) {
        // This only cancels an outstanding read-only prompt. Never issue or repeat a disconnect here.
        relay.close();
        connection = null;
        player = null;
    }
}
