package mtb.gtclient.visual;

import com.cleanroommc.modularui.screen.ModularContainer;
import com.cleanroommc.modularui.screen.ModularScreen;
import com.google.gson.JsonObject;
import cpw.mods.fml.common.eventhandler.Event;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import gregtech.api.modularui2.GTGuis;
import mtb.client.Wire;
import mtb.client.api.ClientAction;
import mtb.gtclient.Furnace;
import mtb.gtclient.GtClientMod;
import net.minecraft.client.Minecraft;
import net.minecraft.client.entity.EntityClientPlayerMP;
import net.minecraft.client.gui.inventory.GuiContainer;
import net.minecraft.util.MovingObjectPosition;
import net.minecraftforge.event.ForgeEventFactory;
import net.minecraftforge.event.entity.player.PlayerInteractEvent;

import static mtb.gtclient.Furnace.require;

/** Sends a single normal client block-use or window-close action. Never synthesizes the UI. */
final class FurnaceAction implements ClientAction {
    private int ticks;
    private boolean sent;

    @Override public JsonObject execute(JsonObject step) {
        require(++ticks <= 200, "GT_GUI_TIMEOUT", "No matching furnace or GUI response in 200 client ticks");
        String op = Wire.string(step, "op");
        boolean open = GtClientMod.OPEN.equals(op), close = GtClientMod.CLOSE.equals(op);
        require(open || close || GtClientMod.INSPECT.equals(op), "UNSUPPORTED", "Unknown GT client operation");
        Minecraft mc = Minecraft.getMinecraft();
        EntityClientPlayerMP player = mc.thePlayer;
        int[] p = Furnace.at(step);
        Furnace.emptyHand(player);
        require(GTGuis.GLOBAL_SWITCH_MUI2 && mc.renderViewEntity == player && mc.gameSettings.thirdPersonView == 0,
                "GT_GUI_PRECONDITION", "Requires GT ModularUI2 and first-person view");
        int expected = open ? 0 : (int) Wire.number(step.get("windowId"), 1, 255);
        if (close && sent) {
            if (mc.currentScreen != null || player.openContainer != player.inventoryContainer) return null;
            JsonObject data = new JsonObject();
            data.addProperty("closed", true);
            data.addProperty("windowId", expected);
            return data;
        }
        IGregTechTileEntity tile = Furnace.find(mc.theWorld, p);
        if (open && !sent) {
            require(mc.currentScreen == null && player.openContainer == player.inventoryContainer,
                    "GT_WRONG_WINDOW", "Use a clear screen");
            if (tile == null) return null; // world/chunk sync may lag behind a client.view
            MovingObjectPosition hit = mc.objectMouseOver;
            if (hit == null || hit.typeOfHit != MovingObjectPosition.MovingObjectType.BLOCK
                    || hit.blockX != p[0] || hit.blockY != p[1] || hit.blockZ != p[2]) return null;
            require(hit.hitVec != null && hit.sideHit >= 0 && hit.sideHit <= 5
                            && player.getPosition(1F).distanceTo(hit.hitVec) <= mc.playerController.getBlockReachDistance(),
                    "OUT_OF_REACH", "The furnace is too far from the player");
            PlayerInteractEvent event = ForgeEventFactory.onPlayerInteract(player,
                    PlayerInteractEvent.Action.RIGHT_CLICK_BLOCK, p[0], p[1], p[2], hit.sideHit, mc.theWorld);
            require(!event.isCanceled() && event.useBlock != Event.Result.DENY, "EVENT_CANCELLED",
                    "Client-side furnace interaction rejected");
            sent = true;
            if (mc.playerController.onPlayerRightClick(player, mc.theWorld, null,
                    p[0], p[1], p[2], hit.sideHit, hit.hitVec)) player.swingItem();
            return null;
        }
        require(tile != null, "GT_TILE_CHANGED", "The client lost the target furnace");
        if (open && mc.currentScreen == null) return null;
        // The optional wrapper interfaces belong to NEA/LWJGL3ify. Match the fixed wrapper class
        // and use MUI2's public current-screen API, so neither add-on is a compile dependency.
        require(mc.currentScreen instanceof GuiContainer && mc.currentScreen.getClass().getName()
                        .equals("com.cleanroommc.modularui.screen.GuiContainerWrapper"),
                "GT_WRONG_WINDOW", "Only the GT ModularUI2 container is supported");
        GuiContainer gui = (GuiContainer) mc.currentScreen;
        ModularContainer c = Furnace.window(player, p);
        ModularScreen screen = ModularScreen.getCurrent();
        require(gui.inventorySlots == c && screen != null && !screen.isOverlay() && screen.getContainer() == c
                        && "gregtech".equals(screen.getOwner()) && Furnace.NAME.equals(screen.getName())
                        && (open || c.windowId == expected),
                "GT_WRONG_WINDOW", "Wrong machine panel or window ID");
        if (close) {
            sent = true;
            player.closeScreen();
            return null;
        }
        JsonObject data = new JsonObject();
        data.addProperty("windowId", c.windowId);
        data.addProperty("screenClass", gui.getClass().getSimpleName());
        data.addProperty("owner", screen.getOwner());
        data.addProperty("panel", screen.getName());
        data.addProperty("slotCount", c.inventorySlots.size());
        data.addProperty("width", gui.width);
        data.addProperty("height", gui.height);
        if (open) data.addProperty("interaction", "RIGHT_CLICK_BLOCK");
        else PanelReader.describe(screen, tile.getMetaTileEntity(), data);
        return data;
    }
}
