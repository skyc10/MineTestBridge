package mtb.client.server;

import com.google.gson.JsonObject;
import mtb.client.ChestCheck;
import mtb.client.HandCheck;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.Adapters;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.inventory.Container;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.server.MinecraftServer;
import net.minecraft.util.MovingObjectPosition;
import net.minecraft.util.Vec3;
import net.minecraft.world.World;

import static mtb.client.ChestCheck.require;

/** The client may predict clicks. Only the server inventory and world can confirm them. */
public final class ClientAdapter implements ForgeAdapter {
    private final ClientRelay relay;
    private EntityPlayerMP player;
    private JsonObject command;
    private int[] at;
    private int[] before;
    private int window;
    private Container captureWindow;
    private ContainerChest openedChest;
    private int openedWindow;
    private int[] openedAt;
    private int hotbar;
    private ParallelAction parallel;

    public ClientAdapter() { this(new ClientRelay()); }
    ClientAdapter(ClientRelay relay) { this.relay = relay; }

    static void register() {
        String version = "0.4.0";
        Adapters.register("client", version, ClientAdapter::new,
                "client.pose", "client.gui", "client.frames", "client.view", "client.capture",
                "client.open", "client.transfer", "client.close", "client.emptyHand",
                "client.parallel", "client.parallelChest");
        if (Boolean.getBoolean(DisconnectAdapter.ENABLE)) {
            Adapters.register("fault", version, DisconnectAdapter::new, "fault.disconnect");
        }
    }

    @Override public JsonObject execute(ForgeContext ctx, JsonObject step) {
        try {
            String op = Wire.string(step, "op");
            if ("client.parallel".equals(op) || "client.parallelChest".equals(op)) {
                if (parallel == null) parallel = new ParallelAction(ctx, step);
                JsonObject result = parallel.tick(ctx);
                if (result != null) {
                    parallel.close(ctx);
                    parallel = null;
                }
                return result;
            }
            if (command == null) {
                at = step.has("at") ? Json.pos(step, "at") : null;
                before = null;
                player = relay.player(ctx);
                command = new JsonObject();
                step.entrySet().forEach(e -> command.add(e.getKey(), e.getValue()));
                if (at != null) {
                    require(ctx.allowed(ctx.actorId), "PERMISSION_DENIED", "Read-only client");
                    if (op.equals("client.view")) {
                        ctx.charge(3);
                        ctx.check(at[0], at[1] - 1, at[2]);
                        ctx.check(at[0], at[1] + 1, at[2]);
                        int yaw = Json.integer(step.get("yaw")), pitch = Json.integer(step.get("pitch"));
                        require(yaw >= -360 && yaw <= 360 && pitch >= -90 && pitch <= 90,
                                "INVALID_ARGUMENT", "Expected yaw -360..360 and pitch -90..90");
                        command.addProperty("authorizeOnly", true);
                    } else {
                        prepareChest(ctx, op, step);
                    }
                } else if (op.equals("client.emptyHand")) {
                    require(ctx.allowed(ctx.actorId), "PERMISSION_DENIED", "Read-only client");
                    command.addProperty("targetSlot", HandCheck.select(player, false));
                    command.addProperty("previousSlot", player.inventory.currentItem);
                    hotbar = HandCheck.occupied(player);
                } else if (op.equals("client.capture")) {
                    captureWindow = player.openContainer;
                    window = captureWindow == null ? -1 : captureWindow.windowId;
                    if (Json.flag(step, "gui")) command.addProperty("windowId", window);
                }
            }
            require(player == relay.player(ctx), "CLIENT_RECONNECTED", "Connection changed");
            if (op.equals("client.capture")) checkCapture(ctx, step);
            JsonObject response = relay.exchange(ctx, command);
            if (response == null) return null;
            if (command.has("authorizeOnly")) {
                require(response.has("authorized") && response.get("authorized").getAsBoolean(),
                        "PERMISSION_DENIED", "The client did not authorize the camera fixture");
                camera(ctx);
                player.playerNetServerHandler.setPlayerLocation(at[0] + 0.5D, at[1], at[2] + 0.5D,
                        Json.integer(step.get("yaw")), Json.integer(step.get("pitch")));
                command.remove("authorizeOnly");
                return null;
            }
            JsonObject server = Json.obj("tick", ctx.tick, "windowId", player.openContainer.windowId,
                    "position", new double[]{player.posX, player.boundingBox.minY, player.posZ},
                    "yaw", player.rotationYaw, "pitch", player.rotationPitch);
            if (at != null) verify(ctx, op, step, response, server);
            if (op.equals("client.gui")) server.add("slotCheck", compareSlots(ctx, step, response));
            if (op.equals("client.frames")) server.addProperty("cursorOccupied", player.inventory.getItemStack() != null);
            if (op.equals("client.pose") || op.equals("client.emptyHand")) server.add("hand", HandCheck.describe(player));
            if (op.equals("client.pose")) DisconnectAdapter.identify(player, server);
            if (op.equals("client.emptyHand")) {
                int target = Json.integer(command.get("targetSlot"));
                JsonObject hand = response.getAsJsonObject("hand");
                require(HandCheck.select(player, false) == target && player.inventory.currentItem == target
                        && player.getHeldItem() == null && HandCheck.occupied(player) == hotbar && hand != null
                        && Json.flag(hand, "empty") && Wire.number(hand.get("selected"), 0, 8) == target,
                        "HOTBAR_CHANGED", "Server did not confirm the requested empty hotbar selection");
                server.add("previousSlot", command.get("previousSlot"));
                server.addProperty("confirmed", true);
            }
            if (op.equals("client.capture")) {
                require(response.has("gui") && Json.flag(response, "gui") == Json.flag(step, "gui")
                        && response.has("windowId") && Wire.number(response.get("windowId"), 0, 255) == window
                        && Json.flag(response, "restored"), "CAPTURE_PRIVATE", "Unconfirmed capture context");
                captureWindow = null;
            }
            command = null;
            return Json.obj("source", "network_client", "client", response, "server", server);
        } catch (ClientFailure error) {
            throw new Problem(error.code, error.getMessage(), at);
        }
    }

    private JsonObject compareSlots(ForgeContext ctx, JsonObject step, JsonObject response) {
        // Never inspect arbitrary server inventories. Only follow this task's verified client.open.
        if (openedChest == null) return ChestSlotPage.unavailable("NO_TASK_CHEST");
        if (player.openContainer != openedChest || openedChest.windowId != openedWindow
                || openedChest.inventorySlots.size() != 63 || player.inventory.getItemStack() != null) {
            return ChestSlotPage.unavailable("WRONG_WINDOW");
        }
        int x = openedAt[0], y = openedAt[1], z = openedAt[2];
        if (!ctx.loaded(x, y, z) || openedChest.getLowerChestInventory() != ctx.world.getTileEntity(x, y, z)
                || !openedChest.canInteractWith(player)) return ChestSlotPage.unavailable("WRONG_CHEST");
        JsonObject result = ChestSlotPage.compare(step, response, openedWindow,
                index -> ChestCheck.slot(player, openedChest, index));
        result.add("xyz", Json.value(openedAt));
        return result;
    }

    private void checkCapture(ForgeContext ctx, JsonObject step) {
        require(MinecraftServer.getServer().getCurrentPlayerCount() == 1,
                "CAPTURE_PRIVATE", "Screenshots require a private, single-client test");
        ctx.requireLoaded((int) Math.floor(player.posX), (int) Math.floor(player.boundingBox.minY),
                (int) Math.floor(player.posZ));
        require(captureWindow != null && captureWindow == player.openContainer && captureWindow.windowId == window,
                "CAPTURE_PRIVATE", "Container changed during capture");
        boolean valid = Json.flag(step, "gui")
                ? captureWindow != player.inventoryContainer && window > 0 && window <= 255
                        && captureWindow.canInteractWith(player)
                : captureWindow == player.inventoryContainer && window == 0;
        require(valid, "CAPTURE_PRIVATE", "Expected a synchronized container or unobstructed world");
    }

    private void camera(ForgeContext ctx) {
        int x = at[0], y = at[1], z = at[2];
        ctx.load(x, y, z);
        ctx.requireLoaded(x, y - 1, z);
        ctx.requireLoaded(x, y + 1, z);
        require(player.openContainer == player.inventoryContainer && !player.isRiding() && !player.isPlayerSleeping()
                && ctx.world.isAirBlock(x, y, z) && ctx.world.isAirBlock(x, y + 1, z)
                && World.doesBlockHaveSolidTopSurface(ctx.world, x, y - 1, z),
                "CAMERA_OBSTRUCTED", "Camera needs clear feet and head over a solid surface");
    }

    private void prepareChest(ForgeContext ctx, String op, JsonObject step) {
        int x = at[0], y = at[1], z = at[2];
        require(ctx.writable("minecraft:chest"), "PERMISSION_DENIED", "Chests are excluded by server policy");
        ctx.charge(6);
        ctx.requireLoaded(x, y, z);
        ctx.requireLoaded(x, y + 1, z);
        for (int[] d : ChestCheck.NEIGHBOURS) ctx.requireLoaded(x + d[0], y, z + d[1]);
        require(!MinecraftServer.getServer().isBlockProtected(ctx.world, x, y, z, player),
                "PERMISSION_DENIED", "The server protects this position");
        ChestCheck.single(ctx.world, x, y, z);
        Vec3 eye = Vec3.createVectorHelper(player.posX, player.posY + player.getEyeHeight(), player.posZ);
        Vec3 center = Vec3.createVectorHelper(x + 0.5D, y + 0.5D, z + 0.5D);
        require(eye.distanceTo(center) <= Math.min(4.5D, player.theItemInWorldManager.getBlockReachDistance()),
                "OUT_OF_REACH", "The chest is out of reach");
        int px = (int)Math.floor(eye.xCoord), py = (int)Math.floor(eye.yCoord), pz = (int)Math.floor(eye.zCoord);
        // The sight ray can cross up to four chunks at a corner. Avoid implicit world loads.
        ctx.requireLoaded(px, py, pz);
        ctx.requireLoaded(px, py, z);
        ctx.requireLoaded(x, py, pz);
        MovingObjectPosition hit = ctx.world.rayTraceBlocks(eye, center);
        require(hit != null && hit.typeOfHit == MovingObjectPosition.MovingObjectType.BLOCK
                && hit.blockX == x && hit.blockY == y && hit.blockZ == z,
                "OCCLUDED", "The player cannot see the chest");
        if (op.equals("client.open")) {
            require(player.openContainer == player.inventoryContainer && player.inventory.getItemStack() == null
                            && player.getHeldItem() == null && !player.isSneaking(),
                    "UNSAFE_WINDOW", "Use an empty hand with no GUI, cursor stack or sneaking");
            return;
        }
        ContainerChest c = sameChest(ctx);
        window = c.windowId;
        command.addProperty("windowId", window);
        if (op.equals("client.transfer")) {
            require(ctx.writable(Wire.string(step, "item")), "PERMISSION_DENIED", "Item excluded by server policy");
            ChestCheck.source(player, step);
            before = ChestCheck.counts(player, step);
        } else {
            require(op.equals("client.close"), "UNSUPPORTED", "Unknown chest operation");
        }
    }

    private ContainerChest sameChest(ForgeContext ctx) {
        ContainerChest c = ChestCheck.container(player);
        require(c.getLowerChestInventory() == ctx.world.getTileEntity(at[0], at[1], at[2])
                && c.canInteractWith(player), "WRONG_CHEST", "The server window is not the selected chest");
        return c;
    }

    private void verify(ForgeContext ctx, String op, JsonObject step, JsonObject response, JsonObject server) {
        if (op.equals("client.view")) {
            require(Math.abs(player.posX - at[0] - 0.5D) < 0.05D && Math.abs(player.boundingBox.minY - at[1]) < 0.05D
                    && Math.abs(player.posZ - at[2] - 0.5D) < 0.05D, "CAMERA_MOVED", "Camera moved before confirmation");
        } else if (op.equals("client.close")) {
            require(player.openContainer == player.inventoryContainer, "WINDOW_STILL_OPEN", "Close was not confirmed");
            openedChest = null;
            openedAt = null;
        } else {
            ctx.requireLoaded(at[0], at[1], at[2]);
            ContainerChest c = sameChest(ctx);
            require(c.windowId == Wire.number(response.get("windowId"), 1, 255), "WRONG_WINDOW", "Window mismatch");
            if (op.equals("client.open")) {
                openedChest = c;
                openedWindow = c.windowId;
                openedAt = at.clone();
            }
            if (op.equals("client.transfer")) {
                require(c.windowId == window, "WRONG_WINDOW", "Window changed during click");
                int[] after = ChestCheck.counts(player, step);
                int delta = Json.integer(step.get("count")) * (Json.integer(step.get("slot")) < 27 ? 1 : -1);
                if (after[0] != before[0] + delta || after[1] != before[1] - delta) {
                    Problem problem = new Problem("TRANSFER_UNCONFIRMED", "The server did not confirm the requested transfer", at);
                    problem.details.add("before", Json.value(before));
                    problem.details.add("actual", Json.value(after));
                    problem.details.add("expected", Json.value(new int[]{before[0]+delta, before[1]-delta}));
                    throw problem;
                }
                server.add("before", Json.value(before));
                server.add("counts", Json.value(after));
            }
        }
        server.add("xyz", Json.value(at));
        server.addProperty("confirmed", true);
    }

    @Override public void close(ForgeContext ctx) {
        try {
            if (parallel != null) parallel.close(ctx);
        } finally {
            relay.close();
        }
    }
}
