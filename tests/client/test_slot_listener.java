package mtb.client.visual;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import mtb.client.TickHistory;
import mtb.client.Wire;
import net.minecraft.inventory.InventoryBasic;

/** Exercise the real 1.7.10 listener list without starting a game. Slot readings are synthetic integers. */
final class SlotListenerChecks {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    public static void main(String[] args) throws Exception {
        InventoryBasic box = new InventoryBasic("test", false, 27);
        int[] slot = {1};
        ClientSlotTrace observer = new ClientSlotTrace(box, 6, 9, () -> true, () -> slot[0]);
        observer.sampled(9);
        check(observer.finish().get("callbacks").getAsLong() == 0);
        box.markDirty();
        observer.clicking(true);
        slot[0] = 0;
        box.markDirty();
        box.markDirty();
        observer.clicking(false);
        slot[0] = 1;
        box.markDirty();
        observer.sampled(10);
        slot[0] = 0;
        box.markDirty();
        observer.sampled(11);
        JsonObject segment = observer.finish();
        check(segment.get("callbacks").getAsLong() == 5 && segment.get("initial").getAsInt() == 1);
        JsonArray rows = segment.getAsJsonArray("changes");
        check(rows.size() == 3 && rows.get(0).getAsJsonObject().get("localClick").getAsBoolean());
        check(!rows.get(1).getAsJsonObject().get("localClick").getAsBoolean());
        check(rows.get(1).getAsJsonObject().get("tick").getAsLong() == 10);
        check(rows.get(2).getAsJsonObject().get("tick").getAsLong() == 11);

        TickHistory history = new TickHistory(TickHistory.CLIENT_ROWS);
        for (int i = 12; i <= 43; i++) {
            slot[0] = (i + 1) % 2;
            box.markDirty();
            observer.sampled(i);
            JsonObject sample = new JsonObject();
            sample.addProperty("slot0", slot[0]);
            history.add(i, i, sample);
        }
        JsonObject full = observer.finish();
        check(full.get("initial").getAsInt() == 0 && full.get("omittedChanges").getAsLong() == 16);
        JsonArray kept = full.getAsJsonArray("changes");
        check(kept.size() == 16 && kept.get(7).getAsJsonObject().get("tick").getAsLong() == 19);
        check(kept.get(8).getAsJsonObject().get("tick").getAsLong() == 36);
        JsonObject trace = new JsonObject();
        trace.addProperty("acceptedTick", 12);
        trace.addProperty("replyTick", 43);
        trace.add("observations", history.snapshot());
        trace.add("slotTrace", full);
        check(TickHistory.validTrace(Wire.decode(Wire.encode(trace))));
        full.addProperty("callbacks", "false");
        check(!TickHistory.validTrace(trace));
        observer.close();
        observer.close();
        box.markDirty();
        check(observer.finish().get("callbacks").getAsLong() == 0);

        int[] reads = {0}, following = {0};
        ClientSlotTrace broken = new ClientSlotTrace(box, 6, 1, () -> true, () -> {
            if (reads[0]++ > 0) throw new LinkageError();
            return 0;
        });
        box.func_110134_a(source -> following[0]++);
        box.markDirty();
        check(following[0] == 1); // Must not remove self and skip the next listener in markDirty's loop.
        broken.sampled(1);
        check(broken.finish().get("unavailable").getAsBoolean());
        box.markDirty();
        check(reads[0] == 2 && following[0] == 2);

        boolean[] current = {true};
        ClientSlotTrace changed = new ClientSlotTrace(box, 6, 1, () -> current[0], () -> 1);
        current[0] = false;
        changed.sampled(1);
        check(changed.finish().get("unavailable").getAsBoolean());
        ClientSlotTrace thread = new ClientSlotTrace(box, 6, 1, () -> true, () -> 1);
        Thread other = new Thread(() -> thread.onInventoryChanged(null));
        other.start();
        other.join();
        thread.sampled(2);
        check(thread.finish().get("unavailable").getAsBoolean());
        for (InventoryBasic unsupported : new InventoryBasic[]{
                new InventoryBasic("large", false, 54), new InventoryBasic("modded", false, 27) {} }) {
            ClientSlotTrace invalid = new ClientSlotTrace(unsupported, 6, 1, () -> true, () -> 0);
            check(invalid.finish().get("unavailable").getAsBoolean());
        }
        System.out.println(segment);
    }
}
