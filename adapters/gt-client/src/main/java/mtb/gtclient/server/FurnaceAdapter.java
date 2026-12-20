package mtb.gtclient.server;

import com.cleanroommc.modularui.screen.ModularContainer;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import gregtech.api.modularui2.GTGuis;
import java.util.Arrays;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import mtb.client.server.ClientRelay;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import mtb.gtclient.Furnace;
import mtb.gtclient.GtClientMod;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.inventory.IInventory;
import net.minecraft.server.MinecraftServer;
import net.minecraft.util.MovingObjectPosition;
import net.minecraft.util.Vec3;

import static mtb.core.Json.obj;
import static mtb.gtclient.Furnace.require;

/** One authenticated cold furnace, real network player and window per scenario. */
final class FurnaceAdapter implements ForgeAdapter {
    private final ClientRelay relay = new ClientRelay();
    private EntityPlayerMP player;
    private IGregTechTileEntity tile;
    private ModularContainer window;
    private int[] target;
    private int windowId;
    private long opened;
    private String reading, captureSha;
    private JsonObject command;

    @Override public JsonObject execute(ForgeContext ctx, JsonObject step) {
        int[] p = Json.pos(step, "at");
        try {
            String op = Json.str(step, "op", "");
            require(ctx.allowed(ctx.actorId), "PERMISSION_DENIED", "The paired client needs action permission");
            EntityPlayerMP live = relay.player(ctx);
            require(player == null || player == live, "CLIENT_RECONNECTED", "Connection changed during furnace task");
            require(MinecraftServer.getServer().getCurrentPlayerCount() == 1, "CAPTURE_PRIVATE",
                    "Use a private single-client test session");
            if (command == null) begin(ctx, live, step, op, p);
            JsonObject response = relay.exchange(ctx, command);
            if (response == null) return null;
            JsonObject result = confirm(ctx, op, response);
            command = null;
            return result;
        } catch (ClientFailure error) {
            throw new Problem(error.code, error.getMessage(), p);
        }
    }

    private static JsonObject prior(ForgeContext ctx, String id, String expected) {
        if (!ctx.results.containsKey(id)) return null;
        for (JsonElement value : ctx.scenario.getAsJsonArray("steps")) {
            JsonObject candidate = value.getAsJsonObject();
            if (id.equals(Json.str(candidate, "id", "")) && expected.equals(Json.str(candidate, "op", ""))) {
                return ctx.results.get(id);
            }
        }
        return null;
    }

    private void begin(ForgeContext ctx, EntityPlayerMP live, JsonObject step, String op, int[] p) {
        boolean open = GtClientMod.OPEN.equals(op);
        require(open || GtClientMod.INSPECT.equals(op) || GtClientMod.CLOSE.equals(op),
                "UNSUPPORTED", "Unknown GT client operation");
        Furnace.emptyHand(live);
        ctx.requireLoaded(p[0], p[1], p[2]);
        ctx.charge(open ? 5 : 1);
        captureSha = null;
        if (open) {
            require(player == null && live.openContainer == live.inventoryContainer, "GT_WRONG_WINDOW",
                    "Start with a clear screen. Only one furnace opening per task is allowed");
            reading = Json.str(step, "reading", "");
            FurnaceProof.baseline(prior(ctx, reading, "gt.read"), p);
            require(GTGuis.GLOBAL_SWITCH_MUI2, "UNSUPPORTED", "This adapter requires the GT ModularUI2 switch");
            player = live;
            target = p;
            tile = Furnace.find(ctx.world, target);
            require(tile != null, "GT_NOT_FURNACE", "Expected a loaded LV electric furnace");
            require(!MinecraftServer.getServer().isBlockProtected(ctx.world, p[0], p[1], p[2], player),
                    "PERMISSION_DENIED", "Server protects the target");
            checkSight(ctx);
        } else {
            require(live == player && window != null && Arrays.equals(p, target), "GT_WRONG_WINDOW",
                    "Open this furnace in the same task first");
            checkWindow();
            if (step.has("capture")) {
                String id = Json.str(step, "capture", "");
                captureSha = FurnaceProof.capture(prior(ctx, id, "client.capture"), id, windowId, opened, ctx.tick, p);
            }
        }
        idle(ctx);
        command = obj("op", op, "id", step.get("id"), "at", p);
        if (!open) command.addProperty("windowId", windowId);
    }

    private void checkSight(ForgeContext ctx) {
        Vec3 eye = Vec3.createVectorHelper(player.posX, player.posY + player.getEyeHeight(), player.posZ);
        Vec3 center = Vec3.createVectorHelper(target[0] + 0.5D, target[1] + 0.5D, target[2] + 0.5D);
        require(eye.distanceTo(center) <= Math.min(4.5D, player.theItemInWorldManager.getBlockReachDistance()),
                "OUT_OF_REACH", "The electric furnace is too far away");
        int x = (int) Math.floor(eye.xCoord), y = (int) Math.floor(eye.yCoord), z = (int) Math.floor(eye.zCoord);
        ctx.requireLoaded(x, y, z);
        ctx.requireLoaded(x, y, target[2]);
        ctx.requireLoaded(target[0], y, z);
        MovingObjectPosition hit = ctx.world.rayTraceBlocks(eye, center);
        require(hit != null && hit.typeOfHit == MovingObjectPosition.MovingObjectType.BLOCK
                        && hit.blockX == target[0] && hit.blockY == target[1] && hit.blockZ == target[2],
                "OCCLUDED", "The player cannot see the electric furnace");
    }

    private void idle(ForgeContext ctx) {
        require(Furnace.find(ctx.world, target) == tile, "GT_TILE_CHANGED", "Furnace identity changed");
        // GT may assign the first interacting player to an unowned machine.
        require(tile.getOwnerUuid() != null && !"Player".equals(tile.getOwnerName()),
                "GT_UNOWNED", "Use a previously placed, owned furnace fixture");
        require(!tile.isActive() && tile.getStoredEU() == 0, "GT_BUSY", "Expected an unpowered idle furnace");
        IInventory inventory = tile;
        int n = inventory.getSizeInventory();
        require(n > 0 && n <= 64, "GT_INVENTORY", "Unexpected furnace inventory");
        for (int i = 0; i < n; i++) {
            require(inventory.getStackInSlot(i) == null, "GT_INVENTORY", "Use an empty furnace fixture");
        }
    }

    private void checkWindow() {
        require(Furnace.window(player, target) == window && window.windowId == windowId
                && window.canInteractWith(player), "GT_WRONG_WINDOW", "Furnace window changed or interaction denied");
    }

    private JsonObject confirm(ForgeContext ctx, String op, JsonObject response) {
        ctx.requireLoaded(target[0], target[1], target[2]);
        idle(ctx);
        if (GtClientMod.OPEN.equals(op)) {
            window = Furnace.window(player, target);
            windowId = window.windowId;
            opened = ctx.tick;
        }
        require(Wire.number(response.get("windowId"), 1, 255) == windowId,
                "GT_WRONG_WINDOW", "Client and server window mismatch");
        JsonObject server = obj("xyz", target, "tick", ctx.tick, "windowId", windowId,
                "name", Furnace.NAME, "reading", reading, "confirmed", true);
        if (GtClientMod.CLOSE.equals(op)) {
            require(player.openContainer == player.inventoryContainer && Json.flag(response, "closed"),
                    "WINDOW_STILL_OPEN", "The furnace GUI did not close on both ends");
            window = null;
            server.addProperty("closed", true);
        } else {
            checkWindow();
            require(Furnace.SCREEN.equals(Json.str(response, "screenClass", ""))
                            && Furnace.NAME.equals(Json.str(response, "panel", ""))
                            && Json.num(response, "slotCount", -1) == window.inventorySlots.size(),
                    "GT_WINDOW_MISMATCH", "Client and server disagree on the visible furnace");
            server.addProperty("slotCount", window.inventorySlots.size());
            if (captureSha != null) server.addProperty("captureSha256", captureSha);
        }
        return obj("source", "network_client", "xyz", target, "client", response, "server", server);
    }

    @Override public void close(ForgeContext ctx) {
        try {
            // Only a positively identified window of this exact task can be dismissed on failure.
            if (window != null && player.openContainer == window && window.windowId == windowId
                    && player.inventory.getItemStack() == null && !player.isDead
                    && player.worldObj == ctx.world && player.playerNetServerHandler != null
                    && player.playerNetServerHandler.netManager.isChannelOpen()) {
                player.closeScreen();
            }
        } finally {
            relay.close();
        }
    }
}
