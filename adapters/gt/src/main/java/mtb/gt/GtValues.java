package mtb.gt;

import java.util.Locale;
import java.util.function.Supplier;

import com.google.gson.JsonArray;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;

import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import gregtech.api.util.GTRecipe;
import mtb.core.Problem;
import net.minecraft.inventory.IInventory;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraftforge.common.util.ForgeDirection;
import net.minecraftforge.fluids.IFluidHandler;
import net.minecraftforge.fluids.FluidStack;
import net.minecraftforge.fluids.FluidTankInfo;

import static mtb.core.Json.obj;

/** Snapshot only public field values. No NBT, owner data or mutable stacks escape to the report. */
final class GtValues {
    private static final int MAX_STACKS = 16;

    private GtValues() {}

    static void inspect(IGregTechTileEntity tile, JsonObject step, JsonObject out) {
        int offset = GtAdapter.number(step, "offset", 0, 0, 1000000);
        int limit = GtAdapter.number(step, "limit", 16, 1, 64);
        ForgeDirection side;
        try {
            side = step.has("side") ? ForgeDirection.valueOf(step.get("side").getAsString().toUpperCase(Locale.ROOT))
                    : ForgeDirection.UNKNOWN;
        } catch (IllegalArgumentException ex) {
            throw new Problem("INVALID_ARGUMENT", "Expected a Forge direction or UNKNOWN");
        }
        runningState(tile, out);
        JsonObject unavailable = out.getAsJsonObject("unavailable");
        observe(out, unavailable, "inventory", () -> inventory(tile, offset, limit));
        observe(out, unavailable, "fluids", () -> tanks(tile, side));
    }

    static void runningState(IGregTechTileEntity tile, JsonObject out) {
        JsonObject unavailable = new JsonObject();
        observe(out, unavailable, "energy", () -> obj(
                "unit", "EU", "stored", tile.getStoredEU(), "capacity", tile.getEUCapacity(),
                "inputVoltage", tile.getInputVoltage(), "outputVoltage", tile.getOutputVoltage(),
                "avgInputEUt", tile.getAverageElectricInput(), "avgOutputEUt", tile.getAverageElectricOutput()));
        observe(out, unavailable, "progress", () -> obj(
                "unit", "ticks", "current", tile.getProgress(), "max", tile.getMaxProgress(),
                "allowed", tile.isAllowedToWork(), "active", tile.isActive(),
                "shutdown", tile.wasShutdown(), "tickDisabled", tile.isTickDisabled()));
        out.add("unavailable", unavailable);
    }

    private static void observe(JsonObject out, JsonObject unavailable, String name, Supplier<JsonObject> read) {
        try {
            JsonObject data = read.get();
            if (data == null) unavailable.addProperty(name, "No data returned");
            else out.add(name, data);
        } catch (RuntimeException | LinkageError ex) {
            // Some add-on machines implement only a subset of the GT interface.
            unavailable.addProperty(name, ex.getClass().getSimpleName());
        }
    }

    private static JsonObject inventory(IGregTechTileEntity tile, int offset, int limit) {
        // Use the vanilla interface owner for the inherited SRG methods.
        IInventory inventory = tile;
        int size = inventory.getSizeInventory();
        if (size < 0) return null;
        JsonArray slots = new JsonArray();
        int end = Math.min(size, offset + limit);
        for (int index = offset; index < end; index++) {
            ItemStack stack = inventory.getStackInSlot(index);
            JsonObject record = obj("slot", index, "valid", tile.isValidSlot(index), "empty", stack == null);
            if (stack != null) record.add("stack", item(stack));
            slots.add(record);
        }
        return obj("size", size, "offset", offset, "hasMore", end < size, "slots", slots);
    }

    static JsonObject tanks(IFluidHandler tile, ForgeDirection side) {
        FluidTankInfo[] tanks = tile.getTankInfo(side);
        if (tanks == null) return null;
        JsonArray values = new JsonArray();
        for (int i = 0; i < Math.min(tanks.length, MAX_STACKS); i++) {
            FluidTankInfo tank = tanks[i];
            if (tank == null) {
                values.add(obj("index", i, "unavailable", true));
                continue;
            }
            JsonObject t = obj("index", i, "capacity", tank.capacity, "empty", tank.fluid == null);
            if (tank.fluid != null) t.add("fluid", fluid(tank.fluid));
            values.add(t);
        }
        return obj("unit", "mB", "side", side.name(), "size", tanks.length,
                "truncated", values.size() < tanks.length, "tanks", values);
    }

    static String itemKey(ItemStack stack) {
        return stack == null || stack.getItem() == null ? null : Item.itemRegistry.getNameForObject(stack.getItem());
    }

    private static JsonObject item(ItemStack stack) {
        String key = itemKey(stack);
        JsonObject out = obj("count", stack.stackSize, "hasNbt", stack.hasTagCompound());
        if (key == null) out.addProperty("unavailable", "Unregistered item");
        else {
            out.addProperty("item", key);
            out.addProperty("meta", stack.getItemDamage());
        }
        return out;
    }

    private static JsonObject fluid(FluidStack stack) {
        JsonObject out = obj("amount", stack.amount, "unit", "mB", "hasNbt", stack.tag != null);
        if (stack.getFluid() == null) out.addProperty("unavailable", "Unregistered fluid");
        else out.addProperty("fluid", stack.getFluid().getName());
        return out;
    }

    static JsonObject recipe(GTRecipe recipe, String category) {
        return obj("category", category, "durationTicks", recipe.mDuration, "euPerTick", recipe.mEUt,
                "specialValue", recipe.mSpecialValue, "enabled", recipe.mEnabled, "hidden", recipe.mHidden,
                "fake", recipe.mFakeRecipe, "nbtSensitive", recipe.isNBTSensitive,
                "specialItemsPresent", recipe.mSpecialItems != null, "chanceScale", 10000,
                "inputs", stacks(recipe, recipe.mInputs, true), "outputs", stacks(recipe, recipe.mOutputs, false),
                "fluidInputs", stacks(recipe, recipe.mFluidInputs, true),
                "fluidOutputs", stacks(recipe, recipe.mFluidOutputs, false));
    }

    private static JsonObject stacks(GTRecipe recipe, Object[] stacks, boolean input) {
        if (stacks == null) return obj("available", false);
        JsonArray items = new JsonArray();
        for (int i = 0; i < Math.min(stacks.length, MAX_STACKS); i++) {
            if (stacks[i] == null) {
                items.add(JsonNull.INSTANCE);
                continue;
            }
            JsonObject value;
            int chance;
            if (stacks instanceof ItemStack[]) {
                value = item((ItemStack) stacks[i]);
                chance = input ? recipe.getInputChance(i) : recipe.getOutputChance(i);
            } else {
                value = fluid((FluidStack) stacks[i]);
                chance = input ? recipe.getFluidInputChance(i) : recipe.getFluidOutputChance(i);
            }
            value.addProperty("chance", chance);
            items.add(value);
        }
        return obj("available", true, "size", stacks.length, "truncated", items.size() < stacks.length, "stacks", items);
    }
}
