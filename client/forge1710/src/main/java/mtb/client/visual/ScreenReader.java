package mtb.client.visual;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import cpw.mods.fml.common.eventhandler.SubscribeEvent;
import java.lang.ref.WeakReference;
import java.util.List;
import mtb.client.Wire;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiButton;
import net.minecraft.client.gui.GuiScreen;
import net.minecraft.client.gui.inventory.GuiContainer;
import net.minecraft.client.gui.inventory.GuiChest;
import net.minecraft.client.gui.inventory.GuiInventory;
import net.minecraft.client.resources.I18n;
import net.minecraft.inventory.Container;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.IInventory;
import net.minecraft.inventory.Slot;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraftforge.client.event.GuiScreenEvent;

/** Uses only public events and container APIs. Chat and arbitrary text inputs are never collected. */
public final class ScreenReader {
    private WeakReference<GuiScreen> screen = new WeakReference<>(null);
    private WeakReference<List<?>> buttons = new WeakReference<>(null);
    private long draws;
    private long chestInits;
    private WeakReference<GuiScreen> lastDraw = new WeakReference<>(null);

    @SubscribeEvent public void onDraw(GuiScreenEvent.DrawScreenEvent.Post event) {
        draws++;
        if (lastDraw.get() != event.gui) lastDraw = new WeakReference<>(event.gui);
    }

    long draws() { return draws; }
    long chestInits() { return chestInits; }

    boolean matches(long before, GuiScreen expected) {
        return expected == null ? draws == before : draws == before + 1 && lastDraw.get() == expected;
    }

    @SubscribeEvent public void onInit(GuiScreenEvent.InitGuiEvent.Post event) {
        if (event.gui instanceof GuiChest) chestInits++;
        if (event.gui instanceof GuiContainer) {
            screen = new WeakReference<>(event.gui);
            buttons = new WeakReference<List<?>>(event.buttonList);
        }
    }

    private static String text(String value) {
        if (value == null) return "";
        return value.substring(0, Math.min(96, value.length())).replaceAll("[\\p{Cntrl}]", "");
    }

    JsonObject inspect(Minecraft mc, JsonObject step) {
        GuiScreen gui = mc.currentScreen;
        JsonObject data = new JsonObject();
        data.addProperty("screen", gui == null ? "world" : gui.getClass().getName());
        boolean container = gui instanceof GuiContainer;
        data.addProperty("container", container);
        data.addProperty("language", mc.gameSettings.language);
        if (!container) {
            data.addProperty("reason", gui == null ? "NO_GUI" : "NON_CONTAINER_REDACTED");
            return data;
        }
        data.addProperty("width", gui.width);
        data.addProperty("height", gui.height);
        Container c = ((GuiContainer)gui).inventorySlots;
        data.addProperty("windowId", c.windowId);
        data.addProperty("windowClass", c.getClass().getName());
        if (c instanceof ContainerChest) {
            IInventory inv = ((ContainerChest)c).getLowerChestInventory();
            data.addProperty("title", text(inv.hasCustomInventoryName() ? inv.getInventoryName()
                    : I18n.format(inv.getInventoryName())));
        } else if (gui instanceof GuiInventory) {
            data.addProperty("title", text(I18n.format("container.inventory")));
        } else {
            data.addProperty("textUnavailable", "No title provider for this window");
        }
        JsonArray controls = new JsonArray();
        List<?> visibleList = buttons.get();
        if (screen.get() == gui && visibleList != null) {
            data.addProperty("buttonCount", visibleList.size());
            for (Object raw : visibleList) {
                if (controls.size() == 24) break;
                if (!(raw instanceof GuiButton)) continue;
                GuiButton button = (GuiButton) raw;
                JsonObject b = new JsonObject();
                b.addProperty("id", button.id);
                b.addProperty("text", text(button.displayString));
                b.addProperty("enabled", button.enabled);
                b.addProperty("visible", button.visible);
                b.addProperty("x", button.xPosition);
                b.addProperty("y", button.yPosition);
                b.addProperty("width", button.width);
                b.addProperty("height", button.height);
                controls.add(b);
            }
            data.add("buttons", controls);
            data.addProperty("buttonsTruncated", controls.size() < visibleList.size());
        } else {
            data.addProperty("buttonsUnavailable", "Missing Forge InitGuiEvent");
        }
        int offset = step.has("offset") ? (int)Wire.number(step.get("offset"), 0, 1000000) : 0;
        int limit = step.has("limit") ? (int)Wire.number(step.get("limit"), 1, 64) : 32;
        JsonArray slots = new JsonArray();
        data.addProperty("slotCount", c.inventorySlots.size());
        data.addProperty("offset", offset);
        for (int i = offset; i < c.inventorySlots.size() && i < offset + limit; i++) {
            Slot s = c.getSlot(i);
            JsonObject entry = new JsonObject();
            entry.addProperty("slot", i);
            entry.addProperty("local", s.getSlotIndex());
            entry.addProperty("player", s.inventory == mc.thePlayer.inventory);
            entry.addProperty("x", s.xDisplayPosition);
            entry.addProperty("y", s.yDisplayPosition);
            ItemStack item = s.getStack();
            entry.addProperty("count", item == null ? 0 : item.stackSize);
            if (item != null) {
                entry.addProperty("item", Item.itemRegistry.getNameForObject(item.getItem()));
                entry.addProperty("meta", item.getItemDamage());
                entry.addProperty("hasNbt", item.hasTagCompound());
            }
            slots.add(entry);
        }
        data.addProperty("more", offset + slots.size() < c.inventorySlots.size());
        data.add("slots", slots);
        return data;
    }
}
