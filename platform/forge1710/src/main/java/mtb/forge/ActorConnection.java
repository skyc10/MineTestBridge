package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import io.netty.buffer.Unpooled;
import java.io.IOException;
import mtb.core.Problem;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.inventory.Container;
import net.minecraft.inventory.Slot;
import net.minecraft.item.ItemStack;
import net.minecraft.network.NetHandlerPlayServer;
import net.minecraft.network.NetworkManager;
import net.minecraft.network.Packet;
import net.minecraft.network.PacketBuffer;
import net.minecraft.network.play.client.C0EPacketClickWindow;
import net.minecraft.network.play.server.S32PacketConfirmTransaction;
import net.minecraft.server.MinecraftServer;

import static mtb.core.Json.obj;

/**
 * An in-process server handler. No channel, login, world player list or client.
 * Keep the server's own transaction decision and discard all other outbound packets.
 */
final class ActorConnection extends NetHandlerPlayServer {
    private short sequence;
    private JsonObject reply;

    ActorConnection(MinecraftServer server, EntityPlayerMP actor) {
        super(server, new NetworkManager(false), actor);
    }

    static void checkStack(ItemStack stack) {
        if (stack == null) return;
        PacketBuffer bytes = new PacketBuffer(Unpooled.buffer());
        try {
            bytes.writeItemStackToBuffer(stack);
            if (!ItemStack.areItemStacksEqual(bytes.readItemStackFromBuffer(), stack)) {
                throw new Problem("UNSUPPORTED", "Target cannot round-trip in C0E");
            }
        } catch (IOException e) {
            throw new Problem("CLICK_IO", e.toString());
        } finally {
            bytes.release();
        }
    }

    @Override
    public void sendPacket(Packet packet) {
        if (!(packet instanceof S32PacketConfirmTransaction)) return;
        reply = confirm((S32PacketConfirmTransaction)packet);
    }

    static JsonObject confirm(S32PacketConfirmTransaction packet) {
        // The confirmation's accessor methods are stripped by FML on dedicated servers.
        PacketBuffer bytes = new PacketBuffer(Unpooled.buffer(4));
        try {
            packet.writePacketData(bytes);
            return obj("window", bytes.readUnsignedByte(), "transaction", bytes.readShort(),
                    "accepted", bytes.readBoolean());
        } catch (IOException e) {
            throw new Problem("CONFIRMATION_IO", e.toString());
        } finally {
            bytes.release();
        }
    }

    static C0EPacketClickWindow request(int window, int slot, int button, short transaction, ItemStack seen) {
        return request(window, slot, button, transaction, 0, seen);
    }

    static C0EPacketClickWindow request(int window, int slot, int button, short transaction, int mode, ItemStack seen) {
        if (button < 0 || !(mode == 0 && button <= 1 || mode == 2 && button <= 8 && seen == null)) {
            throw new Problem("INVALID_ARGUMENT", "Expected an ordinary click or a hotbar number key");
        }
        // The populated constructor is @SideOnly(CLIENT). Decode the 1.7.10 wire format locally.
        C0EPacketClickWindow request = new C0EPacketClickWindow();
        PacketBuffer bytes = new PacketBuffer(Unpooled.buffer());
        try {
            bytes.writeByte(window);
            bytes.writeShort(slot);
            bytes.writeByte(button);
            bytes.writeShort(transaction);
            bytes.writeByte(mode);
            bytes.writeItemStackToBuffer(seen);
            request.readPacketData(bytes);
            if (!ItemStack.areItemStacksEqual(request.func_149546_g(), seen)) {
                throw new Problem("UNSUPPORTED", "Stack cannot round-trip in C0E");
            }
            return request;
        } catch (IOException e) {
            throw new Problem("CLICK_IO", e.toString());
        } finally {
            bytes.release();
        }
    }

    /**
     * Submit a normal left/right click with the slot as last seen by this actor.
     * A stale view must be allowed to produce a true server-side rejection.
     */
    boolean click(Slot slot, int button, ItemStack seen, JsonArray receipts) {
        return click(slot, button, 0, seen, receipts);
    }

    boolean numberKey(Slot slot, int hotbar, JsonArray receipts) {
        // GuiContainer only permits number keys with an empty cursor. In mode 2 vanilla
        // Container.slotClick returns null even on success, so the C0E prediction is null.
        if (playerEntity.inventory.getItemStack() != null) {
            throw new Problem("BUSY", "Number keys require an empty cursor");
        }
        return click(slot, hotbar, 2, null, receipts);
    }

    private boolean click(Slot slot, int button, int mode, ItemStack seen, JsonArray receipts) {
        Container window = playerEntity.openContainer;
        if (slot.slotNumber < 0 || slot.slotNumber >= window.inventorySlots.size()
                || !window.canInteractWith(playerEntity) || !window.isPlayerNotUsingContainer(playerEntity)
                || window.getSlot(slot.slotNumber) != slot) {
            throw new Problem("CONTAINER_REFUSED", "Container is no longer available");
        }
        short transaction = ++sequence;
        C0EPacketClickWindow request = request(window.windowId, slot.slotNumber, button, transaction, mode, seen);
        reply = null;
        processClickWindow(request);
        if (reply == null || reply.get("window").getAsInt() != window.windowId
                || reply.get("transaction").getAsShort() != transaction) {
            throw new Problem("NO_CONFIRMATION", "Missing or mismatched server S32");
        }
        reply.addProperty("slot", slot.slotNumber);
        reply.addProperty("button", button);
        reply.addProperty("mode", mode);
        receipts.add(reply);
        return reply.get("accepted").getAsBoolean();
    }
}
