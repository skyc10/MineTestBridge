package mtb.gt;

import com.google.gson.JsonObject;
import gregtech.api.GregTechAPI;
import gregtech.api.enums.MetaTileEntityIDs;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import gregtech.api.metatileentity.implementations.MTEBasicBatteryBuffer;
import gregtech.api.metatileentity.implementations.MTEBasicMachine;
import mtb.forge.ForgeContext;
import net.minecraft.inventory.IInventory;
import net.minecraft.item.ItemStack;
import net.minecraft.tileentity.TileEntity;
import net.minecraftforge.common.util.ForgeDirection;

import static mtb.core.Json.obj;
import static mtb.gt.GtAdapter.failure;
import static net.minecraftforge.common.util.ForgeDirection.*;

/** Snapshot both ends on one server tick. Never create an actor or a chunk lease here. */
final class GtPower {
    private GtPower() {}

    static int[] source(int[] p) {
        return new int[]{p[0] + 1, p[1], p[2]};
    }

    static IGregTechTileEntity device(ForgeContext ctx, int[] p, boolean source) {
        IGregTechTileEntity tile = GtAdapter.tile(ctx, p);
        TileEntity te = (TileEntity) tile;
        int id = source ? MetaTileEntityIDs.BATTERY_BUFFER_2_BY_2_LV.ID : MetaTileEntityIDs.ELECTRIC_FURNACE_LV.ID;
        if (ctx.world.getBlock(p[0], p[1], p[2]) != GregTechAPI.sBlockMachines
                || te.getWorldObj() != ctx.world || te.xCoord != p[0] || te.yCoord != p[1] || te.zCoord != p[2]
                || tile.getMetaTileID() != id || (source
                ? !(tile.getMetaTileEntity() instanceof MTEBasicBatteryBuffer)
                : !(tile.getMetaTileEntity() instanceof MTEBasicMachine))) {
            throw failure("GT_LINE_MISMATCH", "Expected an LV furnace with an adjacent 2x2 LV buffer", p);
        }
        for (ForgeDirection side : VALID_DIRECTIONS) {
            if (tile.hasCoverAtSide(side)) throw failure("GT_COVERED", "Expected an uncovered device", p);
        }
        return tile;
    }

    private static JsonObject slot(IInventory inv, int slot) {
        ItemStack stack = inv.getStackInSlot(slot);
        if (stack == null) return obj("slot", slot, "count", 0);
        return obj("slot", slot, "count", stack.stackSize, "item", GtValues.itemKey(stack),
                "meta", stack.getItemDamage(), "tagged", stack.hasTagCompound());
    }

    static JsonObject read(ForgeContext ctx, int[] p) {
        ctx.check(p[0], p[1], p[2]);
        int[] q = source(p);
        ctx.check(q[0], q[1], q[2]);
        ctx.charge(2);
        ctx.requireLoaded(p[0], p[1], p[2]);
        ctx.requireLoaded(q[0], q[1], q[2]);
        return snapshot(ctx, p);
    }

    static JsonObject snapshot(ForgeContext ctx, int[] p) {
        int[] q = source(p);
        IGregTechTileEntity machine = device(ctx, p, false), supply = device(ctx, q, true);
        MTEBasicMachine processor = (MTEBasicMachine) machine.getMetaTileEntity();
        IInventory batteries = supply;
        if (batteries.getSizeInventory() != 4 || processor.mInputSlotCount != 1
                || processor.mOutputItems.length != 1) {
            throw failure("GT_LINE_MISMATCH", "Unexpected LV inventory layout", p);
        }
        int cells = 0;
        MTEBasicBatteryBuffer buffer = (MTEBasicBatteryBuffer) supply.getMetaTileEntity();
        for (int i = 0; i < 4; i++) if (batteries.getStackInSlot(i) != null) cells++;
        long stored = buffer.getStoredEnergy()[0], raw = processor.getEUVar();
        JsonObject source = GtAdapter.identity(ctx, supply, q);
        source.addProperty("occupiedSlots", cells);
        source.addProperty("totalEU", stored);
        source.addProperty("internalEU", supply.getStoredEU());
        source.addProperty("outputVoltage", supply.getOutputVoltage());
        source.addProperty("emitsWest", supply.outputsEnergyTo(WEST, false));
        JsonObject target = GtAdapter.identity(ctx, machine, p);
        target.addProperty("rawEU", raw);
        target.addProperty("capacityEU", machine.getEUCapacity());
        target.addProperty("inputVoltage", machine.getInputVoltage());
        target.addProperty("acceptsEast", machine.inputEnergyFrom(EAST, false));
        target.addProperty("active", machine.isActive());
        target.addProperty("stuttering", processor.mStuttering);
        target.addProperty("progress", processor.mProgresstime);
        target.addProperty("duration", processor.mMaxProgresstime);
        target.addProperty("euPerTick", processor.mEUt);
        target.add("input", slot(machine, processor.getInputSlot()));
        target.add("output", slot(machine, processor.getOutputSlot()));
        return obj("xyz", p, "tick", ctx.tick, "source", source, "machine", target, "totalEU", stored + raw);
    }
}
