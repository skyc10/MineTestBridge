package mtb.gtclient;

import com.cleanroommc.modularui.factory.PosGuiData;
import com.cleanroommc.modularui.screen.ModularContainer;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import gregtech.api.GregTechAPI;
import gregtech.api.enums.MetaTileEntityIDs;
import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.inventory.Container;
import net.minecraft.tileentity.TileEntity;
import net.minecraft.world.ChunkPosition;
import net.minecraft.world.World;
import net.minecraftforge.common.util.ForgeDirection;

/** Both ends bind the window to the loaded, unmodified LV electric furnace at exactly this position. */
public final class Furnace {
    public static final String NAME = "basicmachine.e_furnace.tier.01";
    public static final String BLOCK = "gregtech:gt.blockmachines";
    public static final String SCREEN = "GuiContainerWrapper";

    private Furnace() {}

    public static void require(boolean valid, String code, String message) {
        if (!valid) throw new ClientFailure(code, message);
    }

    public static int[] at(JsonObject request) {
        JsonArray xyz = request.getAsJsonArray("at");
        require(xyz != null && xyz.size() == 3, "INVALID_POSITION", "Expected an XYZ position");
        return new int[] {(int) Wire.number(xyz.get(0), -30000000, 30000000),
                (int) Wire.number(xyz.get(1), 0, 255), (int) Wire.number(xyz.get(2), -30000000, 30000000)};
    }

    /** Do not use getTileEntity for probing. It can manufacture a missing TE. */
    public static IGregTechTileEntity find(World world, int[] p) {
        int x = p[0], y = p[1], z = p[2];
        if (!world.blockExists(x, y, z) || world.getBlock(x, y, z) != GregTechAPI.sBlockMachines) return null;
        TileEntity raw = world.getChunkFromChunkCoords(x >> 4, z >> 4).chunkTileEntityMap
                .get(new ChunkPosition(x & 15, y, z & 15));
        if (!(raw instanceof IGregTechTileEntity) || raw.isInvalid()) return null;
        IGregTechTileEntity gt = (IGregTechTileEntity) raw;
        IMetaTileEntity machine = gt.getMetaTileEntity();
        if (!gt.canAccessData() || gt.getMetaTileID() != MetaTileEntityIDs.ELECTRIC_FURNACE_LV.ID
                || machine == null || machine.getBaseMetaTileEntity() != gt || !NAME.equals(machine.getMetaName())) {
            return null;
        }
        // Even an empty hand can trigger onCoverRightClick instead of a normal machine interaction.
        for (ForgeDirection side : ForgeDirection.VALID_DIRECTIONS) {
            require(!gt.hasCoverAtSide(side), "GT_COVERED", "Use an uncovered furnace fixture");
        }
        return gt;
    }

    public static ModularContainer window(EntityPlayer player, int[] p) {
        Container raw = player.openContainer;
        require(player.inventory.getItemStack() == null && raw != player.inventoryContainer
                && raw instanceof ModularContainer && raw.windowId > 0 && raw.windowId <= 255,
                "GT_WRONG_WINDOW", "Expected a synchronized ModularUI2 furnace window and an empty cursor");
        ModularContainer c = (ModularContainer) raw;
        require(!c.isClientOnly() && c.getPlayer() == player && c.getGuiData() != null
                && c.getGuiData().getClass() == PosGuiData.class, "GT_WRONG_WINDOW", "Unexpected GUI owner or factory");
        PosGuiData data = (PosGuiData) c.getGuiData();
        require(data.getPlayer() == player && data.getWorld() == player.worldObj && data.getX() == p[0]
                && data.getY() == p[1] && data.getZ() == p[2], "GT_WRONG_WINDOW", "Unexpected furnace position");
        return c;
    }

    public static void emptyHand(EntityPlayer player) {
        require(player.getHeldItem() == null && player.inventory.getItemStack() == null && !player.isSneaking()
                && !player.isRiding() && !player.isPlayerSleeping() && !player.isDead,
                "GT_UNSAFE_ACTOR", "Expected a standing player with empty hand and cursor");
    }
}
