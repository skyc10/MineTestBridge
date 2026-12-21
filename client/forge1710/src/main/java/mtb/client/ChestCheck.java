package mtb.client;

import com.google.gson.JsonObject;
import mtb.client.api.ClientFailure;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.init.Blocks;
import net.minecraft.inventory.Container;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.IInventory;
import net.minecraft.inventory.Slot;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.world.World;

/** Both ends check the same single chest, window and exact full stack before a shift click. */
public final class ChestCheck {
    public static final int[][] NEIGHBOURS = {{1,0}, {-1,0}, {0,1}, {0,-1}};

    private ChestCheck() {}

    /** Shared view of public slot fields. Never serialize tag contents, custom names or tooltips. */
    public static JsonObject slot(EntityPlayer player, Container container, int index) {
        Slot slot = container.getSlot(index);
        JsonObject entry = new JsonObject();
        entry.addProperty("slot", index);
        entry.addProperty("local", slot.getSlotIndex());
        entry.addProperty("player", slot.inventory == player.inventory);
        entry.addProperty("x", slot.xDisplayPosition);
        entry.addProperty("y", slot.yDisplayPosition);
        ItemStack item = slot.getStack();
        entry.addProperty("count", item == null ? 0 : item.stackSize);
        if (item != null) {
            entry.addProperty("item", Item.itemRegistry.getNameForObject(item.getItem()));
            entry.addProperty("meta", item.getItemDamage());
            entry.addProperty("hasNbt", item.hasTagCompound());
        }
        return entry;
    }

    public static void single(World world, int x, int y, int z) {
        require(world.blockExists(x, y, z) && world.getBlock(x, y, z) == Blocks.chest,
                "SINGLE_CHEST_REQUIRED", "Expected a loaded vanilla chest");
        for (int[] d : NEIGHBOURS) {
            require(world.blockExists(x + d[0], y, z + d[1]) && world.getBlock(x + d[0], y, z + d[1]) != Blocks.chest,
                    "SINGLE_CHEST_REQUIRED", "Adjacent chest or unloaded neighbour");
        }
    }

    public static void require(boolean condition, String code, String message) {
        if (!condition) throw new ClientFailure(code, message);
    }

    public static ContainerChest container(EntityPlayer player) {
        require(player.openContainer != null && player.openContainer.getClass() == ContainerChest.class,
                "CHEST_NOT_OPEN", "A vanilla chest must be open");
        ContainerChest c = (ContainerChest) player.openContainer;
        require(c.getLowerChestInventory().getSizeInventory() == 27 && c.inventorySlots.size() == 63
                && player.inventory.getItemStack() == null, "UNSAFE_WINDOW", "Expected a 27-slot chest and empty cursor");
        return c;
    }

    public static int[] counts(EntityPlayer player, JsonObject step) {
        IInventory chest = container(player).getLowerChestInventory();
        int[] counts = new int[2];
        for (int i = 0; i < 36; i++) {
            ItemStack item = player.inventory.getStackInSlot(i);
            if (matches(item, step)) counts[0] += item.stackSize;
        }
        for (int i = 0; i < 27; i++) {
            ItemStack item = chest.getStackInSlot(i);
            if (matches(item, step)) counts[1] += item.stackSize;
        }
        return counts;
    }

    private static boolean matches(ItemStack stack, JsonObject step) {
        return stack != null && !stack.hasTagCompound()
                && Wire.string(step, "item").equals(Item.itemRegistry.getNameForObject(stack.getItem()))
                && stack.getItemDamage() == (step.has("meta") ? Wire.number(step.get("meta"), 0, 32767) : 0);
    }

    public static int source(EntityPlayer player, JsonObject step) {
        ContainerChest c = container(player);
        int slot = (int) Wire.number(step.get("slot"), 0, 62);
        int count = (int) Wire.number(step.get("count"), 1, 64);
        ItemStack stack = c.getSlot(slot).getStack();
        require(matches(stack, step) && stack.stackSize == count && count <= stack.getMaxStackSize(),
                "STACK_MISMATCH", "Shift click requires the requested complete stack without NBT");
        for (int i = slot < 27 ? 27 : 0; i < (slot < 27 ? 63 : 27); i++) {
            // Require a spare slot even when merging could suffice. Avoid partial transfers.
            if (c.getSlot(i).getStack() == null) return slot;
        }
        throw new ClientFailure("DESTINATION_FULL", "A spare destination slot is required");
    }

    /** A dual-client test may only touch a lone, untagged vanilla stone in slot zero. */
    public static int[] sharedCounts(EntityPlayer player, boolean spareRequired) {
        ContainerChest c = container(player);
        JsonObject filter = new JsonObject();
        filter.addProperty("item", "minecraft:stone");
        ItemStack first = c.getSlot(0).getStack();
        require(first == null || (matches(first, filter) && first.stackSize == 1),
                "STACK_MISMATCH", "Expected one stone in the shared slot or an empty slot");
        for (int i = 1; i < 27; i++) {
            require(c.getSlot(i).getStack() == null, "STACK_MISMATCH", "Unexpected contents in the shared chest");
        }
        require(!spareRequired || player.inventory.getFirstEmptyStack() >= 0,
                "DESTINATION_FULL", "A spare player inventory slot is required");
        return counts(player, filter);
    }
}
