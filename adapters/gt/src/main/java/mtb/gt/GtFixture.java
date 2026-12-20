package mtb.gt;

import com.google.gson.JsonObject;

import gregtech.api.GregTechAPI;
import gregtech.api.enums.MetaTileEntityIDs;
import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import mtb.forge.ForgeContext;
import net.minecraft.block.Block;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.init.Blocks;
import net.minecraft.item.Item;
import net.minecraft.item.ItemBlock;
import net.minecraft.item.ItemStack;
import net.minecraft.util.AxisAlignedBB;
import net.minecraftforge.common.util.ForgeDirection;

import static mtb.gt.GtAdapter.failure;

/** Tiny, closed set of inert, empty fixtures. Never accepts raw numeric IDs or NBT. */
enum GtFixture {
    FURNACE("electric_furnace_lv", "basicmachine.e_furnace.tier.01", MetaTileEntityIDs.ELECTRIC_FURNACE_LV),
    BUS("input_bus_lv", "hatch.input_bus.tier.01", MetaTileEntityIDs.INPUT_BUS_LV),
    TANK("input_hatch_lv", "hatch.input.tier.01", MetaTileEntityIDs.INPUT_HATCH_LV),
    ENERGY("energy_hatch_ev", "hatch.energy.tier.04", MetaTileEntityIDs.ENERGY_HATCH_EV);

    private final String key, name;
    private final int id;

    GtFixture(String key, String name, MetaTileEntityIDs type) {
        this.key = key;
        this.name = name;
        this.id = type.ID;
    }

    static JsonObject install(ForgeContext ctx, JsonObject step, int[] p) {
        if (!Boolean.getBoolean("mtb.gt.fixture") || !"server_actor".equals(ctx.actorKind)
                || !ctx.allowed(ctx.actorId)) {
            throw failure("PERMISSION_DENIED", "GT fixture requires an authorized server actor and opt-in", p);
        }
        String key = step.get("machine").getAsString();
        for (GtFixture f : values()) if (f.key.equals(key)) return f.place(ctx, p);
        throw failure("INVALID_ARGUMENT", "GT fixture machine is not allowlisted", p);
    }

    private JsonObject place(ForgeContext ctx, int[] p) {
        Block block = GregTechAPI.sBlockMachines;
        IMetaTileEntity prototype = GregTechAPI.METATILEENTITIES[id];
        if (block == null || !"gregtech:gt.blockmachines".equals(Block.blockRegistry.getNameForObject(block))
                || prototype == null || !name.equals(prototype.getMetaName())) {
            throw failure("GT_REGISTRY_MISMATCH", "Missing or incompatible GT machine " + key, p);
        }
        ItemStack stack = prototype.getStackForm(1);
        if (stack == null || !(stack.getItem() instanceof ItemBlock)
                || stack.getItem() != Item.getItemFromBlock(block) || stack.getItemDamage() != id
                || stack.stackSize != 1 || stack.hasTagCompound()) {
            throw failure("GT_REGISTRY_MISMATCH", "Expected one empty machine item", p);
        }

        int x = p[0], y = p[1], z = p[2];
        ctx.check(x, y, z);
        if ((x & 15) == 0 || (z & 15) == 0 || (x & 15) == 15 || (z & 15) == 15) {
            throw failure("GT_CHUNK_EDGE", "3x3x3 fixture clearance must fit in one chunk", p);
        }
        ctx.check(x - 1, y - 1, z - 1);
        ctx.check(x + 1, y + 1, z + 1);
        ctx.charge(28);
        ctx.load(x, y, z);
        for (int dy = y - 1; dy <= y + 1; dy++) {
            for (int dz = z - 1; dz <= z + 1; dz++) {
                for (int dx = x - 1; dx <= x + 1; dx++) {
                    if (ctx.world.getBlock(dx, dy, dz) != Blocks.air || GtAdapter.peek(ctx, dx, dy, dz) != null) {
                        throw failure("GT_OCCUPIED", "Fixture requires an empty 3x3x3 volume", new int[]{dx, dy, dz});
                    }
                }
            }
        }
        AxisAlignedBB box = AxisAlignedBB.getBoundingBox(x - 1, y - 1, z - 1, x + 2, y + 2, z + 2);
        if (!ctx.world.getEntitiesWithinAABBExcludingEntity(null, box).isEmpty()) {
            throw failure("GT_OCCUPIED", "Entity in fixture clearance", p);
        }
        EntityPlayerMP owner = ctx.actors.player(ctx, ctx.actorId);
        // Call GT's placement hook, not its tick loop. This is setup with a supplied item,
        // not an assertion that a network player could place or pay for this machine.
        if (!((ItemBlock) stack.getItem()).placeBlockAt(stack, owner, ctx.world, x, y, z,
                ForgeDirection.UP.ordinal(), 0.5F, 1F, 0.5F, 0) || ctx.world.getBlock(x, y, z) != block) {
            throw failure("GT_PLACEMENT_FAILED", "Machine placement rejected", p);
        }
        IGregTechTileEntity tile = GtAdapter.tile(ctx, p);
        if (tile.getMetaTileID() != id || !name.equals(tile.getMetaTileEntity().getMetaName())
                || !owner.getUniqueID().equals(tile.getOwnerUuid())) {
            throw failure("GT_PLACEMENT_MISMATCH", "Unexpected machine or owner after placement", p);
        }
        JsonObject out = GtAdapter.identity(ctx, tile, p);
        out.addProperty("mode", "fixture");
        out.addProperty("machine", key);
        out.addProperty("ownerActor", ctx.actorId);
        out.addProperty("path", "ItemBlock.placeBlockAt");
        return out;
    }
}
