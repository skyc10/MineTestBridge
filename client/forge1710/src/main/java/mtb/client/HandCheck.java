package mtb.client;

import com.google.gson.JsonObject;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;

/** Independent client and server readbacks. Never export tooltips, names, NBT or unrelated inventory items. */
public final class HandCheck {
    private HandCheck() {}

    public static int occupied(EntityPlayer player) {
        int mask = 0;
        for (int i = 0; i < 9; i++) if (player.inventory.getStackInSlot(i) != null) mask |= 1 << i;
        return mask;
    }

    public static int select(EntityPlayer player, boolean screenOpen) {
        return HotbarPlan.select(player.inventory.currentItem, occupied(player),
                screenOpen || player.openContainer != player.inventoryContainer,
                player.inventory.getItemStack() != null, player.isSneaking(), player.isUsingItem());
    }

    public static JsonObject describe(EntityPlayer player) {
        JsonObject data = new JsonObject();
        ItemStack held = player.getHeldItem();
        data.addProperty("selected", player.inventory.currentItem);
        data.addProperty("empty", held == null);
        data.addProperty("count", held == null ? 0 : held.stackSize);
        if (held != null) data.addProperty("item", Item.itemRegistry.getNameForObject(held.getItem()));
        data.addProperty("hasEmptySlot", occupied(player) != 511);
        data.addProperty("cursorOccupied", player.inventory.getItemStack() != null);
        data.addProperty("sneaking", player.isSneaking());
        data.addProperty("usingItem", player.isUsingItem());
        data.addProperty("containerOpen", player.openContainer != player.inventoryContainer);
        return data;
    }
}
