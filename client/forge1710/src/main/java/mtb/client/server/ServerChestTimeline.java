package mtb.client.server;

import com.google.gson.JsonObject;
import mtb.client.ChestSample;
import mtb.client.TickHistory;
import mtb.core.Json;
import mtb.forge.ForgeContext;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.IInventory;
import net.minecraft.tileentity.TileEntityChest;
import net.minecraftforge.event.entity.player.PlayerOpenContainerEvent;

import static mtb.core.Json.obj;

/** Passive observations on the dedicated game's main thread, scoped to one pair and one chest. */
final class ServerChestTimeline {
    private static final ThreadLocal<ServerChestTimeline> ACTIVE = new ThreadLocal<>();
    private final String[] names;
    private final EntityPlayerMP[] players;
    private final int[] at;
    private final Track[] tracks = {new Track(), new Track()};
    private JsonObject lastAgreement;
    private boolean changed;

    static final class Track {
        private final TickHistory history = new TickHistory(TickHistory.SERVER_ROWS);
        private final JsonObject exchanges = new JsonObject();
        private int checks;
        private boolean canInteract;
        private String result;
        private String phase;
        private JsonObject exchange;
        private JsonObject lastReceipt;

        void sent(String name, long tick) {
            phase = name;
            exchange = obj("sentTick", tick);
            exchanges.add(phase, exchange);
        }

        void received(long tick, JsonObject reply) {
            exchange.addProperty("replyTick", tick);
            if (reply.has("error")) exchange.addProperty("error", true);
            if (reply.has("trace")) {
                if (TickHistory.validTrace(reply.get("trace"))) exchange.add("client", reply.get("trace"));
                else exchange.addProperty("invalidTrace", true);
            }
            lastReceipt = obj("phase", phase, "serverTick", tick);
            if (exchange.has("client")) lastReceipt.add("clientTick", exchange.getAsJsonObject("client").get("replyTick"));
        }

        JsonObject progress() {
            JsonObject row = obj("server", history.latest());
            if (phase != null) {
                row.addProperty("phase", phase);
                row.add("sentTick", exchange.get("sentTick"));
                if (lastReceipt != null) row.add("lastReceipt", lastReceipt);
            }
            return row;
        }
    }

    ServerChestTimeline(String[] names, EntityPlayerMP[] players, int[] at, ClientRelay[] relays) {
        this.names = names;
        this.players = players;
        this.at = at;
        for (int i = 0; i < 2; i++) relays[i].trace = tracks[i];
        ACTIVE.set(this);
    }

    void close() {
        if (ACTIVE.get() == this) ACTIVE.remove();
    }

    private boolean target(EntityPlayerMP p) {
        if (p.openContainer == null || p.openContainer.getClass() != ContainerChest.class) return false;
        IInventory inventory = ((ContainerChest) p.openContainer).getLowerChestInventory();
        if (!(inventory instanceof TileEntityChest)) return false;
        TileEntityChest chest = (TileEntityChest) inventory;
        return chest.xCoord == at[0] && chest.yCoord == at[1] && chest.zCoord == at[2] && chest.getWorldObj() == p.worldObj;
    }

    // Forge 1.7.10 fires this for canInteractWith checks, including already-open windows.
    // The event may be posted multiple times between two successive MTB tick callbacks.
    static void observe(PlayerOpenContainerEvent event) {
        ServerChestTimeline active = ACTIVE.get();
        if (active == null) return;
        for (int i = 0; i < 2; i++) {
            EntityPlayerMP player = active.players[i];
            if (event.entityPlayer != player) continue;
            try {
                if (active.target(player)) {
                    Track track = active.tracks[i];
                    track.checks++;
                    track.canInteract = event.canInteractWith;
                    track.result = event.getResult().name();
                }
            } catch (RuntimeException | LinkageError ignored) {
                // A diagnostic listener must never interrupt the container check.
            }
        }
    }

    void sample(ForgeContext ctx) {
        for (int i = 0; i < 2; i++) {
            Track track = tracks[i];
            EntityPlayerMP player = players[i];
            JsonObject state;
            try {
                state = ChestSample.read(player, target(player));
                state.addProperty("quantityOnly", player.isChangingQuantityOnly);
                state.addProperty("checks", track.checks);
                if (track.checks > 0) {
                    state.addProperty("canInteract", track.canInteract);
                    state.addProperty("eventResult", track.result);
                }
            } catch (RuntimeException | LinkageError ignored) {
                state = ChestSample.unavailable();
            }
            track.checks = 0;
            track.history.add(ctx.tick, ctx.world.getTotalWorldTime(), state);
        }
    }

    void agreed(String phase, long tick, int[] counts, JsonObject[] replies) {
        JsonObject clients = new JsonObject();
        for (int i = 0; i < 2; i++) {
            clients.add(names[i], replies[i].getAsJsonObject("client").get("clientTick"));
        }
        lastAgreement = obj("phase", phase, "serverTick", tick, "counts", Json.value(counts), "clientTicks", clients);
        changed = true;
    }

    void progress(ForgeContext ctx, String phase, boolean nextStage) {
        if (!changed && !nextStage && ctx.tick % 10 != 0) return;
        changed = false;
        JsonObject actors = new JsonObject();
        for (int i = 0; i < 2; i++) actors.add(names[i], tracks[i].progress());
        ctx.progress(obj("phase", phase, "tick", ctx.tick, "actors", actors, "lastAgreement", lastAgreement));
    }

    JsonObject snapshot() {
        JsonObject actors = new JsonObject();
        for (int i = 0; i < 2; i++) {
            Track track = tracks[i];
            actors.add(names[i], obj("uuid", players[i].getUniqueID().toString(),
                    "server", track.history.snapshot(), "exchanges", track.exchanges));
        }
        return obj("version", 1, "xyz", Json.value(at), "actors", actors, "lastAgreement", lastAgreement);
    }
}
