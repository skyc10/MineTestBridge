package mtb.client.visual;

import com.google.gson.JsonObject;
import cpw.mods.fml.client.FMLClientHandler;
import cpw.mods.fml.common.FMLCommonHandler;
import cpw.mods.fml.common.eventhandler.SubscribeEvent;
import cpw.mods.fml.common.gameevent.TickEvent;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import mtb.client.ClientMod;
import mtb.client.Wire;
import mtb.client.api.ClientAction;
import mtb.client.api.ClientExtensions;
import mtb.client.api.ClientFailure;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.GuiConnecting;
import net.minecraft.client.multiplayer.ServerData;
import net.minecraftforge.common.ForgeVersion;
import net.minecraft.network.INetHandler;
import net.minecraft.util.MouseHelper;
import net.minecraftforge.common.MinecraftForge;

/** All game objects are examined on the client thread. Disabled by default. */
public final class ClientProxy implements ClientMod.Endpoint {
    private static final class Incoming {
        final INetHandler connection;
        final ClientMod.Packet packet;
        Incoming(INetHandler connection, ClientMod.Packet packet) {
            this.connection = connection;
            this.packet = packet;
        }
    }

    private final ArrayBlockingQueue<Incoming> inbox = new ArrayBlockingQueue<>(8);
    private final ScreenReader screens = new ScreenReader();
    private volatile boolean enabled;
    private String session;
    private String actor;
    private int port;
    private Path bridge;
    private boolean actions;
    private boolean capture;
    private boolean paired;
    private boolean localLogin;
    private long lastSequence;
    private long tick;
    private ClientAction action;
    private JsonObject command;
    private INetHandler connection;
    private ClientChestTimeline timeline;

    @Override public void init() {
        if (!Boolean.getBoolean("mtb.client.enabled")) return;
        try {
            Minecraft mc = Minecraft.getMinecraft();
            Path game = mc.mcDataDir.toPath().toRealPath();
            Path requested = Paths.get(System.getProperty("mtb.client.root"));
            bridge = requested.toRealPath();
            if (!"mtb".equals(bridge.getFileName().toString()) || game.equals(bridge.getParent())
                    || !bridge.equals(requested.toAbsolutePath().normalize())
                    || marker(game).equals(marker(bridge.getParent()))
                    || !marker(bridge.getParent()).equals(marker(bridge.getParent().resolve("MTB_Test")))) {
                throw new IOException("Missing separate isolated client and server markers");
            }
            session = Wire.id(System.getProperty("mtb.client.session"));
            actor = Wire.id(System.getProperty("mtb.client.actor"));
            port = Integer.parseInt(System.getProperty("mtb.client.port"));
            if (port < 1 || port > 65535) throw new IllegalArgumentException("Invalid port");
        } catch (IOException | RuntimeException error) {
            System.err.println("[MTB] Client disabled: check isolated directories, actor, port and session");
            return;
        }
        actions = Boolean.getBoolean("mtb.client.allowActions");
        capture = Boolean.getBoolean("mtb.client.allowCapture");
        localLogin = Boolean.getBoolean("mtb.client.loopbackLogin")
                && "10.13.4.1614".equals(ForgeVersion.getVersion())
                && Boolean.getBoolean("mtb.client.detachedInput") && Boolean.getBoolean("fml.noGrab");
        // Vanilla ungrabMouseCursor re-centres the desktop pointer, even with fml.noGrab.
        // Standalone test clients opt out of both cursor warps and incidental camera movement.
        if (Boolean.getBoolean("mtb.client.detachedInput") && Boolean.getBoolean("fml.noGrab")) {
            Minecraft.getMinecraft().mouseHelper = new MouseHelper() {
                @Override public void grabMouseCursor() {}
                @Override public void ungrabMouseCursor() {}
                @Override public void mouseXYChange() {}
            };
        }
        FMLCommonHandler.instance().bus().register(this);
        MinecraftForge.EVENT_BUS.register(screens);
        enabled = true;
        System.out.println("[MTB] Paired client transport enabled; waiting for the local test connection");
    }

    private static String marker(Path root) throws IOException {
        Path marker = root.resolve(".mtb-isolated");
        if (!root.equals(root.toRealPath()) || !Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS)
                || Files.size(marker) > 64) throw new IOException("Missing isolation marker");
        String id = new String(Files.readAllBytes(marker), StandardCharsets.US_ASCII).trim();
        if (!UUID.fromString(id).toString().equalsIgnoreCase(id)) throw new IOException("Invalid isolation marker");
        return id;
    }

    @Override public void receive(INetHandler connection, ClientMod.Packet packet) {
        if (enabled && packet instanceof ClientMod.Command) inbox.offer(new Incoming(connection, packet));
    }

    private boolean live(Minecraft mc) {
        return !mc.isSingleplayer() && !mc.isIntegratedServerRunning() && mc.theWorld != null
                && mc.thePlayer != null && mc.thePlayer.dimension == 0 && !mc.thePlayer.isDead
                && actor.equals(mc.thePlayer.getCommandSenderName()) && mc.getNetHandler() != null
                && mc.getNetHandler().getNetworkManager().isChannelOpen()
                && Wire.loopback(mc.getNetHandler().getNetworkManager().getSocketAddress(), port);
    }

    @SubscribeEvent public void onTick(TickEvent.ClientTickEvent event) {
        if (event.phase != TickEvent.Phase.END) return;
        tick++;
        Minecraft mc = Minecraft.getMinecraft();
        if (localLogin && tick >= 5 && mc.currentScreen != null) {
            localLogin = false;
            if (mc.theWorld == null && mc.thePlayer == null && mc.getNetHandler() == null
                    && !mc.isIntegratedServerRunning() && actor.equals(mc.getSession().getUsername())) {
                // In Forge 1614 connectToServer creates GuiConnecting before initializing
                // playClientBlock. A fast loopback connection can reach Netty first.
                // This public pre-login hook only allocates the latch in 1614. It does
                // no I/O. GuiConnecting performs the full ordinary login and FML negotiation.
                FMLClientHandler.instance().connectToRealmsServer("127.0.0.1", port);
                ServerData target = new ServerData("MTB", "127.0.0.1:" + port);
                mc.displayGuiScreen(new GuiConnecting(mc.currentScreen, mc, target));
            }
            return;
        }
        if (!live(mc)) {
            inbox.clear();
            clearTimeline();
            reset();
            if (paired && Boolean.getBoolean("mtb.client.exitOnDisconnect") && mc.getNetHandler() == null) {
                paired = false;
                mc.shutdown();
            }
            return;
        }
        if (connection != null && connection != mc.getNetHandler()) {
            clearTimeline();
            reset();
        }
        if (timeline != null && !timeline.active(mc)) clearTimeline();
        Incoming incoming;
        while ((incoming = inbox.poll()) != null) {
            if (incoming.connection != mc.getNetHandler()) continue;
            try {
                accept(mc, incoming.packet.decode());
            } catch (ClientFailure error) {
                fail(error);
            } catch (IOException | RuntimeException | LinkageError error) {
                fail(new ClientFailure("CLIENT_PROTOCOL", "Malformed or unsupported client request"));
            }
        }
        if (action == null) {
            if (timeline != null) timeline.sample(mc, screens, tick);
            return;
        }
        try {
            if (System.currentTimeMillis() > command.get("expires").getAsLong()) {
                throw new ClientFailure("CLIENT_TIMEOUT", "Client action exceeded the wall-clock budget");
            }
            JsonObject data = action.execute(command.getAsJsonObject("step"));
            if (timeline != null) timeline.sample(mc, screens, tick);
            if (data != null) {
                data.addProperty("clientTick", tick);
                data.addProperty("worldTick", mc.theWorld.getTotalWorldTime());
                JsonObject reply = envelope();
                reply.add("result", data);
                try {
                    send(reply);
                } catch (IllegalArgumentException ex) {
                    fail(new ClientFailure("CLIENT_MESSAGE_LIMIT", "Client result exceeds 24 KiB"));
                }
            }
        } catch (ClientFailure error) {
            fail(error);
        } catch (RuntimeException | LinkageError error) {
            fail(new ClientFailure("CLIENT_OPERATION", "Client operation failed: " + error.getClass().getSimpleName()));
        }
    }

    private void accept(Minecraft mc, JsonObject request) {
        if (!session.equals(Wire.string(request, "worldSession"))) return;
        if (request.has("cancel")) {
            String nonce = Wire.string(request, "cancel");
            if (command != null && Wire.string(command, "nonce").equals(nonce)) {
                clearTimeline();
                reset();
            } else if (command == null && timeline != null && timeline.matchesCancel(nonce)) {
                // Cancellation can cross an already sent reply while waiting for the next paired stage.
                clearTimeline();
            }
            return;
        }
        if (!"1.0".equals(Wire.string(request, "protocol")) || !actor.equals(Wire.string(request, "actor"))
                || !mc.thePlayer.getUniqueID().toString().equals(Wire.string(request, "uuid"))) return;
        long seq = Wire.number(request.get("seq"), 1, Long.MAX_VALUE);
        if (seq <= lastSequence || command != null) return;
        long now = System.currentTimeMillis();
        Wire.number(request.get("expires"), now, now + 3600000L);
        UUID.fromString(Wire.string(request, "nonce"));
        String task = Wire.id(Wire.string(request, "runId")) + "." + Wire.id(Wire.string(request, "requestId"));
        JsonObject step = request.getAsJsonObject("step");
        String stepId = Wire.id(Wire.string(step, "id"));
        String op = Wire.string(step, "op");
        lastSequence = seq;
        paired = true;
        command = request;
        connection = mc.getNetHandler();
        String key = task + "." + stepId;
        if (timeline != null && (!step.has("tracePhase") || !timeline.matches(key))) clearTimeline();
        if (!actions && !("client.gui".equals(op) || "client.pose".equals(op)
                || "client.frames".equals(op) || "client.capture".equals(op))) {
            throw new ClientFailure("PERMISSION_DENIED", "Actions are disabled on this client");
        }
        if (op.equals("client.capture") || op.equals("client.frames")) {
            action = new RenderAction(step, bridge, task, stepId, capture, screens);
        } else if (op.startsWith("client.")) {
            if (op.equals("client.open") && step.has("tracePhase") && "open".equals(Wire.string(step, "tracePhase"))
                    && ("viewer".equals(actor) || "viewer2".equals(actor))) {
                clearTimeline();
                timeline = new ClientChestTimeline(key, connection, request.get("expires").getAsLong(), screens);
            }
            if (timeline != null) timeline.begin(tick, Wire.string(request, "nonce"));
            action = new GameAction(screens, timeline);
        } else {
            action = ClientExtensions.create(op);
        }
    }

    @SubscribeEvent public void onRender(TickEvent.RenderTickEvent event) {
        if (!(action instanceof RenderAction)) return;
        Minecraft mc = Minecraft.getMinecraft();
        if (!live(mc) || connection != mc.getNetHandler()) {
            reset();
            return;
        }
        try {
            ((RenderAction) action).render(mc, event.phase);
        } catch (ClientFailure failure) {
            fail(failure);
        } catch (RuntimeException | LinkageError error) {
            fail(new ClientFailure("CLIENT_RENDER", "Render observation failed: " + error.getClass().getSimpleName()));
        }
    }

    private JsonObject envelope() {
        JsonObject data = new JsonObject();
        data.addProperty("nonce", Wire.string(command, "nonce"));
        data.addProperty("worldSession", session);
        data.addProperty("actor", actor);
        data.addProperty("uuid", Wire.string(command, "uuid"));
        data.addProperty("stepId", Wire.string(command.getAsJsonObject("step"), "id"));
        return data;
    }

    private void fail(ClientFailure error) {
        if (command == null) {
            clearTimeline();
            return;
        }
        JsonObject reply = envelope();
        reply.addProperty("error", error.code);
        String msg = error.getMessage() == null ? "Client error" : error.getMessage();
        reply.addProperty("message", msg.substring(0, Math.min(msg.length(), 256)));
        send(reply);
    }

    private void send(JsonObject reply) {
        ClientMod.Reply packet;
        try {
            if (timeline != null) {
                timeline.sample(Minecraft.getMinecraft(), screens, tick);
                timeline.finish(reply, tick);
                if (reply.has("error") || "client.close".equals(Wire.string(command.getAsJsonObject("step"), "op"))) {
                    clearTimeline();
                }
            }
            packet = new ClientMod.Reply(reply);
        } catch (RuntimeException | LinkageError error) {
            clearTimeline();
            throw error;
        }
        boolean sent = false;
        try {
            Minecraft mc = Minecraft.getMinecraft();
            if (live(mc) && mc.getNetHandler() == connection) {
                ClientMod.channel.sendToServer(packet);
                sent = true;
            }
        } finally {
            if (!sent) clearTimeline();
            reset();
        }
    }

    private void clearTimeline() {
        if (timeline != null) timeline.stopSlots();
        timeline = null;
    }

    private void reset() {
        try {
            if (action != null) action.close();
        } catch (RuntimeException | LinkageError error) {
            System.err.println("[MTB] Client cleanup failed: " + error.getClass().getSimpleName());
        } finally {
            action = null;
            command = null;
            connection = null;
        }
    }
}
