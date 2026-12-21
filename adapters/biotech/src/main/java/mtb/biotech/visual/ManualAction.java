package mtb.biotech.visual;

import com.cleanroommc.modularui.api.widget.IWidget;
import com.cleanroommc.modularui.api.widget.Interactable;
import com.cleanroommc.modularui.screen.ModularContainer;
import com.cleanroommc.modularui.screen.ModularScreen;
import com.cleanroommc.modularui.widget.sizer.Area;
import com.cleanroommc.modularui.widgets.ButtonWidget;
import com.google.gson.JsonObject;
import mtb.biotech.BioTechMod;
import mtb.biotech.Manual;
import mtb.client.Wire;
import mtb.client.api.ClientAction;
import net.minecraft.client.Minecraft;
import net.minecraft.client.entity.EntityClientPlayerMP;
import net.minecraft.client.gui.inventory.GuiContainer;
import net.minecraft.client.settings.GameSettings;
import net.minecraft.entity.player.EntityPlayer.EnumChatVisibility;

import static mtb.biotech.Manual.require;

/** One normal slash command, one enabled MUI2 button callback or one player close per step. */
final class ManualAction implements ClientAction {
    private int ticks;
    private boolean sent;

    private static void open(EntityClientPlayerMP player, GameSettings settings) {
        // Vanilla rejects slash commands with HIDDEN. Restore before control returns to the renderer.
        try {
            settings.chatVisibility = EnumChatVisibility.SYSTEM;
            settings.sendSettingsToServer();
            player.sendChatMessage("/biobook");
        } finally {
            settings.chatVisibility = EnumChatVisibility.HIDDEN;
            settings.sendSettingsToServer();
        }
    }

    private static ButtonWidget<?> target(ModularScreen screen, int button) {
        Area panel = screen.getMainPanel().getArea();
        boolean toggle = button == 0;
        int x = toggle ? 24 : 24 + 90 * (button - 3);
        int y = toggle ? 146 : 199;
        ButtonWidget<?> result = null;
        for (IWidget widget : screen.getMainPanel().getChildren()) {
            if (!(widget instanceof ButtonWidget) || !widget.isEnabled()) continue;
            Area area = widget.getArea();
            if (area.width == (toggle ? 266 : 86) && area.height == (toggle ? 14 : 18)
                    && area.x - panel.x == x && area.y - panel.y == y) {
                require(result == null, "BIO_BUTTON", "Multiple buttons occupy the requested position");
                result = (ButtonWidget<?>) widget;
            }
        }
        return result;
    }

    @Override public JsonObject execute(JsonObject step) {
        require(++ticks <= 200, "BIO_TIMEOUT", "No confirmed manual transition in 200 client ticks");
        Minecraft mc = Minecraft.getMinecraft();
        EntityClientPlayerMP p = mc.thePlayer;
        Manual.empty(p);
        require(mc.renderViewEntity == p && mc.gameSettings.thirdPersonView == 0
                        && mc.gameSettings.chatVisibility == EnumChatVisibility.HIDDEN,
                "BIO_PRIVATE", "Use a first-person test client with chat hidden");
        String op = Wire.string(step,"op");
        boolean open = BioTechMod.OPEN.equals(op), close = BioTechMod.CLOSE.equals(op), turn = BioTechMod.TURN.equals(op);
        require(open || turn || close || BioTechMod.INSPECT.equals(op), "UNSUPPORTED", "Unknown manual action");
        int expected = open ? 0 : (int) Wire.number(step.get("windowId"),1,255);
        if (open && !sent) {
            require(mc.currentScreen == null && p.openContainer == p.inventoryContainer,
                    "BIO_WINDOW", "Use a clear screen");
            sent = true;
            open(p,mc.gameSettings);
            return null;
        }
        if (close && sent) {
            if (mc.currentScreen != null || p.openContainer != p.inventoryContainer) return null;
            JsonObject data = new JsonObject();
            data.addProperty("closed",true);
            data.addProperty("windowId",expected);
            return data;
        }
        if (mc.currentScreen == null && open) return null;
        require(mc.currentScreen instanceof GuiContainer && Manual.WRAPPER.equals(mc.currentScreen.getClass().getName()),
                "BIO_WINDOW", "Use the expected MUI2 screen");
        ModularScreen screen = ModularScreen.getCurrent();
        ModularContainer c = Manual.window(p,true);
        require(screen != null && !screen.isOverlay() && screen.getContainer() == c
                        && ((GuiContainer) mc.currentScreen).inventorySlots == c
                        && Manual.PANEL.equals(screen.getName()) && "biotech".equals(screen.getOwner())
                        && (open || c.windowId == expected), "BIO_WINDOW", "Unexpected client manual window");
        JsonObject leaf = Manual.leaf(c);
        if (leaf == null) return null;
        if (!open) {
            boolean same = Wire.string(leaf,"frameSha256").equals(Wire.string(step,"frameSha256"));
            if (turn && sent) {
                if (same) return null;
            } else require(same,"BIO_CHANGED","Client and server did not start on the same manual leaf");
        }
        if (close) {
            sent = true;
            p.closeScreen();
            return null;
        }
        Area panel = screen.getMainPanel().getArea();
        if (panel.width == 0 || panel.height == 0) return null;
        require(panel.width == 304 && panel.height == 228, "BIO_LAYOUT", "Unexpected manual panel dimensions");
        if (turn && !sent) {
            ButtonWidget<?> button = target(screen, Manual.button(Wire.string(step,"button"), leaf));
            if (button == null) return null;
            sent = true;
            require(button.onMousePressed(0) == Interactable.Result.SUCCESS,
                    "BIO_BUTTON","Manual button did not accept a left click");
            return null;
        }
        JsonObject data = new JsonObject();
        data.addProperty("windowId", c.windowId);
        data.addProperty("screenClass", mc.currentScreen.getClass().getSimpleName());
        data.addProperty("owner", screen.getOwner());
        data.addProperty("panel", screen.getName());
        data.addProperty("width", panel.width);
        data.addProperty("height", panel.height);
        data.addProperty("slotCount", c.inventorySlots.size());
        data.addProperty("interaction", open ? "BIOBOOK" : turn ? "MUI_BUTTON" : "READ");
        data.add("leaf",leaf);
        return data;
    }
}
