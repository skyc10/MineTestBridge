package mtb.client.server;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.util.UUID;
import mtb.client.ClientMod;
import mtb.client.Wire;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.ForgeContext;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.management.ServerConfigurationManager;
import net.minecraftforge.common.util.FakePlayer;

/**
 * One instance per server-side task. The SDK cannot choose a destination or supply a player UUID.
 * The relay reports client observations. Server adapters verify the actual world independently.
 */
public final class ClientRelay {
    private static long sequence;
    private final String peer;
    private EntityPlayerMP recipient;
    private ServerProxy.Mailbox mailbox;
    private JsonObject pending;
    ServerChestTimeline.Track trace;

    public ClientRelay() { peer = null; }
    ClientRelay(String peer) { this.peer = Wire.id(peer); }

    String actor(ForgeContext ctx) {
        if (peer == null) return ctx.actorId;
        if (ctx.scenario.has("actors") && !peer.equals(ctx.actorId)) {
            for (JsonElement row : ctx.scenario.getAsJsonArray("actors")) {
                JsonObject declaration = row.getAsJsonObject();
                if (peer.equals(Wire.string(declaration, "id"))
                        && "real_client".equals(Wire.string(declaration, "kind"))) return peer;
            }
        }
        throw new Problem("PERMISSION_DENIED", "The peer must be a distinct declared real_client");
    }

    public EntityPlayerMP player(ForgeContext ctx) {
        MinecraftServer server = MinecraftServer.getServer();
        if (!"real_client".equals(ctx.actorKind) || !ctx.session().equals(Wire.string(ctx.scenario, "worldSession"))
                || !server.isDedicatedServer() || !"127.0.0.1".equals(server.getServerHostname())) {
            throw new Problem("PERMISSION_DENIED", "A paired loopback real_client is required");
        }
        ServerConfigurationManager list = server.getConfigurationManager();
        String identity = actor(ctx);
        EntityPlayerMP p = list.func_152612_a(identity);
        if (p == null || p instanceof FakePlayer || p.worldObj != ctx.world || p.dimension != 0
                || !identity.equals(p.getCommandSenderName()) || p.isDead || p.playerNetServerHandler == null
                || !p.playerNetServerHandler.netManager.isChannelOpen()
                || !Wire.loopback(p.playerNetServerHandler.netManager.getSocketAddress(), -1)) {
            throw new Problem("CLIENT_OFFLINE", "No live loopback client for this actor in the test world");
        }
        if (!list.isWhiteListEnabled() || !list.func_152599_k().func_152705_a(p.getGameProfile())) {
            throw new Problem("PERMISSION_DENIED", "The client must be explicitly whitelisted");
        }
        if (recipient != null && recipient != p) {
            throw new Problem("CLIENT_RECONNECTED", "Player connection changed during the operation");
        }
        return p;
    }

    public JsonObject exchange(ForgeContext ctx, JsonObject step) {
        EntityPlayerMP p = player(ctx);
        String identity = actor(ctx);
        String op = Wire.string(step, "op");
        if (!("client.pose".equals(op) || "client.gui".equals(op) || "client.frames".equals(op)
                || "client.capture".equals(op)) && (!ctx.allowed(ctx.actorId) || !ctx.allowed(identity))) {
            throw new Problem("PERMISSION_DENIED", "Client actor is read-only");
        }
        if (pending == null) {
            int seconds = ctx.scenario.getAsJsonObject("limits").get("seconds").getAsInt();
            JsonObject command = Json.obj(
                    "protocol", "1.0", "worldSession", ctx.session(), "actor", identity,
                    "uuid", p.getUniqueID().toString(), "runId", Wire.id(Wire.string(ctx.scenario, "runId")),
                    "requestId", Wire.id(Wire.string(ctx.scenario, "requestId")),
                    "nonce", UUID.randomUUID().toString(), "seq", ++sequence, "step", step,
                    "expires", System.currentTimeMillis() + seconds * 1000L);
            ClientMod.Command packet;
            try {
                packet = new ClientMod.Command(command);
            } catch (IllegalArgumentException ex) {
                throw new Problem("CLIENT_MESSAGE_LIMIT", "Client request exceeds 24 KiB");
            }
            mailbox = ServerProxy.claim(p.playerNetServerHandler);
            recipient = p;
            pending = command;
            ClientMod.channel.sendTo(packet, p);
            if (trace != null) trace.sent(Wire.string(step, "tracePhase"), ctx.tick);
            return null;
        }
        JsonObject expected = pending.getAsJsonObject("step");
        if (!op.equals(Wire.string(expected, "op")) || !Wire.string(expected, "id").equals(Wire.string(step, "id"))) {
            throw new Problem("CLIENT_SEQUENCE", "Client operation changed while awaiting its reply");
        }
        ClientMod.Packet packet;
        while ((packet = mailbox.replies.poll()) != null) {
            JsonObject reply;
            try {
                reply = packet.decode();
                if (!Wire.string(pending, "nonce").equals(Wire.string(reply, "nonce"))) continue;
                if (!ctx.session().equals(Wire.string(reply, "worldSession"))
                        || !identity.equals(Wire.string(reply, "actor"))
                        || !Wire.string(pending, "uuid").equals(Wire.string(reply, "uuid"))
                        || !Wire.string(expected, "id").equals(Wire.string(reply, "stepId"))) continue;
                if (trace != null) trace.received(ctx.tick, reply);
                clear();
                if (reply.has("error")) {
                    String code = Wire.string(reply, "error");
                    String message = Wire.string(reply, "message");
                    if (!code.matches("[A-Z0-9_]{1,48}") || message.length() > 256) {
                        throw new IllegalArgumentException("Invalid client error");
                    }
                    throw new Problem(code, message, step.has("at") ? Json.pos(step, "at") : null);
                }
                JsonObject data = reply.getAsJsonObject("result");
                if (data == null) throw new IllegalArgumentException("Missing client result");
                return data;
            } catch (IOException | IllegalArgumentException | IllegalStateException | ClassCastException ex) {
                throw new Problem("CLIENT_PROTOCOL", "Malformed client response");
            }
        }
        return null;
    }

    private void clear() {
        ServerProxy.release(mailbox);
        pending = null;
        mailbox = null;
        recipient = null;
    }

    public void close() {
        try {
            if (pending != null && recipient.playerNetServerHandler != null
                    && recipient.playerNetServerHandler.netManager.isChannelOpen()) {
                JsonObject cancel = Json.obj("cancel", Wire.string(pending, "nonce"),
                        "worldSession", Wire.string(pending, "worldSession"));
                ClientMod.channel.sendTo(new ClientMod.Command(cancel), recipient);
            }
        } finally {
            clear();
        }
    }
}
