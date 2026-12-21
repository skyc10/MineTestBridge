package mtb.forge;

import net.minecraft.inventory.IInventory;
import net.minecraft.item.ItemStack;

import static mtb.forge.ActorWorld.at;

/**
 * An isolated audit of an inventory click sequence. These copies are never inserted into a
 * container. Compare every slot, including non-target NBT, after the window has closed.
 */
final class ActorBalance {
    private final ItemStack[] initial;
    private final IInventory source;

    ActorBalance(IInventory source) {
        this.source = source;
        initial = new ItemStack[source.getSizeInventory()];
        for (int i = 0; i < initial.length; i++) {
            initial[i] = ItemStack.copyItemStack(source.getStackInSlot(i));
        }
    }

    void unchanged(int[] a) {
        verify(-1, null, 0, a);
    }

    /** A number key can replace one whole stack, with a second hotbar slot used for staging. */
    void exchange(int slot, ItemStack incoming, int spare, ItemStack staged, int[] a) {
        if (source.getSizeInventory() != initial.length || slot < 0 || slot >= initial.length
                || spare == slot || spare < -1 || spare >= initial.length || spare == -1 && staged != null) {
            throw at("CONSERVATION", "Unexpected swap inventory layout", a);
        }
        for (int i = 0; i < initial.length; i++) {
            ItemStack expected = i == slot ? incoming : i == spare ? staged : initial[i];
            if (!ItemStack.areItemStacksEqual(expected, source.getStackInSlot(i))) {
                throw at("CONSERVATION", "Unexpected inventory change at slot " + i, a);
            }
        }
    }

    void verify(int slot, ItemStack identity, int delta, int[] a) {
        if (source.getSizeInventory() != initial.length || slot >= initial.length || slot < -1
                || (slot == -1) != (delta == 0)) {
            throw at("CONSERVATION", "Inventory layout changed", a);
        }
        for (int i = 0; i < initial.length; i++) {
            ItemStack expected = initial[i];
            if (i == slot) {
                if (identity == null || (expected != null && (!expected.isItemEqual(identity)
                        || !ItemStack.areItemStackTagsEqual(expected, identity)))) {
                    throw at("CONSERVATION", "Item changed before click at slot " + i, a);
                }
                int remaining = (expected == null ? 0 : expected.stackSize) + delta;
                if (remaining < 0 || remaining > Math.min(source.getInventoryStackLimit(), identity.getMaxStackSize())) {
                    throw at("CONSERVATION", "Invalid quantity at slot " + i, a);
                }
                expected = remaining == 0 ? null : identity.copy();
                if (expected != null) expected.stackSize = remaining;
            }
            if (!ItemStack.areItemStacksEqual(expected, source.getStackInSlot(i))) {
                throw at("CONSERVATION", "Unexpected inventory change at slot " + i, a);
            }
        }
    }
}
