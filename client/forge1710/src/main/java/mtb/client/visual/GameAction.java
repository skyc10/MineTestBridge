package mtb.client.visual;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import mtb.client.ChestCheck;
import mtb.client.DisconnectSafety;
import mtb.client.HandCheck;
import mtb.client.Wire;
import mtb.client.api.ClientAction;
import mtb.client.api.ClientFailure;
import net.minecraft.client.Minecraft;
import net.minecraft.client.entity.EntityClientPlayerMP;
import net.minecraft.client.gui.inventory.GuiChest;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.util.MathHelper;
import net.minecraft.util.MovingObjectPosition;
import net.minecraft.util.Vec3;
import net.minecraftforge.event.ForgeEventFactory;
import net.minecraftforge.event.entity.player.PlayerInteractEvent;
import org.lwjgl.opengl.GL11;

import static mtb.client.ChestCheck.require;

final class GameAction implements ClientAction {
    private final ScreenReader screens;
    private final ClientChestTimeline timeline;
    private int ticks;
    private boolean clicked;
    private boolean slotCanTake;
    private boolean clickReturnedStack;
    private int[] before;
    private int[] immediateCounts;
    private int previousSlot;
    private int hotbar;

    GameAction(ScreenReader screens, ClientChestTimeline timeline) {
        this.screens = screens;
        this.timeline = timeline;
    }

    @Override public JsonObject execute(JsonObject step) {
        Minecraft mc = Minecraft.getMinecraft();
        EntityClientPlayerMP p = mc.thePlayer;
        String op = Wire.string(step, "op");
        ticks++;
        if (op.equals("client.gui")) return screens.inspect(mc, step);
        if (op.equals("client.pose")) {
            JsonObject data = pose(mc);
            data.add("hand", HandCheck.describe(p));
            return data;
        }
        // ClientProxy has already required the local allowActions opt-in. Observation only.
        if (op.equals("client.authorizeDisconnect")) {
            require("viewer".equals(p.getCommandSenderName()) && step.entrySet().size() == 2,
                    "PERMISSION_DENIED", "Only the isolated viewer may authorize logout");
            require(mc.currentScreen == null && mc.renderViewEntity == p && DisconnectSafety.idle(p)
                    && !mc.gameSettings.keyBindAttack.getIsKeyPressed() && !mc.gameSettings.keyBindUseItem.getIsKeyPressed(),
                    "UNSAFE_WINDOW", "Close the GUI and stop using items before logout");
            JsonObject consent = new JsonObject();
            consent.addProperty("authorized", true);
            consent.addProperty("idle", true);
            return consent;
        }
        if (op.equals("client.emptyHand")) return emptyHand(mc, p, step);
        if (ticks > 200) throw new ClientFailure("CLIENT_TIMEOUT", op
                + (clicked ? " awaiting window response" : " awaiting target") + " for 200 client ticks");
        JsonArray at = step.getAsJsonArray("at");
        require(at != null && at.size() == 3, "INVALID_POSITION", "Expected an XYZ position");
        int x = (int) Wire.number(at.get(0), -30000000, 30000000);
        int y = (int) Wire.number(at.get(1), 0, 255);
        int z = (int) Wire.number(at.get(2), -30000000, 30000000);
        if (op.equals("client.view")) {
            require(mc.currentScreen == null && mc.gameSettings.thirdPersonView == 0, "CAMERA_OBSTRUCTED",
                    "Close the GUI and use first person before positioning the camera");
            if (step.has("authorizeOnly")) {
                JsonObject auth = new JsonObject();
                auth.addProperty("authorized", true);
                return auth;
            }
            if (Math.abs(p.posX - x - 0.5D) > 0.05D || Math.abs(p.boundingBox.minY - y) > 0.05D
                    || Math.abs(p.posZ - z - 0.5D) > 0.05D || !mc.theWorld.blockExists(x, y, z)
                    || Math.abs(MathHelper.wrapAngleTo180_float(p.rotationYaw - step.get("yaw").getAsFloat())) > 0.5F
                    || Math.abs(p.rotationPitch - step.get("pitch").getAsFloat()) > 0.5F) return null;
            return pose(mc);
        }
        ChestCheck.single(mc.theWorld, x, y, z);
        if (op.equals("client.open")) return open(mc, p, x, y, z);
        if (op.equals("client.close") && clicked) {
            if (p.openContainer != p.inventoryContainer || mc.currentScreen != null) return null;
            JsonObject closed = new JsonObject();
            closed.addProperty("closed", true);
            return closed;
        }
        ContainerChest c = ChestCheck.container(p);
        require(mc.currentScreen instanceof GuiChest && Wire.number(step.get("windowId"), 1, 255) == c.windowId,
                "WRONG_WINDOW", "Client window changed");
        if (op.equals("client.sharedSlot")) return sharedSlot(mc, p, c, step);
        if (op.equals("client.close")) {
            clicked = true;
            if (timeline != null) {
                timeline.marker("closeCallTick", ticks);
                timeline.stopSlots();
            }
            p.closeScreen();
            return null;
        }
        require(op.equals("client.transfer"), "UNSUPPORTED", "Unknown client operation");
        if (!clicked) {
            int slot = ChestCheck.source(p, step);
            before = ChestCheck.counts(p, step);
            slotCanTake = c.getSlot(slot).canTakeStack(p);
            clicked = true;
            clickReturnedStack = mc.playerController.windowClick(c.windowId, slot, 0, 1, p) != null;
            immediateCounts = ChestCheck.counts(p, step);
            return null;
        }
        JsonObject data = new JsonObject();
        data.addProperty("windowId", c.windowId);
        data.addProperty("click", "shift_left");
        data.addProperty("slotCanTake", slotCanTake);
        data.addProperty("clickReturnedStack", clickReturnedStack);
        data.add("before", numbers(before[0], before[1]));
        data.add("immediateCounts", numbers(immediateCounts[0], immediateCounts[1]));
        int[] counts = ChestCheck.counts(p, step);
        data.add("predictedCounts", numbers(counts[0], counts[1]));
        return data;
    }

    // Internal relay command only. Both clients use the same fixed vanilla slot and click mode.
    private JsonObject sharedSlot(Minecraft mc, EntityClientPlayerMP p, ContainerChest c, JsonObject step) {
        require(((GuiChest) mc.currentScreen).inventorySlots == c && p.inventory.getItemStack() == null
                && !p.isSneaking(), "UNSAFE_WINDOW", "Shared chest is not the active screen");
        boolean race = step.get("click").getAsBoolean();
        int[] counts = ChestCheck.sharedCounts(p, race && !clicked);
        if (race && !clicked) {
            // A faster peer may already have taken the stone. Clicking the empty slot cannot mint another stack.
            before = counts;
            slotCanTake = c.getSlot(0).canTakeStack(p);
            clicked = true;
            if (timeline != null) {
                timeline.marker("clickTick", ticks);
                timeline.counts("beforeClick", before);
                timeline.clicking(true);
            }
            try {
                clickReturnedStack = mc.playerController.windowClick(c.windowId, 0, 0, 1, p) != null;
            } finally {
                if (timeline != null) timeline.clicking(false);
            }
            immediateCounts = ChestCheck.sharedCounts(p, false);
            if (timeline != null) timeline.counts("afterClick", immediateCounts);
            return null;
        }
        // Return the final *observed* counts even on a timeout. The server independently
        // compares them and records any persistent phantom stack before closing the GUI.
        if (!race && ticks < 200 && (counts[0] != Wire.number(step.get("playerCount"), 0, Integer.MAX_VALUE)
                || counts[1] != Wire.number(step.get("chestCount"), 0, 1))) return null;
        JsonObject data = new JsonObject();
        data.addProperty("elapsedClientTicks", ticks);
        data.addProperty("windowId", c.windowId);
        data.addProperty("slot", 0);
        data.addProperty("screenClass", mc.currentScreen.getClass().getSimpleName());
        if (race) {
            data.addProperty("click", "shift_left");
            data.addProperty("sourceAlreadyEmpty", before[1] == 0);
            data.addProperty("slotCanTake", slotCanTake);
            data.addProperty("clickReturnedStack", clickReturnedStack);
            data.add("before", numbers(before[0], before[1]));
            data.add("immediateCounts", numbers(immediateCounts[0], immediateCounts[1]));
            data.add("predictedCounts", numbers(counts[0], counts[1]));
        } else {
            data.add("counts", numbers(counts[0], counts[1]));
            if (counts[1] == 1) data.addProperty("item", "minecraft:stone");
        }
        return data;
    }

    private JsonObject emptyHand(Minecraft mc, EntityClientPlayerMP p, JsonObject step) {
        int target = (int) Wire.number(step.get("targetSlot"), 0, 8);
        int local = HandCheck.select(p, mc.currentScreen != null || mc.renderViewEntity != p);
        require(local == target, "HOTBAR_CHANGED", "Client and server selected different empty slots");
        if (ticks == 1) {
            previousSlot = p.inventory.currentItem;
            hotbar = HandCheck.occupied(p);
            require(previousSlot == Wire.number(step.get("previousSlot"), 0, 8), "HOTBAR_CHANGED",
                    "Client and server held slots differ");
            if (previousSlot != target) {
                p.inventory.currentItem = target;
                // Vanilla syncCurrentPlayItem emits C09PacketHeldItemChange and updates the controller cache.
                mc.playerController.updateController();
            }
            return null;
        }
        require(p.inventory.currentItem == target && p.getHeldItem() == null && HandCheck.occupied(p) == hotbar,
                "HOTBAR_CHANGED", "Client hand or hotbar changed during selection");
        JsonObject data = new JsonObject();
        data.addProperty("previousSlot", previousSlot);
        data.addProperty("changed", previousSlot != target);
        data.addProperty("method", previousSlot == target ? "already_empty" : "PlayerControllerMP.updateController");
        data.add("hand", HandCheck.describe(p));
        return data;
    }

    private JsonObject open(Minecraft mc, EntityClientPlayerMP p, int x, int y, int z) {
        if (clicked) {
            if (!(mc.currentScreen instanceof GuiChest)) return null;
            ContainerChest c = ChestCheck.container(p);
            if (timeline != null) timeline.opened(mc, c, ticks);
            JsonObject data = new JsonObject();
            data.addProperty("windowId", c.windowId);
            data.addProperty("slotCount", c.inventorySlots.size());
            return data;
        }
        require(mc.currentScreen == null && p.openContainer == p.inventoryContainer && p.inventory.getItemStack() == null
                && p.getHeldItem() == null && !p.isSneaking() && mc.renderViewEntity == p,
                "UNSAFE_WINDOW", "Empty hand, first person and no screen required");
        if (ticks == 1) {
            Vec3 eye = p.getPosition(1F);
            double dx = x + 0.5D - eye.xCoord, dy = y + 0.5D - eye.yCoord, dz = z + 0.5D - eye.zCoord;
            p.rotationYaw = (float) Math.toDegrees(Math.atan2(-dx, dz));
            p.rotationPitch = (float) -Math.toDegrees(Math.atan2(dy, Math.sqrt(dx * dx + dz * dz)));
            return null;
        }
        MovingObjectPosition hit = mc.objectMouseOver;
        if (hit == null || hit.typeOfHit != MovingObjectPosition.MovingObjectType.BLOCK
                || hit.blockX != x || hit.blockY != y || hit.blockZ != z) return null;
        require(p.getPosition(1F).distanceTo(hit.hitVec) <= mc.playerController.getBlockReachDistance(),
                "OUT_OF_REACH", "The hit is too far from the player");
        require(!ForgeEventFactory.onPlayerInteract(p, PlayerInteractEvent.Action.RIGHT_CLICK_BLOCK, x, y, z,
                hit.sideHit, mc.theWorld).isCanceled(), "EVENT_CANCELLED", "Client-side use was cancelled");
        clicked = true;
        if (timeline != null) timeline.marker("openCallTick", ticks);
        if (mc.playerController.onPlayerRightClick(p, mc.theWorld, null, x, y, z, hit.sideHit, hit.hitVec)) p.swingItem();
        return null;
    }

    static JsonArray numbers(Number... values) {
        JsonArray array = new JsonArray();
        for (Number value : values) array.add(new JsonPrimitive(value));
        return array;
    }

    static JsonObject pose(Minecraft mc) {
        EntityClientPlayerMP p = mc.thePlayer;
        JsonObject data = new JsonObject();
        data.addProperty("screenOpen", mc.currentScreen != null);
        data.addProperty("windowId", p.openContainer == null ? -1 : p.openContainer.windowId);
        data.addProperty("cursorOccupied", p.inventory.getItemStack() != null);
        data.add("position", numbers(p.posX, p.boundingBox.minY, p.posZ));
        data.add("eye", numbers(p.posX, p.posY, p.posZ));
        data.addProperty("yaw", p.rotationYaw);
        data.addProperty("pitch", p.rotationPitch);
        data.addProperty("thirdPerson", mc.gameSettings.thirdPersonView);
        data.addProperty("thirdPersonView", mc.gameSettings.thirdPersonView);
        data.addProperty("hudHidden", mc.gameSettings.hideGUI);
        data.addProperty("fov", mc.gameSettings.fovSetting);
        data.addProperty("viewDistance", mc.gameSettings.renderDistanceChunks);
        data.addProperty("fancyGraphics", mc.gameSettings.fancyGraphics);
        data.addProperty("width", mc.displayWidth);
        data.addProperty("height", mc.displayHeight);
        data.add("gl", RendererProbe.describe(GL11.glGetString(GL11.GL_VENDOR),
                GL11.glGetString(GL11.GL_RENDERER), GL11.glGetString(GL11.GL_VERSION)));
        return data;
    }
}
