package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.entity.player.InventoryPlayer;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.IInventory;
import net.minecraft.inventory.Slot;
import net.minecraft.item.ItemStack;
import net.minecraft.tileentity.TileEntityChest;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;
import static mtb.forge.ActorInventory.count;
import static mtb.forge.ActorInventory.slots;
import static mtb.forge.ActorInventory.stack;
import static mtb.forge.ActorWorld.at;

/** One single-stack exchange, confined to a live ContainerChest on the calling tick. */
final class ActorTrade {
    private final ForgeContext ctx;
    private final EntityPlayerMP player;
    private final TileEntityChest box;
    private final int[] a;
    private final ItemStack requested;
    private final boolean withdrawing;
    private final int[] beforeCounts;
    private final ActorBalance bagBalance, boxBalance;
    private final JsonArray receipts = new JsonArray();
    private Slot source, destination;
    private ItemStack observed;
    boolean accepted;
    final JsonObject log;

    ActorTrade(ForgeContext ctx, ActorOps.Member member, TileEntityChest box, int[] a,
            ItemStack requested, boolean withdrawing) {
        this.ctx = ctx;
        this.player = member.located();
        this.box = box;
        this.a = a;
        this.requested = requested;
        this.withdrawing = withdrawing;
        this.beforeCounts = counts();
        this.bagBalance = new ActorBalance(player.inventory);
        this.boxBalance = new ActorBalance(box);
        this.log = obj("xyz", a, "actor", member.id, "kind", member.kind, "tick", ctx.tick, "networked", false,
                "uuid", player.getUniqueID().toString(), "profile", player.getGameProfile().getName(),
                "path", "NetHandlerPlayServer.processClickWindow", "request", stack(requested),
                "before", snapshot(), "receipts", receipts, "beforeCounts", beforeCounts);
    }

    private int[] counts() {
        int bag = count(player.inventory, requested);
        int chest = count(box, requested);
        return withdrawing ? new int[]{chest, bag} : new int[]{bag, chest};
    }

    private JsonObject snapshot() {
        return obj("player", slots(player.inventory), "box", slots(box), "cursor", stack(player.inventory.getItemStack()));
    }

    static ContainerChest open(ForgeContext ctx, EntityPlayerMP player, TileEntityChest box, int[] a,
            JsonObject log) {
        if (player.openContainer != player.inventoryContainer || player.inventory.getItemStack() != null) {
            throw at("BUSY", "Expected an empty cursor and no open container", a);
        }
        // Never allow a failed chest click to place the item being tested.
        int selected = player.inventory.currentItem;
        try {
            if (player.getHeldItem() != null) {
                int empty = player.inventory.getFirstEmptyStack();
                if (empty < 0 || empty > 8) throw at("OCCUPIED", "Opening requires an empty hotbar slot", a);
                player.inventory.currentItem = empty;
            }
            if (player.getHeldItem() != null) throw at("OCCUPIED", "Opening requires an empty hand", a);
            JsonArray events = new JsonArray();
            log.add("events", events);
            JsonObject interaction = ActorWorld.activate(ctx, player, a, -1, events);
            log.add("interaction", interaction);
            if (!interaction.get("handled").getAsBoolean() || !(player.openContainer instanceof ContainerChest)) {
                throw at("CONTAINER_REFUSED", "Activation did not open a chest", a);
            }
            ContainerChest window = (ContainerChest)player.openContainer;
            if (window.getLowerChestInventory() != box || !window.canInteractWith(player)) {
                throw at("CONTAINER_REFUSED", "Wrong or inaccessible chest", a);
            }
            return window;
        } finally {
            player.inventory.currentItem = selected;
        }
    }

    private int size(IInventory bag) {
        return bag instanceof InventoryPlayer ? ((InventoryPlayer)bag).mainInventory.length : bag.getSizeInventory();
    }

    void prepare(int fromSlot, int toSlot) {
        IInventory from = withdrawing ? box : player.inventory;
        IInventory to = withdrawing ? player.inventory : box;
        if (fromSlot < -1 || toSlot < -1 || fromSlot >= size(from) || toSlot >= size(to)) {
            throw at("INVALID_SLOT", "Outside source or destination inventory", a);
        }
        ContainerChest window = open(ctx, player, box, a, log);
        bagBalance.unchanged(a);
        boxBalance.unchanged(a);
        for (int i = 0; i < size(from); i++) {
            if (fromSlot >= 0 && i != fromSlot) continue;
            Slot slot = window.getSlotFromInventory(from, i);
            ItemStack s = slot == null ? null : slot.getStack();
            if (s != null && s.isItemEqual(requested) && s.stackSize >= requested.stackSize
                    && slot.canTakeStack(player)) {
                observed = s.copy();
                source = slot;
                break;
            }
        }
        if (source == null) throw at("INSUFFICIENT_ITEMS", "No single matching source stack", a);
        for (int i = 0; i < size(to); i++) {
            if (toSlot >= 0 && i != toSlot) continue;
            Slot slot = window.getSlotFromInventory(to, i);
            if (slot == null || !slot.isItemValid(observed) || !to.isItemValidForSlot(i, observed)) continue;
            ItemStack s = slot.getStack();
            int capacity = Math.min(slot.getSlotStackLimit(), observed.getMaxStackSize());
            if (s != null && (!s.isItemEqual(observed) || !ItemStack.areItemStackTagsEqual(observed, s))) continue;
            if (capacity - (s == null ? 0 : s.stackSize) < requested.stackSize) continue;
            destination = slot;
            break;
        }
        if (destination == null) throw at("NO_CAPACITY", "No valid destination slot", a);
        if (source.inventory != from || destination.inventory != to || source == destination
                || fromSlot >= 0 && source.getSlotIndex() != fromSlot
                || toSlot >= 0 && destination.getSlotIndex() != toSlot) {
            throw at("CONTAINER_REFUSED", "Container mapped a different inventory or slot", a);
        }
        log.addProperty("fromSlot", source.getSlotIndex());
        log.addProperty("toSlot", destination.getSlotIndex());
        log.add("observed", stack(observed));
    }

    boolean click(boolean racing) {
        ActorConnection handler = (ActorConnection)player.playerNetServerHandler;
        try {
            if (!ItemStack.areItemStacksEqual(observed, source.getStack())
                    && !(racing && source.getStack() == null)) {
                throw at("TRANSACTION_MISMATCH", "Source changed after selection", a);
            }
            if (player.inventory.getItemStack() != null || ActorWorld.chest(ctx, a) != box) {
                throw at("TRANSACTION_MISMATCH", "Chest or cursor changed before pickup", a);
            }
            // Validate both wire representations before taking the source off its slot.
            ActorConnection.checkStack(destination.getStack());
            if (!handler.click(source, 0, observed, receipts)) {
                if (racing && player.inventory.getItemStack() == null && source.getStack() == null) {
                    log.addProperty("code", "STALE_SLOT");
                    return false;
                }
                throw at("TRANSACTION_REJECTED", "Source click rejected by server", a);
            }
            if (!ItemStack.areItemStacksEqual(observed, player.inventory.getItemStack())) {
                throw at("TRANSACTION_MISMATCH", "Unexpected cursor after pickup", a);
            }
            if (observed.stackSize == requested.stackSize) {
                place(handler, destination, 0);
            } else {
                // Place one per right click and return the unrequested remainder to its own slot.
                for (int i = 0; i < requested.stackSize; i++) place(handler, destination, 1);
                place(handler, source, 0);
            }
            if (player.inventory.getItemStack() != null) {
                throw at("TRANSACTION_MISMATCH", "Unexpected item on cursor", a);
            }
            accepted = true;
            return true;
        } finally {
            int[] now = counts();
            log.add("after", snapshot());
            log.add("afterCounts", arr(now[0], now[1]));
            log.addProperty("accepted", accepted);
        }
    }

    private void place(ActorConnection handler, Slot slot, int button) {
        if (!handler.click(slot, button, slot.getStack(), receipts)) {
            throw at("TRANSACTION_REJECTED", "Server rejected slot " + slot.slotNumber, a);
        }
    }

    void verifyContest() {
        if (accepted) verify();
        else bagBalance.unchanged(a);
    }

    void verify() {
        int[] after = counts();
        if (ActorWorld.chest(ctx, a) != box || !accepted || player.openContainer != player.inventoryContainer
                || player.inventory.getItemStack() != null
                || beforeCounts[0] - after[0] != requested.stackSize
                || after[1] - beforeCounts[1] != requested.stackSize) {
            throw at("CONSERVATION", "Transfer did not match both live inventories", a);
        }
        int quantity = requested.stackSize;
        if (withdrawing) {
            boxBalance.verify(source.getSlotIndex(), observed, -quantity, a);
            bagBalance.verify(destination.getSlotIndex(), observed, quantity, a);
        } else {
            bagBalance.verify(source.getSlotIndex(), observed, -quantity, a);
            boxBalance.verify(destination.getSlotIndex(), observed, quantity, a);
        }
        log.addProperty("verifiedAfterClose", true);
    }
}
