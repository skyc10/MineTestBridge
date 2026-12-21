package mtb.client.visual;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;
import java.util.function.BooleanSupplier;
import java.util.function.IntSupplier;
import mtb.client.ChestSample;
import mtb.client.TickHistory;
import net.minecraft.inventory.IInvBasic;
import net.minecraft.inventory.InventoryBasic;

/** Dirty notifications on the client's chest inventory. No container synchronization or packet hooks. */
final class ClientSlotTrace implements IInvBasic {
    private final Thread owner = Thread.currentThread();
    private final int windowId;
    private final List<JsonObject> changes = new ArrayList<>(TickHistory.CLIENT_ROWS);
    private InventoryBasic inventory;
    private BooleanSupplier sameWindow;
    private IntSupplier readSlot;
    private long nextSample, callbacks, omitted;
    private int initial, previous;
    private boolean localClick;
    private volatile boolean unavailable;

    ClientSlotTrace(InventoryBasic inventory, int windowId, long tick, BooleanSupplier sameWindow, IntSupplier readSlot) {
        this.windowId = windowId;
        this.nextSample = tick;
        this.sameWindow = sameWindow;
        this.readSlot = readSlot;
        try {
            if (inventory.getClass() != InventoryBasic.class || inventory.getSizeInventory() != 27
                    || windowId < 1 || windowId > 255 || !sameWindow.getAsBoolean()) {
                unavailable = true;
                close();
                return;
            }
            initial = previous = readSlot.getAsInt();
            this.inventory = inventory;
            inventory.func_110134_a(this);
        } catch (RuntimeException | LinkageError ignored) {
            unavailable = true;
            close();
        }
    }

    @Override public void onInventoryChanged(InventoryBasic source) {
        if (Thread.currentThread() != owner) {
            unavailable = true;
            return;
        }
        if (unavailable || inventory == null || inventory != source) return;
        try {
            // Never remove listeners inside markDirty's loop. Detach after the callback returns.
            if (!sameWindow.getAsBoolean()) {
                unavailable = true;
                return;
            }
            int current = readSlot.getAsInt();
            callbacks++;
            if (current == previous) return;
            previous = current;
            JsonObject row = new JsonObject();
            row.addProperty("tick", nextSample);
            row.addProperty("slot0", current);
            row.addProperty("localClick", localClick);
            if (changes.size() == TickHistory.CLIENT_ROWS) {
                changes.remove(TickHistory.CLIENT_ROWS / 2);
                omitted++;
            }
            changes.add(row);
        } catch (RuntimeException | LinkageError ignored) {
            unavailable = true;
        }
    }

    void clicking(boolean value) { localClick = value; }

    void sampled(long tick) {
        nextSample = tick + 1;
        if (inventory == null) return;
        try {
            if (!sameWindow.getAsBoolean()) unavailable = true;
        } catch (RuntimeException | LinkageError ignored) {
            unavailable = true;
        }
        if (unavailable) close();
    }

    JsonObject finish() {
        if (unavailable) return ChestSample.unavailable();
        JsonArray rows = new JsonArray();
        for (JsonObject change : changes) rows.add(change);
        JsonObject segment = new JsonObject();
        segment.addProperty("windowId", windowId);
        segment.addProperty("initial", initial);
        segment.addProperty("callbacks", callbacks);
        segment.addProperty("omittedChanges", omitted);
        segment.add("changes", rows);
        initial = previous;
        callbacks = omitted = 0;
        changes.clear();
        return segment;
    }

    void close() {
        InventoryBasic current = inventory;
        inventory = null;
        sameWindow = null;
        readSlot = null;
        if (current == null) return;
        try {
            current.func_110132_b(this);
        } catch (RuntimeException | LinkageError ignored) {
            unavailable = true;
        }
    }
}
