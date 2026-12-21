package mtb.gt;

import java.util.function.Supplier;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import gregtech.api.interfaces.tileentity.IEnergyConnected;
import gregtech.api.interfaces.tileentity.IGTEnet;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import mtb.core.Json;
import net.minecraft.inventory.ISidedInventory;
import net.minecraftforge.common.util.ForgeDirection;

import static mtb.core.Json.obj;

/** Observe one loaded tile on the server thread. Never inspect neighbours or try a transfer. */
final class GtPorts {
    private static final int MAX_INVENTORY = 1024;
    private static final int MAX_SLOTS = 64;

    private GtPorts() {}

    static void inspect(IGregTechTileEntity tile, JsonObject out) {
        IMetaTileEntity machine = tile.getMetaTileEntity();
        out.addProperty("transfer", "NOT_TESTED");
        read(out, "backFacing", () -> tile.getBackFacing().name());
        read(out, "tier", () -> GtPortRules.tier(machine));
        read(out, "mainFacing", () -> GtPortRules.mainFacing(machine));
        read(out, "itemRules", () -> GtPortRules.itemRules(machine, tile.getFrontFacing()));

        JsonObject energy = obj("unit", "EU");
        if (tile instanceof IGTEnet) {
            IGTEnet grid = (IGTEnet) tile;
            read(energy, "inputDeclared", grid::isEnetInput);
            read(energy, "outputDeclared", grid::isEnetOutput);
        } else {
            missing(energy, "inputDeclared", "NO_ENET_API");
            missing(energy, "outputDeclared", "NO_ENET_API");
        }
        read(energy, "inputVoltage", tile::getInputVoltage);
        read(energy, "outputVoltage", tile::getOutputVoltage);
        read(energy, "inputAmperage", tile::getInputAmperage);
        read(energy, "outputAmperage", tile::getOutputAmperage);
        read(energy, "stored", tile::getStoredEU);
        read(energy, "capacity", tile::getEUCapacity);
        out.add("energy", energy);

        JsonObject sides = new JsonObject();
        for (ForgeDirection side : ForgeDirection.VALID_DIRECTIONS) {
            JsonObject face = obj("offset", new int[]{side.offsetX, side.offsetY, side.offsetZ},
                    "opposite", side.getOpposite().name());
            read(face, "covered", () -> tile.hasCoverAtSide(side));
            face.add("energy", energy(tile, side));
            read(face, "items", () -> slots(tile, side));
            JsonObject fluids = new JsonObject();
            read(fluids, "inputDeclared", () -> machine.isLiquidInput(side));
            read(fluids, "outputDeclared", () -> machine.isLiquidOutput(side));
            // canFill/canDrain delegate to fill/drain on GT5U. Even simulation is outside this API.
            read(fluids, "visible", () -> GtValues.tanks(tile, side));
            face.add("fluids", fluids);
            sides.add(side.name(), face);
        }
        out.add("sides", sides);
    }

    static JsonObject energy(IEnergyConnected tile, ForgeDirection side) {
        JsonObject value = new JsonObject();
        // BaseMetaTileEntity: false evaluates the side and cover, true reads the GT tick cache.
        // Keep both. A just-loaded or reconfigured machine can legitimately disagree.
        read(value, "input", () -> tile.inputEnergyFrom(side, false));
        read(value, "output", () -> tile.outputsEnergyTo(side, false));
        read(value, "cachedInput", () -> tile.inputEnergyFrom(side, true));
        read(value, "cachedOutput", () -> tile.outputsEnergyTo(side, true));
        return value;
    }

    static JsonObject slots(ISidedInventory inventory, ForgeDirection side) {
        int size = inventory.getSizeInventory();
        JsonObject result = obj("inventorySize", size);
        // GT's default slot enumeration scans the entire inventory and allocates an array of that size.
        if (size < 0 || size > MAX_INVENTORY) {
            missing(result, "slots", size < 0 ? "INVALID_SIZE" : "INVENTORY_LIMIT");
            return result;
        }
        int[] visible = inventory.getAccessibleSlotsFromSide(side.ordinal());
        if (visible == null) {
            missing(result, "slots", "NO_DATA");
            return result;
        }
        result.addProperty("count", visible.length);
        JsonArray slots = new JsonArray();
        for (int i = 0; i < Math.min(visible.length, MAX_SLOTS); i++) {
            int index = visible[i];
            if (index < 0 || index >= size) {
                missing(result, "slots", "INVALID_SLOT");
                result.addProperty("invalidIndex", index);
                return result;
            }
            slots.add(Json.value(index));
        }
        result.add("slots", slots);
        result.addProperty("truncated", slots.size() < visible.length);
        return result;
    }

    /** Keep independent observations when one optional capability is absent or throws. */
    static void read(JsonObject out, String key, Supplier<?> getter) {
        try {
            Object value = getter.get();
            if (value == null) missing(out, key, "NO_DATA");
            else out.add(key, Json.value(value));
        } catch (RuntimeException | LinkageError error) {
            missing(out, key, error.getClass().getSimpleName());
        }
    }

    private static void missing(JsonObject out, String key, String reason) {
        if (!out.has("unavailable")) out.add("unavailable", new JsonObject());
        out.getAsJsonObject("unavailable").addProperty(key, reason);
    }
}
