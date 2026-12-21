package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.entity.player.InventoryPlayer;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.IInventory;
import net.minecraft.inventory.Slot;
import net.minecraft.item.ItemStack;

import static mtb.core.Json.obj;
import static mtb.forge.ActorInventory.key;
import static mtb.forge.ActorInventory.stack;
import static mtb.forge.ActorWorld.at;
import static mtb.forge.ActorWorld.permitted;

/** One-tick number-key exchange. Only the player's native container handler may write either inventory. */
final class ActorSwap {
    interface NumberKey {
        void press(Slot hovered, int button);
    }

    private final InventoryPlayer bag;
    private final IInventory box;
    private final int[] a;
    private final int slot, hotbar, spare, selected;
    private final ActorBalance bagBalance, boxBalance;
    private final ItemStack fromBox, fromBar;
    private final long total;
    final JsonArray clicks = new JsonArray();

    static void range(int slot, int hotbar, int[] a) {
        if (slot < 0 || slot > 26 || hotbar < 0 || hotbar > 8) {
            throw at("INVALID_SLOT", "Single chest slot 0..26 and hotbar 0..8 required", a);
        }
    }

    ActorSwap(InventoryPlayer bag, IInventory box, int slot, int hotbar, int[] a) {
        range(slot, hotbar, a);
        if (box.getSizeInventory() != 27 || bag.mainInventory.length < 9) {
            throw at("CONTAINER_REFUSED", "Expected a single chest and a hotbar", a);
        }
        this.bag = bag;
        this.box = box;
        this.a = a;
        this.slot = slot;
        this.hotbar = hotbar;
        selected = bag.currentItem;
        fromBox = ItemStack.copyItemStack(box.getStackInSlot(slot));
        fromBar = ItemStack.copyItemStack(bag.getStackInSlot(hotbar));
        int available = bag.getFirstEmptyStack();
        spare = fromBox != null && fromBar != null && available >= 0 && available < 9 ? available : -1;
        bagBalance = new ActorBalance(bag);
        boxBalance = new ActorBalance(box);
        total = countAll(bag) + countAll(box);
    }

    private static long countAll(IInventory inv) {
        long count = 0;
        for (int i = 0; i < inv.getSizeInventory(); i++) {
            ItemStack item = inv.getStackInSlot(i);
            if (item != null) count += item.stackSize;
        }
        return count;
    }

    JsonObject snapshot() {
        ItemStack left = box.getStackInSlot(slot), right = bag.getStackInSlot(hotbar);
        return obj("box", stack(left), "hotbar", stack(right),
                "spareHotbar", spare < 0 ? null : spare, "spare", spare < 0 ? null : stack(bag.getStackInSlot(spare)),
                "selected", bag.currentItem, "cursor", stack(bag.getItemStack()), "total", countAll(bag) + countAll(box),
                "sameNbt", left != null && right != null ? ItemStack.areItemStackTagsEqual(left,right) : null);
    }

    void authorize(ForgeContext ctx) {
        permitted(ctx,"minecraft:chest");
        if (fromBox != null) permitted(ctx,key(fromBox));
        if (fromBar != null) permitted(ctx,key(fromBar));
        preflight();
    }

    void preflight() {
        if (bag.getItemStack() != null) throw at("BUSY", "Expected an empty cursor", a);
        if (ItemStack.areItemStacksEqual(fromBox,fromBar)) {
            throw at("NO_CHANGE", "Both slots are empty or their stacks are indistinguishable", a);
        }
        if (fromBox != null && fromBar != null && spare < 0) {
            throw at("OCCUPIED", "Opening and staging require an empty hotbar slot", a);
        }
    }

    private Slot mapped(ContainerChest window, IInventory inventory, int index) {
        Slot found = window.getSlotFromInventory(inventory,index);
        int expected = inventory == box ? index : 54 + index;
        if (found == null || found.inventory != inventory || found.getSlotIndex() != index
                || found.slotNumber != expected || window.getSlot(expected) != found
                || !ItemStack.areItemStacksEqual(found.getStack(), inventory.getStackInSlot(index))) {
            throw at("CONTAINER_REFUSED", "Unrecognized chest or hotbar slot mapping", a);
        }
        return found;
    }

    private void accepts(Slot dest, ItemStack incoming) {
        if (incoming == null) return;
        int max = Math.min(dest.getSlotStackLimit(), Math.min(dest.inventory.getInventoryStackLimit(),
                incoming.getMaxStackSize()));
        if (incoming.stackSize <= 0 || incoming.stackSize > max || !dest.isItemValid(incoming)
                || !dest.inventory.isItemValidForSlot(dest.getSlotIndex(),incoming)) {
            throw at("NO_CAPACITY", "Cannot insert a whole stack into window slot " + dest.slotNumber, a);
        }
    }

    private void checkWindow(EntityPlayer player, ContainerChest window) {
        if (player.inventory != bag || player.openContainer != window || window.getLowerChestInventory() != box
                || window.inventorySlots.size() != 63 || !window.canInteractWith(player)
                || !window.isPlayerNotUsingContainer(player) || bag.getItemStack() != null
                || bag.currentItem != selected) {
            throw at("CONTAINER_REFUSED", "Chest, hotbar or cursor changed during the exchange", a);
        }
    }

    private void verify(ItemStack chest, ItemStack bar, ItemStack staged) {
        if (bag.getItemStack() != null || bag.currentItem != selected || countAll(bag) + countAll(box) != total) {
            throw at("CONSERVATION", "Cursor, selection or combined quantity changed", a);
        }
        boxBalance.exchange(slot,chest,-1,null,a);
        bagBalance.exchange(hotbar,bar,spare,staged,a);
    }

    private void move(EntityPlayer player, ContainerChest window, Slot hovered, Slot button, NumberKey key,
            ItemStack chest, ItemStack bar, ItemStack staged) {
        checkWindow(player,window);
        if (mapped(window,hovered.inventory,hovered.getSlotIndex()) != hovered
                || mapped(window,bag,button.getSlotIndex()) != button
                || !hovered.canTakeStack(player) || !button.canTakeStack(player)
                || hovered.getHasStack() == button.getHasStack()) {
            throw at("CONTAINER_REFUSED", "Number key requires one occupied and one empty slot", a);
        }
        accepts(hovered,button.getStack());
        accepts(button,hovered.getStack());
        JsonObject phase = obj("slot", hovered.slotNumber, "button", button.getSlotIndex(), "mode", 2);
        clicks.add(phase);
        try {
            key.press(hovered,button.getSlotIndex());
            checkWindow(player,window);
            verify(chest,bar,staged);
            phase.addProperty("verified",true);
        } finally {
            // An error preserves every confirmed prefix and the actual resulting state. No retry.
            phase.add("after",snapshot());
        }
    }

    void run(EntityPlayer player, ContainerChest window, NumberKey key) {
        preflight();
        checkWindow(player,window);
        Slot left = mapped(window,box,slot), right = mapped(window,bag,hotbar);
        if (!left.canTakeStack(player) || !right.canTakeStack(player)) {
            throw at("CONTAINER_REFUSED", "A target slot is locked", a);
        }
        accepts(left,fromBar);
        accepts(right,fromBox);
        Slot extra = spare < 0 ? null : mapped(window,bag,spare);
        if (extra != null) {
            if (!extra.canTakeStack(player)) throw at("CONTAINER_REFUSED", "Staging slot is locked", a);
            accepts(extra,fromBox);
        }
        bagBalance.unchanged(a);
        boxBalance.unchanged(a);
        if (extra == null) {
            move(player,window,left,right,key,fromBar,fromBox,null);
        } else {
            // In 1.7.10 a direct mode-2 click on a full chest slot with a full hotbar key
            // sends the displaced hotbar stack through addItemStackToInventory, possibly
            // merging it into unrelated slots. Use only one-sided number-key moves.
            move(player,window,left,extra,key,null,fromBar,fromBox);
            move(player,window,left,right,key,fromBar,null,fromBox);
            move(player,window,extra,right,key,fromBar,fromBox,null);
        }
    }

    void verifyAfterClose(EntityPlayer player) {
        if (player.inventory != bag || player.openContainer != player.inventoryContainer) {
            throw at("CONSERVATION", "Player did not close the exchange window", a);
        }
        verify(fromBar,fromBox,null);
    }
}
