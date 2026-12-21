package mtb.gt;

import com.google.gson.JsonObject;
import gregtech.api.GregTechAPI;
import gregtech.api.enums.ItemList;
import gregtech.api.enums.MetaTileEntityIDs;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import gregtech.api.metatileentity.implementations.MTEBasicMachine;
import gregtech.api.util.GTModHandler;
import mtb.forge.ForgeContext;
import net.minecraft.block.Block;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.init.Blocks;
import net.minecraft.inventory.IInventory;
import net.minecraft.inventory.ISidedInventory;
import net.minecraft.item.Item;
import net.minecraft.item.ItemBlock;
import net.minecraft.item.ItemStack;
import net.minecraft.util.AxisAlignedBB;
import net.minecraftforge.common.util.ForgeDirection;

import static mtb.core.Json.obj;
import static mtb.gt.GtAdapter.failure;
import static net.minecraftforge.common.util.ForgeDirection.*;

/** One fixed initial supply, no machine EU setters, tick calls or output writes. */
final class GtPowerSetup {
    private static final int CHARGE = 100000;
    private IGregTechTileEntity installedMachine, installedSource;
    private boolean connected, fed;
    private int[] anchor;
    private boolean cut, restored;
    private long waitFrom = -1;

    private static void permit(ForgeContext ctx, int[] p) {
        if (!Boolean.getBoolean("mtb.gt.fixture") || !"server_actor".equals(ctx.actorKind)
                || !ctx.allowed(ctx.actorId)) {
            throw failure("PERMISSION_DENIED", "Power setup requires an authorized server actor and opt-in", p);
        }
    }

    JsonObject install(ForgeContext ctx, int[] p, JsonObject step) {
        permit(ctx,p);
        boolean empty = mtb.core.Json.flag(step,"emptyBuffer");
        if (cut) throw failure("GT_LINE_STATE","Finish recovery before setting up another line",p);
        boolean full = mtb.core.Json.flag(step,"fullStack");
        boolean batch = mtb.core.Json.flag(step,"shortBatch");
        if (full && batch) throw failure("INVALID_ARGUMENT","Choose one input size",p);
        int count = full ? 64 : batch ? 8 : 1;
        int x = p[0], y = p[1], z = p[2];
        ctx.check(x, y, z);
        if ((x & 15) < 1 || (x & 15) > 13 || (z & 15) < 1 || (z & 15) > 14) {
            throw failure("GT_CHUNK_EDGE", "4x3x3 clearance must fit in one chunk", p);
        }
        ctx.check(x - 1, y - 1, z - 1);
        ctx.check(x + 2, y + 1, z + 1);
        ctx.charge(40); // 36 clearance, two installations, both final reads.
        ctx.load(x, y, z);
        for (int dx = x - 1; dx <= x + 2; dx++) for (int dz = z - 1; dz <= z + 1; dz++) {
            for (int dy = y - 1; dy <= y + 1; dy++) {
                if (ctx.world.getBlock(dx, dy, dz) != Blocks.air || GtAdapter.peek(ctx, dx, dy, dz) != null) {
                    throw failure("GT_OCCUPIED", "Power setup requires an empty site", new int[]{dx, dy, dz});
                }
            }
        }
        AxisAlignedBB box = AxisAlignedBB.getBoundingBox(x - 1, y - 1, z - 1, x + 3, y + 2, z + 2);
        if (!ctx.world.getEntitiesWithinAABBExcludingEntity(null, box).isEmpty()) {
            throw failure("GT_OCCUPIED", "Entity in fixture clearance", p);
        }
        if (!ctx.writable("minecraft:cobblestone")) throw failure("PERMISSION_DENIED", "Feed not allowed", p);
        ItemStack feed = new ItemStack(Blocks.cobblestone, 1, 0);
        ItemStack recipe = GTModHandler.getSmeltingOutput(feed.copy(), false, null);
        if (recipe == null || !ItemStack.areItemStacksEqual(recipe, new ItemStack(Blocks.stone, 1, 0))) {
            throw failure("GT_RECIPE_MISMATCH", "Expected one stone from cobblestone", p);
        }
        int[] q = GtPower.source(p);
        EntityPlayerMP owner = ctx.actors.player(ctx, ctx.actorId);
        ItemStack unit = ItemList.Machine_LV_E_Furnace.get(1), supply = ItemList.Battery_Buffer_2by2_LV.get(1);
        check(ctx, owner, unit, MetaTileEntityIDs.ELECTRIC_FURNACE_LV.ID, p);
        check(ctx, owner, supply, MetaTileEntityIDs.BATTERY_BUFFER_2_BY_2_LV.ID, q);
        IGregTechTileEntity machine = place(ctx, owner, unit, p, false);
        IGregTechTileEntity source = place(ctx, owner, supply, q, true);
        MTEBasicMachine furnace = (MTEBasicMachine) machine.getMetaTileEntity();
        if (source.getFrontFacing() != WEST || !source.outputsEnergyTo(WEST, false)
                || !machine.inputEnergyFrom(EAST, false) || machine.getInputVoltage() != 32
                || source.getOutputVoltage() != 32 || machine.getEUCapacity() != 2048
                || furnace.getEUVar() != 0 || source.getStoredEU() != 0
                || furnace.mInputSlotCount != 1 || furnace.mOutputItems.length != 1
                || ((IInventory) source).getSizeInventory() != 4) {
            throw failure("GT_LINE_MISMATCH", "Unexpected initial LV connection", p);
        }
        if (!empty) cells(source, q);
        feed.stackSize = count;
        insert(machine, furnace.getInputSlot(), feed, UP, p);
        JsonObject out = GtPower.snapshot(ctx, p);
        if (out.getAsJsonObject("source").get("totalEU").getAsLong() != (empty ? 0 : 4L * CHARGE)) {
            throw failure("GT_BATTERY_MISMATCH", "Unexpected initial supply", q);
        }
        out.add("fixture", obj("path", "ItemBlock.placeBlockAt", "actor", ctx.actorId,
                "cells", empty ? 0 : 4, "cell", "Battery_RE_LV_Lithium", "eachEU", CHARGE,
                "feed", "minecraft:cobblestone", "count", count, "inputFace", "UP"));
        installedMachine=machine;
        installedSource=source;
        anchor=p.clone();
        connected=!empty;
        fed=false;
        restored=false;
        waitFrom=-1;
        return out;
    }

    /** Inject a supply fault via GT's own wrench callback, never by changing a machine field.
     * The short first-cycle window catches an active order before its cache could pay for it. */
    JsonObject switchOutput(ForgeContext ctx, int[] p, boolean disconnect) {
        permit(ctx,p);
        if (!java.util.Arrays.equals(anchor,p) || !connected || restored || cut == disconnect)
            throw failure("GT_LINE_STATE","Expected this task's connected, unused line or its pending cut",p);
        int[] q=GtPower.source(p);
        JsonObject before=GtPower.read(ctx,p);
        ctx.charge(2);
        if (GtPower.device(ctx,p,false)!=installedMachine || GtPower.device(ctx,q,true)!=installedSource)
            throw failure("GT_TILE_CHANGED","Power line was replaced",p);
        ForgeDirection from=disconnect ? WEST : EAST, to=from.getOpposite();
        if (installedSource.getFrontFacing()!=from || !installedSource.outputsEnergyTo(from,false)
                || before.getAsJsonObject("source").get("occupiedSlots").getAsInt()!=4)
            throw failure("GT_LINE_STATE","Battery direction or supply changed",q);
        JsonObject m=before.getAsJsonObject("machine");
        if (disconnect) {
            if (waitFrom < 0) waitFrom=ctx.tick;
            int progress=m.get("progress").getAsInt();
            if (m.getAsJsonObject("output").get("count").getAsInt()!=0 || progress>5)
                throw failure("GT_LINE_STATE","Missed first processing window",p);
            if (!m.get("active").getAsBoolean() || progress<1) {
                if (ctx.tick-waitFrom>=100)
                    throw failure("GT_WAIT_LIMIT","No active first order within 100 ticks",p);
                if ((ctx.tick-waitFrom)%10==0) ctx.progress(obj("elapsed",ctx.tick-waitFrom,"limit",100));
                return null;
            }
            if (m.get("duration").getAsInt()!=128 || m.get("euPerTick").getAsInt()!=4
                    || m.get("rawEU").getAsLong() >= (128-progress)*4L)
                throw failure("GT_LINE_STATE","Expected an LV cycle with insufficient cached energy",p);
        }
        // The native callback scans the six neighbours. Only the original furnace may touch the buffer.
        ctx.charge(14); // Five clearances, six callback neighbours, one turn and two final reads.
        for (ForgeDirection side : VALID_DIRECTIONS) {
            if (side==WEST) continue;
            int x=q[0]+side.offsetX, y=q[1]+side.offsetY, z=q[2]+side.offsetZ;
            ctx.requireLoaded(x,y,z);
            if (ctx.world.getBlock(x,y,z)!=Blocks.air || GtAdapter.peek(ctx,x,y,z)!=null)
                throw failure("GT_OCCUPIED","Unexpected neighbour at the supply",new int[]{x,y,z});
        }
        EntityPlayerMP owner=ctx.actors.player(ctx,ctx.actorId);
        if (!owner.getUniqueID().equals(installedSource.getOwnerUuid())
                || !owner.getUniqueID().equals(installedMachine.getOwnerUuid())
                || !ctx.world.canMineBlock(owner,q[0],q[1],q[2])
                || !owner.canPlayerEdit(q[0],q[1],q[2],to.ordinal(),owner.getHeldItem()))
            throw failure("PERMISSION_DENIED","Cannot turn this supply",q);
        if (!installedSource.getMetaTileEntity().onWrenchRightClick(UP,to,owner,.5F,1F,.5F,null)
                || installedSource.getFrontFacing()!=to || !installedSource.outputsEnergyTo(to,false)
                || installedSource.outputsEnergyTo(from,false))
            throw failure("GT_SWITCH_FAILED","GT did not switch the battery output",q);
        cut=disconnect;
        restored=!disconnect;
        JsonObject after=GtPower.snapshot(ctx,p);
        if (!m.equals(after.getAsJsonObject("machine")) || !before.get("totalEU").equals(after.get("totalEU")))
            throw failure("GT_SWITCH_FAILED","Unexpected same-tick machine or energy change",p);
        after.add("switch",obj("path","onWrenchRightClick","from",from.name(),"to",to.name(),
                "actor",ctx.actorId,"before",before));
        return after;
    }

    private static void cells(IGregTechTileEntity source, int[] q) {
        for (int slot = 0; slot < 4; slot++) {
            ItemStack cell = ItemList.Battery_RE_LV_Lithium.getWithCharge(1, CHARGE);
            if (cell == null || !GTModHandler.isElectricItem(cell, (byte) 1) || !GTModHandler.isChargerItem(cell)) {
                throw failure("GT_BATTERY_MISMATCH", "Expected an LV lithium cell", q);
            }
            insert(source, slot, cell, EAST, q);
        }
    }

    /** Only the last line constructed by this task, never an arbitrary existing machine. */
    JsonObject supply(ForgeContext ctx, int[] p, boolean connect) {
        permit(ctx,p);
        if (!java.util.Arrays.equals(anchor,p) || cut || (connect ? connected : (!connected || fed)))
            throw failure("GT_LINE_STATE","Requires this task's fresh line and unused supply operation",p);
        int[] q=GtPower.source(p);
        JsonObject before=GtPower.read(ctx,p);
        ctx.charge(6);
        if (GtPower.device(ctx,p,false)!=installedMachine || GtPower.device(ctx,q,true)!=installedSource)
            throw failure("GT_TILE_CHANGED","Power line was replaced",p);
        JsonObject machine=before.getAsJsonObject("machine");
        JsonObject output=machine.getAsJsonObject("output");
        if (machine.get("active").getAsBoolean() || machine.get("duration").getAsInt()!=0)
            throw failure("GT_LINE_STATE","Expected an idle furnace",p);
        if (connect) {
            if (before.get("totalEU").getAsLong()!=0
                    || before.getAsJsonObject("source").get("occupiedSlots").getAsInt()!=0
                    || output.get("count").getAsInt()!=0)
                throw failure("GT_LINE_STATE","Expected empty battery buffer before connection",q);
            cells(installedSource,q);
            connected=true;
        } else {
            if (!ctx.writable("minecraft:cobblestone") || output.get("count").getAsInt()!=64
                    || !"minecraft:stone".equals(output.get("item").getAsString())
                    || machine.getAsJsonObject("input").get("count").getAsInt()!=0)
                throw failure("GT_LINE_STATE","Extra input requires the full natural output stack",p);
            MTEBasicMachine unit=(MTEBasicMachine)installedMachine.getMetaTileEntity();
            insert(installedMachine,unit.getInputSlot(),new ItemStack(Blocks.cobblestone,1,0),UP,p);
            fed=true;
        }
        JsonObject after=GtPower.snapshot(ctx,p);
        after.addProperty("supply",connect ? "four_lv_cells" : "one_cobblestone");
        return after;
    }

    private static void check(ForgeContext ctx, EntityPlayerMP owner, ItemStack stack, int id, int[] p) {
        Block block = GregTechAPI.sBlockMachines;
        if (block == null || !"gregtech:gt.blockmachines".equals(Block.blockRegistry.getNameForObject(block))
                || stack == null || !(stack.getItem() instanceof ItemBlock) || stack.getItem() != Item.getItemFromBlock(block)
                || stack.getItemDamage() != id || stack.stackSize != 1 || stack.hasTagCompound()) {
            throw failure("GT_REGISTRY_MISMATCH", "Expected an empty LV device", p);
        }
        if (!ctx.world.canMineBlock(owner, p[0], p[1], p[2])
                || !owner.canPlayerEdit(p[0], p[1], p[2], UP.ordinal(), stack)) {
            throw failure("PERMISSION_DENIED", "LV fixture placement denied", p);
        }
    }

    private static IGregTechTileEntity place(ForgeContext ctx, EntityPlayerMP owner, ItemStack stack,
                                            int[] p, boolean source) {
        float yaw = owner.rotationYaw, pitch = owner.rotationPitch;
        double x = owner.posX, y = owner.posY, z = owner.posZ;
        try {
            owner.setPositionAndRotation(p[0] + .5, p[1], p[2] + 1.5, source ? 270 : 180, 0);
            if (ctx.world.getBlock(p[0], p[1], p[2]) != Blocks.air || GtAdapter.peek(ctx, p[0], p[1], p[2]) != null
                    || !((ItemBlock) stack.getItem()).placeBlockAt(stack, owner, ctx.world, p[0], p[1], p[2],
                            UP.ordinal(), .5F, 1F, .5F, 0)) {
                throw failure("GT_PLACEMENT_FAILED", "LV fixture placement rejected", p);
            }
        } finally {
            owner.setPositionAndRotation(x, y, z, yaw, pitch);
        }
        IGregTechTileEntity tile = GtPower.device(ctx, p, source);
        IInventory inv = tile;
        if (!owner.getUniqueID().equals(tile.getOwnerUuid()) || inv.getSizeInventory() < 1 || inv.getSizeInventory() > 64) {
            throw failure("GT_PLACEMENT_MISMATCH", "Unexpected LV owner or inventory", p);
        }
        for (int i = 0; i < inv.getSizeInventory(); i++) {
            if (inv.getStackInSlot(i) != null) throw failure("GT_OCCUPIED", "Unexpected initial contents", p);
        }
        return tile;
    }

    private static void insert(ISidedInventory inventory, int slot, ItemStack item, ForgeDirection face, int[] p) {
        if (item.stackSize < 1 || item.stackSize > Math.min(item.getMaxStackSize(), inventory.getInventoryStackLimit())
                || inventory.getStackInSlot(slot) != null
                || !inventory.canInsertItem(slot, item, face.ordinal())) {
            throw failure("GT_INPUT_REFUSED", "LV fixture input refused", p);
        }
        inventory.setInventorySlotContents(slot, item);
        inventory.markDirty();
    }
}
