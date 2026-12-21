package mtb.qz;

import club.heiqi.qz_architect.core.content.ContentSemantics;
import club.heiqi.qz_architect.core.instance.Materials;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.UUID;

/** Exercise Qz's released Source and Page types directly. This does not start Forge or a game. */
public final class CheckSourceSlots {
    private CheckSourceSlots() {}

    private static void check(boolean value) {
        if (!value) throw new AssertionError("Unexpected Qz source behavior");
    }

    private static void rejects(Runnable attempt, String message) {
        try {
            attempt.run();
            throw new AssertionError("Expected rejection: " + message);
        } catch (IllegalArgumentException rejected) {
            check(rejected.getMessage().contains(message));
        }
    }

    private static Materials.Source wool(int slot, int count) {
        return new Materials.Source(slot, "wool", "minecraft:wool", 3, false, "example", count);
    }

    private static Materials.Page page(Materials.Source... sources) {
        return new Materials.Page(new UUID(1, 2), 0, 1, false, false, false, "",
                Collections.emptyList(), Arrays.asList(sources));
    }

    private static JsonArray issue(int slot, int amount) {
        JsonArray rows = new JsonArray();
        JsonObject row = new JsonObject();
        row.addProperty("slot", slot);
        row.addProperty("item", "minecraft:wool");
        row.addProperty("meta", 3);
        row.addProperty("count", amount);
        rows.add(row);
        return rows;
    }

    /** Reconstruct the reported 36..18 issue with a minimal synthetic extended backpack. */
    private static void replayT01(List<Materials.Source> issued) {
        Object[] legacy = new Object[37];
        int lowest = 64, highest = 0, count = 0;
        check(issued.size() == 19);
        for (int i = 0; i < issued.size(); i++) {
            int oldSlot = legacy.length - 1 - i;
            Materials.Source row = issued.get(i);
            check(row.slot == 35 - i && oldSlot == row.slot + 1);
            legacy[oldSlot] = row;
            lowest = Math.min(lowest, row.available);
            highest = Math.max(highest, row.available);
            count += row.available;
            if (oldSlot == 36) {
                check(row.identity.equals("minecraft:stonebrick") && row.damage == 0 && row.available == 64);
                rejects(() -> new Materials.Source(oldSlot, row.key, row.identity, row.damage, false, row.name,
                        row.available), "背包槽位或数量无效");
            } else {
                check(new Materials.Source(oldSlot, row.key, row.identity, row.damage, false, row.name,
                        row.available).slot == oldSlot);
            }
        }
        check(legacy[18] != null && legacy[17] == null && count == 979 && lowest == 7 && highest == 64);
        check(SourceSlots.outside(legacy, i -> true) == 36);
        System.out.println("T01 regression: 37 slots, 19 stacks, 36..18 rejected, 35..17 accepted");
    }

    /** Use the real decoded palette with synthetic plain 64-item stacks and unrelated occupied hotbar slots. */
    private static void card(String path, String sha, int expectedItems, int expectedStacks) throws Exception {
        CardData card = new CardData(Paths.get(path), sha, CardData.MAX_CELLS, ContentSemantics.snapshot());
        for (int length : new int[]{36, 37, 40, 54}) {
            Object[] backpack = new Object[length];
            Object book = new Object();
            Arrays.fill(backpack, 0, 4, book);
            List<Integer> free = SourceSlots.free(backpack);
            JsonArray issued = new JsonArray();
            int count = 0;
            List<Materials.Source> rows = new ArrayList<>();
            for (int i = 1; i < card.palette.size(); ++i) {
                CardData.Tile tile = card.palette.get(i);
                for (int remaining = tile.count; remaining > 0; remaining -= 64) {
                    int slot = free.get(rows.size());
                    int stack = Math.min(64, remaining);
                    count += stack;
                    rows.add(new Materials.Source(slot, "example", tile.key, tile.meta, false, "example", stack));
                    JsonObject row = new JsonObject();
                    row.addProperty("slot", slot);
                    row.addProperty("item", tile.key);
                    row.addProperty("meta", tile.meta);
                    row.addProperty("count", stack);
                    issued.add(row);
                }
            }
            check(count == expectedItems && rows.size() == expectedStacks);
            if (expectedItems == 979 && length == 37) replayT01(rows);
            for (int i = 0; i < 4; ++i) {
                check(backpack[i] == book);
                rows.add(new Materials.Source(i, "book", "minecraft:book", 0, true, "example", 1));
            }
            check(SourceSlots.match(page(rows.toArray(new Materials.Source[0])), issued)[35] == rows.get(0));
        }
        System.out.println("Decoded card: " + expectedItems + " items in " + expectedStacks + " stacks");
    }

    public static void main(String[] args) throws Exception {
        check(Materials.MAX_SOURCES == 36);
        check(wool(35, 64).available == 64);
        rejects(() -> wool(36, 1), "背包槽位或数量无效");
        rejects(() -> wool(-1, 1), "背包槽位或数量无效");
        rejects(() -> wool(0, 0), "背包槽位或数量无效");

        // A book in the hotbar and one occupied ordinary slot are not available for a fixture.
        Object book = new Object();
        for (int length : new int[]{9, 36, 37, 40, 54}) {
            Object[] backpack = new Object[length];
            backpack[0] = book;
            backpack[7] = new Object();
            Object[] original = backpack.clone();
            List<Integer> free = SourceSlots.free(backpack);
            int supported = Math.min(36, length);
            check(free.size() == supported - 2 && free.get(0) == supported - 1);
            check(!free.contains(0) && !free.contains(7));
            if (length == 37) {
                for (int i = 0; i < 19; ++i) check(free.get(i) == 35 - i);
            }
            for (int slot : free) check(wool(slot, 64).slot == slot);
            check(SourceSlots.outside(backpack, i -> true) == -1);
            check(Arrays.equals(backpack, original));
            if (length > 36) {
                // Earlier code would have filled the last element, which Qz cannot represent.
                rejects(() -> wool(length - 1, 1), "背包槽位或数量无效");
                backpack[length - 1] = book;
                check(SourceSlots.outside(backpack, i -> false) == -1);
                check(SourceSlots.outside(backpack, i -> true) == length - 1);
                check(backpack[length - 1] == book);
                Arrays.fill(backpack, 0, 36, book);
                check(SourceSlots.free(backpack).isEmpty());
            }
        }

        Materials.Source extra = new Materials.Source(0, "book", "minecraft:book", 0, true, "example", 1);
        Materials.Source stack = wool(35, 5);
        JsonArray expected = issue(35, 5);
        check(SourceSlots.match(page(extra, stack), expected)[35] == stack);
        check(SourceSlots.match(page(stack, extra), expected)[0] == extra);
        rejects(() -> SourceSlots.match(page(extra), expected), "differs");
        rejects(() -> SourceSlots.match(page(wool(35, 4)), expected), "differs");
        rejects(() -> SourceSlots.match(page(wool(34, 5)), expected), "differs");
        rejects(() -> SourceSlots.match(page(stack), issue(36, 5)), "Invalid");
        rejects(() -> SourceSlots.match(page(new Materials.Source(35, "a", "minecraft:wool", 4, false, "a", 5)),
                expected), "differs");
        rejects(() -> SourceSlots.match(page(new Materials.Source(35, "a", "minecraft:stone", 3, false, "a", 5)),
                expected), "differs");
        rejects(() -> SourceSlots.match(page(new Materials.Source(35, "a", "minecraft:wool", 3, true, "a", 5)),
                expected), "differs");
        JsonArray duplicate = issue(35, 5);
        duplicate.add(duplicate.get(0));
        rejects(() -> SourceSlots.match(page(stack), duplicate), "repeated");
        if (args.length > 0) {
            check(args.length == 4);
            card(args[0], args[1], 979, 19);
            card(args[2], args[3], 53, 9);
        }
        System.out.println("Qz Source and Page checks passed: 9, 36, 37, 40 and 54 slots");
    }
}
