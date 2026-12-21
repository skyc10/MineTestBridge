package mtb.client.server;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.Arrays;
import mtb.client.ChestCheck;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.ForgeContext;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.server.MinecraftServer;
import net.minecraft.tileentity.TileEntityChest;

import static mtb.client.ChestCheck.require;
import static mtb.core.Json.obj;

/** Dispatch each stage to two independent, authenticated game channels within one server tick. */
final class ParallelAction {
    private enum Phase { READY, FRAMES, EMPTY, VIEW, OPEN, INSPECT, CLICK, SYNC, CLOSE, DONE }

    private final String id;
    private final String[] names;
    private final EntityPlayerMP[] players = new EntityPlayerMP[2];
    private final ClientRelay[] relays;
    private final ClientAdapter[] adapters = new ClientAdapter[2];
    private final JsonObject[] commands = new JsonObject[2];
    private final JsonObject[] replies = new JsonObject[2];
    private final JsonObject stages = new JsonObject();
    private final JsonObject identities = new JsonObject();
    private final JsonObject server = new JsonObject();
    private final ParallelChecks.Ticks ticks = new ParallelChecks.Ticks();
    private final long started;
    private final long startTick;
    private final FrameBarrier frameSync;
    private final int[] at;
    private final boolean race;
    private final int[] windows = new int[2];
    private int[] initial, expected;
    private Phase phase;
    private long dispatchTick, readyTick;
    private int lastTick;
    private boolean opening;
    private int participant = -1;
    private ServerChestTimeline timeline;

    ParallelAction(ForgeContext ctx, JsonObject step) {
        id = Wire.string(step, "id");
        names = new String[]{ctx.actorId, Wire.string(step, "peer")};
        require(ParallelChecks.distinct(names[0], names[1]), "PERMISSION_DENIED", "Expected viewer and viewer2");
        relays = new ClientRelay[]{new ClientRelay(), new ClientRelay(names[1])};
        boolean visual = Wire.string(step, "op").equals("client.parallel");
        phase = visual ? Phase.READY : Phase.EMPTY;
        frameSync = visual ? new FrameBarrier(names, (int) Wire.number(step.get("frames"), 1, 1800)) : null;
        at = visual ? null : Json.pos(step, "at");
        race = Json.flag(step, "race");
        for (int i = 0; i < 2; i++) {
            adapters[i] = new ClientAdapter(relays[i]);
            players[i] = relays[i].player(ctx);
            identities.add(names[i], obj("kind", "real_client", "uuid", players[i].getUniqueID().toString()));
            require(visual || ctx.allowed(names[i]), "PERMISSION_DENIED", "Both clients need write permission");
        }
        require(players[0].playerNetServerHandler != players[1].playerNetServerHandler
                && !players[0].getUniqueID().equals(players[1].getUniqueID()), "PERMISSION_DENIED",
                "Distinct network identities required");
        if (!visual) {
            require(ctx.writable("minecraft:stone") && ctx.writable("minecraft:chest"), "PERMISSION_DENIED",
                    "Shared chest and stone excluded by policy");
            ctx.charge(6);
            ctx.requireLoaded(at[0], at[1], at[2]);
            ctx.requireLoaded(at[0], at[1] + 1, at[2]);
            for (int[] d : ChestCheck.NEIGHBOURS) ctx.requireLoaded(at[0] + d[0], at[1], at[2] + d[1]);
            ChestCheck.single(ctx.world, at[0], at[1], at[2]);
            for (int i = 0; i < 2; i++) {
                int z = at[2] + (i == 0 ? 2 : -2);
                ctx.check(at[0], at[1] - 1, z);
                ctx.check(at[0], at[1] + 1, z);
            }
            server.add("xyz", Json.value(at));
        }
        startTick = ctx.tick;
        started = System.currentTimeMillis();
        lastTick = MinecraftServer.getServer().getTickCounter();
    }

    JsonObject tick(ForgeContext ctx) {
        try {
            Phase before = phase;
            if (timeline == null && phase == Phase.OPEN && ctx.tick >= readyTick) {
                timeline = new ServerChestTimeline(ctx.world, names, players, at, relays);
            }
            if (timeline != null) timeline.sample(ctx);
            JsonObject result = advance(ctx);
            if (timeline != null) {
                if (result != null) result.add("timeline", timeline.snapshot());
                else timeline.progress(ctx, before.name().toLowerCase(java.util.Locale.ROOT),
                        before != phase || dispatchTick == ctx.tick);
            }
            return result;
        } catch (Problem error) {
            throw diagnostic(error);
        } catch (ClientFailure error) {
            throw diagnostic(new Problem(error.code, error.getMessage(), at));
        } catch (IllegalArgumentException | ArithmeticException | ClassCastException error) {
            throw diagnostic(new Problem("CLIENT_PROTOCOL", "Malformed dual client observation", at));
        }
    }

    private Problem diagnostic(Problem problem) {
        problem.details.addProperty("phase", phase.name().toLowerCase(java.util.Locale.ROOT));
        if (participant >= 0) problem.details.addProperty("participant", names[participant]);
        if (initial != null) problem.details.add("before", Json.value(initial));
        if (expected != null) problem.details.add("serverCounts", Json.value(expected));
        if (timeline != null) problem.details.add("timeline", timeline.snapshot());
        if (frameSync != null) problem.details.add("frameSync", frameSync.snapshot());
        // Keep only the bounded stages relevant to an inventory discrepancy.
        for (String key : new String[]{"open", "inspect", "click", "sync"}) {
            if (stages.has(key)) problem.details.add(key, stages.get(key));
        }
        return problem;
    }

    private JsonObject advance(ForgeContext ctx) {
        MinecraftServer minecraft = MinecraftServer.getServer();
        require(minecraft.getCurrentPlayerCount() == 2, "CLIENT_OFFLINE", "Two paired clients required");
        for (int i = 0; i < 2; i++) {
            require(players[i] == relays[i].player(ctx), "CLIENT_RECONNECTED", "A client connection changed");
        }
        int now = minecraft.getTickCounter();
        if (now != lastTick) {
            require(now - lastTick == 1, "TICK_TIMING", "Non-contiguous server ticks");
            ticks.add(minecraft.tickTimeArray[Math.floorMod(lastTick, minecraft.tickTimeArray.length)]);
            lastTick = now;
        }
        if (ctx.tick < readyTick) return null;
        if (commands[0] == null) {
            dispatchTick = ctx.tick;
            prepare(ctx);
            if (frameSync != null) frameSync.dispatch(dispatchTick, System.currentTimeMillis());
            for (int i = 0; i < 2; i++) {
                commands[i] = command(i);
                if (timeline != null) commands[i].addProperty("tracePhase", phase.name().toLowerCase(java.util.Locale.ROOT));
            }
        }
        boolean changed = dispatchTick == ctx.tick;
        for (int i = 0; i < 2; i++) {
            if (replies[i] != null) continue;
            participant = i;
            JsonObject response;
            if (shared()) {
                JsonObject data = relays[i].exchange(ctx, commands[i]);
                response = data == null ? null : obj("source", "network_client", "client", data,
                        "server", obj("tick", ctx.tick, "windowId", players[i].openContainer.windowId));
            } else {
                response = adapters[i].execute(ctx, commands[i]);
            }
            if (frameSync != null && response != null) {
                frameSync.received(i, response.getAsJsonObject("client"), ctx.tick, System.currentTimeMillis());
                changed = true;
            }
            replies[i] = response;
            participant = -1;
        }
        if (frameSync != null && changed) {
            ctx.progress(obj("phase", phase.name().toLowerCase(java.util.Locale.ROOT), "tick", ctx.tick,
                    "frameSync", frameSync.snapshot()));
        }
        if (replies[0] == null || replies[1] == null) return null;
        if (phase != Phase.READY) {
            stages.add(phase.name().toLowerCase(java.util.Locale.ROOT), obj("dispatchedTick", dispatchTick,
                    "completedTick", ctx.tick, names[0], replies[0], names[1], replies[1]));
        }
        finishStage(ctx);
        Arrays.fill(commands, null);
        Arrays.fill(replies, null);
        if (phase != Phase.DONE) return null;
        server.addProperty("dispatchedTick", startTick);
        server.addProperty("completedTick", ctx.tick);
        server.addProperty("elapsedMs", System.currentTimeMillis() - started);
        server.add("tickTimes", ticks.report());
        JsonObject result = obj("source", "paired_network_clients", "identities", identities, "stages", stages, "server", server);
        if (frameSync != null) result.add("frameSync", frameSync.snapshot());
        return result;
    }

    private boolean shared() {
        return phase == Phase.INSPECT || phase == Phase.CLICK || phase == Phase.SYNC;
    }

    private void prepare(ForgeContext ctx) {
        if (phase == Phase.OPEN) opening = true;
        if (!shared()) return;
        int[] counts = authoritative(ctx);
        if (phase == Phase.INSPECT) {
            if (counts[2] != 1) {
                Problem error = new Problem("STACK_MISMATCH", "One untagged stone required in shared slot zero", at);
                error.details.add("actual", Json.value(counts));
                throw error;
            }
            initial = counts;
            server.add("before", Json.value(initial));
        } else if (phase == Phase.CLICK) {
            require(Arrays.equals(counts, initial), "STACK_MISMATCH", "Inventory changed before dual dispatch");
        } else {
            int winner;
            try {
                winner = ParallelChecks.winner(initial, counts);
            } catch (ClientFailure error) {
                Problem p = new Problem(error.code, error.getMessage(), at);
                p.details.add("before", Json.value(initial));
                p.details.add("actual", Json.value(counts));
                throw p;
            }
            server.addProperty("winner", names[winner]);
        }
        expected = counts;
    }

    private JsonObject command(int index) {
        switch (phase) {
            case READY:
            case FRAMES: return frameSync.command(id);
            case EMPTY: return obj("id", id, "op", "client.emptyHand");
            case VIEW: return obj("id", id, "op", "client.view",
                    "at", new int[]{at[0], at[1], at[2] + (index == 0 ? 2 : -2)},
                    "yaw", index == 0 ? 180 : 0, "pitch", 29);
            case OPEN: return obj("id", id, "op", "client.open", "at", at);
            case CLOSE: return obj("id", id, "op", "client.close", "at", at);
            default: return obj("id", id, "op", "client.sharedSlot", "at", at, "windowId", windows[index],
                    "click", phase == Phase.CLICK, "playerCount", expected[index], "chestCount", expected[2]);
        }
    }

    private void finishStage(ForgeContext ctx) {
        switch (phase) {
            case READY:
                phase = Phase.FRAMES;
                break;
            case FRAMES:
                server.addProperty("overlapMs", frameSync.overlap());
                server.addProperty("overlapConfirmed", true);
                phase = Phase.DONE;
                break;
            case EMPTY:
                phase = Phase.VIEW;
                break;
            case VIEW:
                phase = Phase.OPEN;
                readyTick = ctx.tick + 5;
                break;
            case OPEN:
                for (int i = 0; i < 2; i++) {
                    windows[i] = ChestCheck.container(players[i]).windowId;
                    require(windows[i] == Wire.number(replies[i].getAsJsonObject("client").get("windowId"), 1, 255),
                            "WRONG_WINDOW", "An open window changed");
                }
                phase = Phase.INSPECT;
                break;
            case CLICK:
                for (int i = 0; i < 2; i++) {
                    JsonObject data = replies[i].getAsJsonObject("client");
                    require("shift_left".equals(Wire.string(data, "click"))
                            && Wire.number(data.get("windowId"), 1, 255) == windows[i],
                            "CLIENT_PROTOCOL", "Expected two client shift-clicks");
                }
                phase = Phase.SYNC;
                readyTick = ctx.tick + 5;
                break;
            case INSPECT:
            case SYNC:
                require(Arrays.equals(expected, authoritative(ctx)), "STACK_MISMATCH", "Shared inventory changed");
                for (int i = 0; i < 2; i++) {
                    JsonObject data = replies[i].getAsJsonObject("client");
                    JsonArray counts = data.getAsJsonArray("counts");
                    participant = i;
                    require(Wire.number(data.get("windowId"), 1, 255) == windows[i]
                            && Wire.number(data.get("slot"), 0, 0) == 0 && counts != null && counts.size() == 2,
                            "CLIENT_PROTOCOL", "Missing matching window or counts");
                    if (Wire.number(counts.get(0), 0, Integer.MAX_VALUE) != expected[i]
                            || Wire.number(counts.get(1), 0, 1) != expected[2]
                            || (expected[2] != 0 && !"minecraft:stone".equals(Wire.string(data, "item")))) {
                        Problem error = new Problem("CLIENT_DESYNC", "Shared chest counts differ after 200 client ticks", at);
                        error.details.add("expected", Json.arr(expected[i], expected[2]));
                        error.details.add("actual", counts);
                        throw error;
                    }
                    participant = -1;
                }
                server.addProperty("sameChest", true);
                timeline.agreed(phase.name().toLowerCase(java.util.Locale.ROOT), ctx.tick, expected, replies);
                if (phase == Phase.INSPECT && race) {
                    phase = Phase.CLICK;
                } else {
                    server.add("after", Json.value(expected));
                    server.addProperty("conserved", true);
                    server.addProperty("synchronized", true);
                    phase = Phase.CLOSE;
                }
                break;
            case CLOSE:
                for (EntityPlayerMP p : players) {
                    require(p.openContainer == p.inventoryContainer && p.inventory.getItemStack() == null,
                            "WINDOW_STILL_OPEN", "Both windows and cursors must be clear");
                }
                opening = false;
                server.addProperty("closed", true);
                phase = Phase.DONE;
                break;
            default: throw new IllegalStateException("Completed");
        }
    }

    private int[] authoritative(ForgeContext ctx) {
        ctx.charge(1);
        ctx.requireLoaded(at[0], at[1], at[2]);
        Object tile = ctx.world.getTileEntity(at[0], at[1], at[2]);
        int[] result = new int[3];
        for (int i = 0; i < 2; i++) {
            EntityPlayerMP p = players[i];
            ContainerChest chest = ChestCheck.container(p);
            require(tile instanceof TileEntityChest && chest.getLowerChestInventory() == tile
                    && chest.windowId == windows[i] && chest.canInteractWith(p) && !p.isSneaking()
                    && Math.abs(p.posX - at[0] - 0.5D) < .05D && Math.abs(p.boundingBox.minY - at[1]) < .05D
                    && Math.abs(p.posZ - at[2] - (i == 0 ? 2.5D : -1.5D)) < .05D,
                    "WRONG_CHEST", "Expected the same accessible chest from opposite positions");
            int[] counts = ChestCheck.sharedCounts(p, phase == Phase.CLICK);
            result[i] = counts[0];
            result[2] = counts[1];
        }
        return result;
    }

    void close(ForgeContext ctx) {
        if (timeline != null) {
            timeline.close();
            for (ClientRelay relay : relays) relay.trace = null;
        }
        try {
            adapters[0].close(ctx);
        } finally {
            try {
                adapters[1].close(ctx);
            } finally {
                if (opening && ctx.world.blockExists(at[0], at[1], at[2])) {
                    Object tile = ctx.world.getTileEntity(at[0], at[1], at[2]);
                    for (int i = 0; i < 2; i++) {
                        EntityPlayerMP p = players[i];
                        if (tile != null && p.worldObj == ctx.world && p.openContainer instanceof ContainerChest
                                && ((ContainerChest) p.openContainer).getLowerChestInventory() == tile
                                && (windows[i] == 0 || p.openContainer.windowId == windows[i])
                                && p.inventory.getItemStack() == null && p.playerNetServerHandler != null
                                && p.playerNetServerHandler.netManager.isChannelOpen()) p.closeScreen();
                    }
                }
            }
        }
    }
}
