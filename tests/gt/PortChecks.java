package mtb.gt;

import com.google.gson.JsonObject;
import gregtech.api.interfaces.tileentity.IEnergyConnected;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.inventory.ISidedInventory;
import net.minecraft.item.ItemStack;
import net.minecraftforge.common.util.ForgeDirection;
import net.minecraftforge.fluids.Fluid;
import net.minecraftforge.fluids.FluidStack;
import net.minecraftforge.fluids.FluidTankInfo;
import net.minecraftforge.fluids.IFluidHandler;

import static mtb.core.Json.arr;
import static net.minecraftforge.common.util.ForgeDirection.*;

/** Real GT/Forge interfaces with test data, not a loaded machine or a simulated transfer. */
final class PortChecks {
    private static int checked;

    private static void check(boolean ok) {
        if (!ok) throw new AssertionError("Port check " + (checked + 1));
        checked++;
    }

    static void verify() {
        Stub tile = new Stub();
        for (ForgeDirection side : VALID_DIRECTIONS) {
            JsonObject e = GtPorts.energy(tile, side);
            check(e.get("input").getAsBoolean() == (side == NORTH));
            check(e.get("output").getAsBoolean() == (side == SOUTH));
            check(e.get("cachedInput").getAsBoolean() == (side == WEST));
            check(e.get("cachedOutput").getAsBoolean() == (side == EAST));
            JsonObject items = GtPorts.slots(tile, side);
            check(items.get("inventorySize").getAsInt() == 9 && items.get("count").getAsInt() == 2);
            check(items.getAsJsonArray("slots").equals(arr(side.ordinal(), 8)));
            check(!items.get("truncated").getAsBoolean());
            JsonObject tanks = GtValues.tanks(tile, side);
            check(tanks.get("side").getAsString().equals(side.name()));
            check(tanks.getAsJsonArray("tanks").get(0).getAsJsonObject().get("capacity").getAsInt()
                    == 8000 + side.ordinal());
        }
        check(tile.slotCalls == 6 && tile.tankCalls == 6);
        tile.partial = true;
        JsonObject energy = GtPorts.energy(tile, NORTH);
        check(!energy.has("input") && !energy.has("output"));
        JsonObject missing = energy.getAsJsonObject("unavailable");
        check("AbstractMethodError".equals(missing.get("input").getAsString()));
        check("UnsupportedOperationException".equals(missing.get("output").getAsString()));
        check(energy.has("cachedInput") && energy.has("cachedOutput"));
        JsonObject out = new JsonObject();
        GtPorts.read(out, "missing", () -> null);
        check("NO_DATA".equals(out.getAsJsonObject("unavailable").get("missing").getAsString()));
        GtPorts.read(out, "bad", () -> { throw new IllegalStateException("private data"); });
        check(!out.toString().contains("private data") && !out.has("bad"));

        tile.size = 1025;
        check(unavailable(GtPorts.slots(tile, DOWN), "INVENTORY_LIMIT"));
        tile.size = -1;
        check(unavailable(GtPorts.slots(tile, UP), "INVALID_SIZE"));
        check(tile.slotCalls == 6);
        tile.size = 72;
        tile.visible = new int[72];
        for (int i = 0; i < tile.size; i++) tile.visible[i] = i;
        JsonObject bounded = GtPorts.slots(tile, EAST);
        check(bounded.get("truncated").getAsBoolean() && bounded.get("count").getAsInt() == 72
                && bounded.getAsJsonArray("slots").size() == 64);
        tile.visible[0] = 72;
        check(unavailable(GtPorts.slots(tile, SOUTH), "INVALID_SLOT"));
        check(bounded.getAsJsonArray("slots").get(0).getAsInt() == 0);
        tile.visible[0] = -1;
        check(unavailable(GtPorts.slots(tile, SOUTH), "INVALID_SLOT"));
        tile.visible = new int[0];
        check(GtPorts.slots(tile, WEST).getAsJsonArray("slots").size() == 0);
        tile.visible = null;
        check(unavailable(GtPorts.slots(tile, NORTH), "NO_DATA"));
        JsonObject tanks = GtValues.tanks(tile, EAST);
        check(tanks.get("truncated").getAsBoolean() && tanks.getAsJsonArray("tanks").size() == 16);
        check(tanks.getAsJsonArray("tanks").get(0).getAsJsonObject().get("unavailable").getAsBoolean());

        String[] names = {"ULV", "LV"};
        long[] volts = {8, 32};
        check(GtPortRules.tier(-1, names, volts) == null && GtPortRules.tier(2, names, volts) == null);
        check("LV".equals(GtPortRules.tier(1, names, volts).get("name").getAsString()));
        check(GtPortRules.tier(0, names, volts).get("nominalVoltage").getAsLong() == 8);
        check(GtPortRules.basicFaces(SOUTH, UNKNOWN, false) == null);
        JsonObject sides = GtPortRules.basicFaces(SOUTH, NORTH, false);
        check(sides.getAsJsonArray("insertFaces").equals(arr("DOWN", "UP", "WEST", "EAST")));
        check(sides.getAsJsonArray("extractFaces").equals(arr("DOWN", "UP", "SOUTH", "WEST", "EAST")));
        JsonObject open = GtPortRules.basicFaces(SOUTH, NORTH, true);
        check(open.getAsJsonArray("insertFaces").equals(open.getAsJsonArray("extractFaces")));
        System.out.println("GT six-face API/guard checks: " + checked + ", synthetic data, no world or transfer");
    }

    private static boolean unavailable(JsonObject info, String reason) {
        return !info.has("slots") && reason.equals(info.getAsJsonObject("unavailable").get("slots").getAsString());
    }

    /** All unneeded methods fail immediately, including probes that could call a simulated inventory operation. */
    private static final class Stub implements IEnergyConnected, ISidedInventory, IFluidHandler {
        boolean partial;
        int slotCalls, tankCalls;
        int size = 9;
        int[] visible;

        @Override public boolean inputEnergyFrom(ForgeDirection side, boolean cache) {
            if (partial && !cache) throw new AbstractMethodError();
            return side == (cache ? WEST : NORTH);
        }
        @Override public boolean outputsEnergyTo(ForgeDirection side, boolean cache) {
            if (partial && !cache) throw new UnsupportedOperationException();
            return side == (cache ? EAST : SOUTH);
        }
        @Override public int getSizeInventory() { return size; }
        @Override public int[] getAccessibleSlotsFromSide(int side) {
            slotCalls++;
            return partial ? visible : new int[]{side, 8};
        }
        @Override public FluidTankInfo[] getTankInfo(ForgeDirection side) {
            tankCalls++;
            return partial ? new FluidTankInfo[17] : new FluidTankInfo[]{new FluidTankInfo(null, 8000 + side.ordinal())};
        }

        @Override public long injectEnergyUnits(ForgeDirection side, long v, long a) { throw new AssertionError(); }
        @Override public boolean inputEnergyFrom(ForgeDirection side) { throw new AssertionError(); }
        @Override public boolean outputsEnergyTo(ForgeDirection side) { throw new AssertionError(); }
        @Override public byte getColorization() { throw new AssertionError(); }
        @Override public byte setColorization(byte value) { throw new AssertionError(); }
        @Override public int fill(ForgeDirection s, FluidStack f, boolean apply) { throw new AssertionError(); }
        @Override public FluidStack drain(ForgeDirection s, FluidStack f, boolean apply) { throw new AssertionError(); }
        @Override public FluidStack drain(ForgeDirection s, int n, boolean apply) { throw new AssertionError(); }
        @Override public boolean canFill(ForgeDirection side, Fluid fluid) { throw new AssertionError(); }
        @Override public boolean canDrain(ForgeDirection side, Fluid fluid) { throw new AssertionError(); }
        @Override public ItemStack getStackInSlot(int slot) { throw new AssertionError(); }
        @Override public ItemStack decrStackSize(int slot, int n) { throw new AssertionError(); }
        @Override public ItemStack getStackInSlotOnClosing(int slot) { throw new AssertionError(); }
        @Override public void setInventorySlotContents(int slot, ItemStack stack) { throw new AssertionError(); }
        @Override public String getInventoryName() { throw new AssertionError(); }
        @Override public boolean hasCustomInventoryName() { throw new AssertionError(); }
        @Override public int getInventoryStackLimit() { throw new AssertionError(); }
        @Override public void markDirty() { throw new AssertionError(); }
        @Override public boolean isUseableByPlayer(EntityPlayer player) { throw new AssertionError(); }
        @Override public void openInventory() { throw new AssertionError(); }
        @Override public void closeInventory() { throw new AssertionError(); }
        @Override public boolean isItemValidForSlot(int i, ItemStack stack) { throw new AssertionError(); }
        @Override public boolean canInsertItem(int i, ItemStack stack, int s) { throw new AssertionError(); }
        @Override public boolean canExtractItem(int i, ItemStack stack, int s) { throw new AssertionError(); }
    }
}
