package mtb.qz;

import club.heiqi.qz_architect.core.instance.Materials;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;
import java.util.function.IntPredicate;

/** The Forge backpack array can be longer than the Qz source protocol. Never use its tail for fixtures. */
public final class SourceSlots {
    private SourceSlots() {}

    static List<Integer> free(Object[] inventory) {
        List<Integer> result = new ArrayList<>();
        for (int i = Math.min(inventory.length, Materials.MAX_SOURCES) - 1; i >= 0; --i) {
            if (inventory[i] == null) result.add(i);
        }
        return result;
    }

    /** The host visits every slot, skips unrecognized sources, then constructs Materials.Source. */
    static int outside(Object[] inventory, IntPredicate recognized) {
        for (int i = Materials.MAX_SOURCES; i < inventory.length; ++i) {
            if (inventory[i] != null && recognized.test(i)) return i;
        }
        return -1;
    }

    /** Check every issued stack against the real read-only page before either deposit method. */
    public static Materials.Source[] match(Materials.Page page, JsonArray issued) {
        Materials.Source[] sources = new Materials.Source[Materials.MAX_SOURCES];
        for (Materials.Source source : page.sources) sources[source.slot] = source;
        boolean[] seen = new boolean[Materials.MAX_SOURCES];
        for (JsonElement element : issued) {
            JsonObject row = element.getAsJsonObject();
            int slot = row.get("slot").getAsInt();
            if (slot < 0 || slot >= seen.length || seen[slot])
                throw new IllegalArgumentException("Invalid or repeated fixture slot");
            seen[slot] = true;
            Materials.Source source = sources[slot];
            if (source == null || source.hasTag || !source.identity.equals(row.get("item").getAsString())
                    || source.damage != row.get("meta").getAsInt()
                    || source.available != row.get("count").getAsInt())
                throw new IllegalArgumentException("Qz source differs from fixture at slot " + slot);
        }
        return sources;
    }
}
