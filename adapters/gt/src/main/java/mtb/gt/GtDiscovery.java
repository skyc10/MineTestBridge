package mtb.gt;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.ConcurrentModificationException;
import java.util.Iterator;
import java.util.List;
import java.util.Map;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import gregtech.api.GregTechAPI;
import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import gregtech.api.recipe.RecipeCategory;
import gregtech.api.recipe.RecipeMap;
import gregtech.api.util.GTRecipe;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.item.ItemStack;

import static mtb.core.Json.obj;
import static mtb.core.Json.str;

/**
 * A server-thread cursor for one observation. Never call RecipeMap.getAllRecipes():
 * it allocates a flattened copy of the complete map in this GT5U release.
 */
final class GtDiscovery {
    private final String kind, namespace, prefix, mapName;
    private final int offset, limit;
    private final JsonArray items = new JsonArray();
    private Iterator<String> maps;
    private Iterator<Map.Entry<RecipeCategory, Collection<GTRecipe>>> categories;
    private Iterator<GTRecipe> recipes = Collections.emptyIterator();
    private String category, blockKey;
    private int index, matched;
    private boolean exhausted, more;

    GtDiscovery(JsonObject step) {
        kind = step.get("kind").getAsString();
        namespace = str(step, "namespace", "");
        prefix = str(step, "name", "");
        mapName = str(step, "map", "");
        offset = GtAdapter.number(step, "offset", 0, 0, 1000000);
        limit = GtAdapter.number(step, "limit", 8, 1, 16);
        if (step.has("namespace") && !namespace.matches("[A-Za-z0-9_.-]{1,64}")) {
            throw new Problem("INVALID_ARGUMENT", "Expected an item or mod namespace");
        }
        if (prefix.length() > 128 || mapName.length() > 256 || step.has("map") != "recipes".equals(kind)
                || (step.has("name") && "recipes".equals(kind))) {
            throw new Problem("INVALID_ARGUMENT", "Recipes require map. Only machines and maps allow name prefixes");
        }
        switch (kind) {
            case "machines":
                blockKey = Block.blockRegistry.getNameForObject(GregTechAPI.sBlockMachines);
                if (blockKey == null) throw new Problem("GT_REGISTRY_MISMATCH", "Missing GT machine block");
                if (!namespace.isEmpty() && !blockKey.startsWith(namespace + ":")) exhausted = true;
                break;
            case "maps":
                List<String> sorted = new ArrayList<>(RecipeMap.ALL_RECIPE_MAPS.keySet());
                Collections.sort(sorted);
                maps = sorted.iterator();
                break;
            case "recipes":
                RecipeMap<?> map = RecipeMap.ALL_RECIPE_MAPS.get(mapName);
                if (map == null) throw new Problem("GT_UNKNOWN_MAP", "Unknown GT recipe map");
                List<Map.Entry<RecipeCategory, Collection<GTRecipe>>> entries =
                        new ArrayList<>(map.getBackend().getRecipeCategoryMap().entrySet());
                entries.sort(Comparator.comparing(e -> e.getKey().unlocalizedName));
                categories = entries.iterator();
                break;
            default:
                throw new Problem("INVALID_ARGUMENT", "GT discovery expects machines, maps or recipes");
        }
    }

    JsonObject progress() {
        return obj("kind", kind, "scanned", index, "matched", matched);
    }

    /** At most one extra match is scanned to decide whether another page exists. */
    JsonObject nextPage(long tick) {
        long start = System.nanoTime();
        try {
            for (int n = 0; n < 512 && !more && !exhausted; n++) {
                if (n > 0 && System.nanoTime() - start > 2000000L) break;
                if ("machines".equals(kind)) machine();
                else if ("maps".equals(kind)) map();
                else recipe();
            }
        } catch (ConcurrentModificationException ex) {
            throw new Problem("GT_REGISTRY_CHANGED", "Recipe registry changed while paging");
        }
        if (!more && !exhausted) return null;
        JsonObject page = obj("source", "gregtech.registry", "kind", kind, "tick", tick, "offset", offset,
                "limit", limit, "hasMore", more, "items", items, "scanned", index);
        if ("recipes".equals(kind)) page.addProperty("map", mapName);
        if (more) page.addProperty("nextOffset", offset + items.size());
        return page;
    }

    private boolean selected() {
        if (matched++ < offset) return false;
        more = items.size() == limit;
        return !more;
    }

    private void machine() {
        if (index >= GregTechAPI.METATILEENTITIES.length) {
            exhausted = true;
            return;
        }
        int id = index++;
        IMetaTileEntity mte = GregTechAPI.METATILEENTITIES[id];
        if (mte == null) return;
        String name = mte.getMetaName();
        if (name != null && name.startsWith(prefix) && selected()) {
            items.add(obj("block", blockKey, "name", name, "metaTileId", id, "baseMeta", mte.getTileEntityBaseType()));
        }
    }

    private void map() {
        if (!maps.hasNext()) {
            exhausted = true;
            return;
        }
        index++;
        String name = maps.next();
        if (!name.startsWith(prefix)) return;
        RecipeMap<?> map = RecipeMap.ALL_RECIPE_MAPS.get(name);
        if (map == null) throw new Problem("GT_REGISTRY_CHANGED", "Recipe map no longer available");
        RecipeCategory def = map.getDefaultRecipeCategory();
        String owner = def == null || def.ownerMod == null ? null : def.ownerMod.getModId();
        if ((!namespace.isEmpty() && !namespace.equals(owner)) || !selected()) return;
        int count = 0;
        for (Collection<GTRecipe> group : map.getBackend().getRecipeCategoryMap().values()) count += group.size();
        items.add(obj("name", name, "ownerMod", owner, "amperage", map.getAmperage(), "size", count));
    }

    private void recipe() {
        if (!recipes.hasNext()) {
            if (!categories.hasNext()) {
                exhausted = true;
                return;
            }
            Map.Entry<RecipeCategory, Collection<GTRecipe>> entry = categories.next();
            category = entry.getKey().unlocalizedName;
            recipes = entry.getValue().iterator();
            return;
        }
        GTRecipe recipe = recipes.next();
        index++;
        if (matchesOutput(recipe.mOutputs) && selected()) items.add(GtValues.recipe(recipe, category));
    }

    private boolean matchesOutput(ItemStack[] outputs) {
        if (namespace.isEmpty()) return true;
        if (outputs != null) {
            for (ItemStack stack : outputs) {
                String key = GtValues.itemKey(stack);
                if (key != null && key.startsWith(namespace + ":")) return true;
            }
        }
        return false;
    }
}
