package mtb.client;

import com.google.gson.JsonObject;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.inventory.Container;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;

/** Fixed stone-only observations. No additional interaction checks, slot callbacks, or synchronization. */
public final class ChestSample {
    private ChestSample() {}

    private static int stone(ItemStack stack) {
        if (stack == null) return 0;
        return "minecraft:stone".equals(Item.itemRegistry.getNameForObject(stack.getItem()))
                && !stack.hasTagCompound() && stack.getItemDamage() == 0 ? stack.stackSize : -1;
    }

    public static JsonObject read(EntityPlayer player, boolean target) {
        Container window = player.openContainer;
        JsonObject state = new JsonObject();
        state.addProperty("windowId", window == null ? -1 : window.windowId);
        state.addProperty("cursorOccupied", player.inventory.getItemStack() != null);
        int count = 0;
        for (int i = 0; i < 36; i++) count += Math.max(0, stone(player.inventory.getStackInSlot(i)));
        state.addProperty("playerStone", count);
        if (target && window != null && window.getClass() == ContainerChest.class && window.inventorySlots.size() == 63) {
            state.addProperty("slot0", stone(((ContainerChest) window).getLowerChestInventory().getStackInSlot(0)));
            state.addProperty("cachedSlot0", window.inventoryItemStacks.isEmpty() ? -1 : stone(window.inventoryItemStacks.get(0)));
            state.addProperty("canClick", window.isPlayerNotUsingContainer(player));
        }
        return state;
    }

    public static JsonObject unavailable() {
        JsonObject state = new JsonObject();
        state.addProperty("unavailable", true);
        return state;
    }
}
