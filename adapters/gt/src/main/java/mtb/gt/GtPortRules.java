package mtb.gt;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import gregtech.api.enums.GTValues;
import gregtech.api.interfaces.IConfigurationCircuitSupport;
import gregtech.api.interfaces.metatileentity.IItemLockable;
import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import gregtech.api.metatileentity.implementations.MTEBasicMachine;
import gregtech.api.metatileentity.implementations.MTEBasicMachineWithRecipe;
import gregtech.api.metatileentity.implementations.MTEHatchEnergy;
import gregtech.api.metatileentity.implementations.MTEHatchInput;
import gregtech.api.metatileentity.implementations.MTEHatchInputBus;
import gregtech.api.metatileentity.implementations.MTEHatchOutputBus;
import gregtech.api.metatileentity.implementations.MTETieredMachineBlock;
import mtb.core.Json;
import net.minecraftforge.common.util.ForgeDirection;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;

/** Public GT5U configuration. Apply version-specific direction rules only to the exact audited classes. */
final class GtPortRules {
    private GtPortRules() {}

    static JsonObject tier(IMetaTileEntity machine) {
        if (!(machine instanceof MTETieredMachineBlock)) return null;
        return tier(((MTETieredMachineBlock) machine).mTier, GTValues.VN, GTValues.V);
    }

    static JsonObject tier(int tier, String[] names, long[] voltages) {
        if (tier < 0 || tier >= names.length || tier >= voltages.length || names[tier] == null) return null;
        return obj("source", "MTETieredMachineBlock.mTier", "index", tier, "name", names[tier],
                "nominalVoltage", voltages[tier]);
    }

    static String mainFacing(IMetaTileEntity machine) {
        if (!(machine instanceof MTEBasicMachine)) return null;
        ForgeDirection main = ((MTEBasicMachine) machine).mMainFacing;
        return main == null || main == ForgeDirection.UNKNOWN ? null : main.name();
    }

    static JsonObject itemRules(IMetaTileEntity machine, ForgeDirection facing) {
        if (facing == null || facing == ForgeDirection.UNKNOWN) return null;
        // Never call canInsertItem, canExtractItem, allowPutStack or allowPullStack with a synthetic stack.
        Class<?> type = machine.getClass();
        if (type == MTEHatchInputBus.class) {
            MTEHatchInputBus bus = (MTEHatchInputBus) machine;
            return obj("source", "MTEHatchInputBus", "insertFaces", arr(facing.name()), "extractFaces", arr(facing.name()),
                    "circuitSlot", ((IConfigurationCircuitSupport) machine).getCircuitSlot(),
                    "recipeMapPresent", bus.mRecipeMap != null, "filterDisabled", bus.disableFilter,
                    "oneStackLimitDisabled", bus.disableLimited, "sortDisabled", bus.disableSort);
        }
        if (type == MTEHatchOutputBus.class) {
            return obj("source", "MTEHatchOutputBus", "insertFaces", arr(), "extractFaces", arr(facing.name()),
                    "itemLocked", ((IItemLockable) machine).isLocked());
        }
        if (type == MTEHatchInput.class) {
            MTEHatchInput hatch = (MTEHatchInput) machine;
            return obj("source", "MTEHatchInput", "insertFaces", arr(facing.name()), "extractFaces", arr(facing.name()),
                    "insertSlot", 0, "extractSlot", 1, "recipeMapPresent", hatch.mRecipeMap != null,
                    "filterDisabled", hatch.disableFilter);
        }
        if (type == MTEHatchEnergy.class) {
            return obj("source", "MTEHatchEnergy", "insertFaces", arr(), "extractFaces", arr());
        }
        if (type == MTEBasicMachineWithRecipe.class) {
            MTEBasicMachine basic = (MTEBasicMachine) machine;
            JsonObject rules = basicFaces(facing, basic.mMainFacing, basic.mAllowInputFromOutputSide);
            if (rules != null) {
                rules.addProperty("filterDisabled", basic.mDisableFilter);
                rules.addProperty("multiStackDisabled", basic.mDisableMultiStack);
                rules.addProperty("autoItemOutput", basic.mItemTransfer);
            }
            return rules;
        }
        return null;
    }

    static JsonObject basicFaces(ForgeDirection base, ForgeDirection main, boolean allowInputFromOutput) {
        if (main == null || main == ForgeDirection.UNKNOWN || base == null || base == ForgeDirection.UNKNOWN) return null;
        JsonArray insert = new JsonArray(), extract = new JsonArray();
        for (ForgeDirection side : ForgeDirection.VALID_DIRECTIONS) {
            if (side == main) continue;
            extract.add(Json.value(side.name()));
            if (side != base || allowInputFromOutput) insert.add(Json.value(side.name()));
        }
        return obj("source", "MTEBasicMachineWithRecipe", "insertFaces", insert, "extractFaces", extract,
                "allowInputFromOutputSide", allowInputFromOutput);
    }
}
