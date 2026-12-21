package mtb.forge;

import com.google.gson.*;
import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.ModContainer;
import java.util.*;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.item.*;
import net.minecraft.item.crafting.*;
import net.minecraftforge.oredict.*;

import static mtb.core.Json.*;

/** Bounded, namespaced discovery. Does not construct a machine or run a recipe. */
final class RegistryOps {
    private Iterator<?> iterator;
    private int matched, unavailable, inspected;
    private JsonArray items;

    static Map<String,String> mods() {
        Map<String,String> names = new TreeMap<>();
        for (ModContainer mod : Loader.instance().getActiveModList()) names.put(mod.getModId(),mod.getVersion());
        return names;
    }

    private static JsonElement ingredient(Object value) {
        if (value == null) return JsonNull.INSTANCE;
        if (value instanceof ItemStack) return ActorInventory.stack((ItemStack)value);
        if (value instanceof List) {
            JsonArray choices = new JsonArray();
            List<?> list = (List<?>)value;
            for (Object choice : list) {
                if (choices.size() >= 8) break;
                if (choice instanceof ItemStack) choices.add(ActorInventory.stack((ItemStack)choice));
            }
            return obj("alternatives",choices,"total",list.size());
        }
        return obj("unavailable","custom ingredient type");
    }

    private static JsonObject recipe(IRecipe r, ItemStack output) {
        Object[] inputs = null;
        if (r instanceof ShapedRecipes) inputs = ((ShapedRecipes)r).recipeItems;
        else if (r instanceof ShapelessRecipes) inputs = ((ShapelessRecipes)r).recipeItems.toArray();
        else if (r instanceof ShapedOreRecipe) inputs = ((ShapedOreRecipe)r).getInput();
        else if (r instanceof ShapelessOreRecipe) inputs = ((ShapelessOreRecipe)r).getInput().toArray();
        JsonObject entry = obj("output",ActorInventory.stack(output),"type",r.getClass().getName());
        if (inputs != null && inputs.length <= 64) {
            JsonArray slots = new JsonArray();
            for (Object in : inputs) slots.add(ingredient(in));
            entry.add("ingredients",slots);
        } else entry.addProperty("ingredientsUnavailable",true);
        return entry;
    }

    JsonObject execute(ForgeContext ctx, JsonObject step) {
        String kind = str(step,"kind",""), ns = str(step,"namespace","");
        int offset = num(step,"offset",0), limit = num(step,"limit",20);
        if (limit > 100 || !ns.matches("[A-Za-z0-9_.-]{0,128}"))
            throw new Problem("INVALID_ARGUMENT","Expected a namespace and a page of at most 100 records");
        if (iterator == null) {
            matched = unavailable = inspected = 0;
            items = new JsonArray();
            switch (kind) {
                case "blocks": iterator = Block.blockRegistry.getKeys().iterator(); break;
                case "items": iterator = Item.itemRegistry.getKeys().iterator(); break;
                case "recipes": iterator = CraftingManager.getInstance().getRecipeList().iterator(); break;
                case "mods": iterator = mods().entrySet().iterator(); break;
                case "fields":
                    List<String> fields = new ArrayList<>(Arrays.asList("world.get","world.scan","world.chunk",
                            "observe.tile","observe.machine","observe.series","observe.performance","observe.clock","observe.timeline","inventory.read",
                            "inventory.inspect","player.state","world.reachable","world.clearance"));
                    fields.addAll(MachineFields.describe().keySet());
                    iterator = fields.iterator();
                    break;
                default: throw new Problem("UNSUPPORTED","Unknown registry kind");
            }
        }
        long until = System.nanoTime()+2500000;
        while (iterator.hasNext()) {
            if (System.nanoTime() >= until) return null;
            Object value = iterator.next();
            inspected++;
            try {
                String key;
                ItemStack output = null;
                if (value instanceof IRecipe) {
                    output = ((IRecipe)value).getRecipeOutput();
                    if (output == null || output.getItem() == null) { unavailable++; continue; }
                    key = ActorInventory.key(output);
                } else if (value instanceof Map.Entry) key = ((Map.Entry<?,?>)value).getKey().toString();
                else key = String.valueOf(value);
                if (key == null || (!ns.isEmpty() && !key.startsWith(ns + ":") && !key.equals(ns)
                        && !("fields".equals(kind) && key.startsWith(ns+".")))) continue;
                if (matched++ < offset || items.size() >= limit) continue;
                JsonObject row = obj("key",key);
                if ("fields".equals(kind) && MachineFields.describe().containsKey(key))
                    row.add("schema",MachineFields.describe().get(key));
                if (output != null) row.add("recipe",recipe((IRecipe)value,output));
                if (value instanceof Map.Entry) row.addProperty("version",String.valueOf(((Map.Entry<?,?>)value).getValue()));
                items.add(row);
            } catch (RuntimeException | LinkageError e) { unavailable++; }
        }
        iterator = null;
        return obj("source","server_registry","kind",kind,"namespace",ns,"items",items,"tick",ctx.tick,
                "offset",offset,"limit",limit,"total",matched,"inspected",inspected,"unavailable",unavailable,
                "nextOffset",offset + items.size() < matched ? offset + items.size() : null);
    }
}
