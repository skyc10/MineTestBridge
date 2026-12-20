package mtb.forge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.inventory.IInventory;
import net.minecraft.nbt.*;
import net.minecraft.tileentity.TileEntity;
import net.minecraftforge.common.util.ForgeDirection;
import net.minecraftforge.fluids.*;

import static mtb.core.Json.*;

final class TileProbe {
    private TileProbe() {}

    static JsonObject read(ForgeContext ctx, int[] p, boolean nbt) {
        JsonObject result = WorldOps.block(ctx,p[0],p[1],p[2]);
        TileEntity te = WorldOps.tile(ctx.world,p[0],p[1],p[2]);
        if (te == null) {
            result.addProperty("unavailable","no_tile");
            return result;
        }
        result.addProperty("type",te.getClass().getName());
        result.addProperty("valid",!te.isInvalid());
        if (te instanceof IInventory) {
            IInventory inventory = (IInventory)te;
            int n = inventory.getSizeInventory();
            result.addProperty("size",n);
            if (n >= 0 && n <= 256) result.add("slots",ActorInventory.slots(inventory));
            else result.addProperty("slotsUnavailable","inventory_limit");
        }
        if (te instanceof IFluidHandler) {
            JsonArray tanks = new JsonArray();
            FluidTankInfo[] all = ((IFluidHandler)te).getTankInfo(ForgeDirection.UNKNOWN);
            if (all != null) for (FluidTankInfo tank : all) {
                if (tank == null || tanks.size() >= 64) continue;
                FluidStack f = tank.fluid;
                tanks.add(obj("capacity",tank.capacity,"unit","mB","amount",f == null ? 0 : f.amount,
                        "fluid",f == null || f.getFluid() == null ? null : f.getFluid().getName()));
            }
            result.add("tanks",tanks);
        }
        if (nbt) {
            NBTTagCompound compound = new NBTTagCompound();
            te.writeToNBT(compound);
            result.add("nbt",compound(compound,0,new int[]{512}));
        }
        return result;
    }

    /** Bounded data view. Do not copy command text, credentials, books or arbitrary byte arrays. */
    private static JsonObject compound(NBTTagCompound tag,int depth,int[] left) {
        JsonObject out = obj();
        if (depth > 6) return obj("truncated",true);
        for (String name : new TreeSet<>(tag.func_150296_c())) {
            if (--left[0] < 0) { out.addProperty("truncated",true); break; }
            if (name.length() > 128 || name.matches("(?i).*(pass|secret|token|command|owner|author|pages|chat|uuid).*")) continue;
            int type = tag.func_150299_b(name);
            switch (type) {
                case 1: case 2: case 3: case 4: out.addProperty(name,tag.getLong(name)); break;
                case 5: case 6:
                    double d = tag.getDouble(name);
                    if (Double.isFinite(d)) out.addProperty(name,d);
                    break;
                case 8:
                    String v = tag.getString(name);
                    if (v.length() <= 256) out.addProperty(name,v);
                    break;
                case 9:
                    NBTTagList list = (NBTTagList)tag.getTag(name);
                    if (list.func_150303_d() == 10) {
                        JsonArray data = new JsonArray();
                        for (int i=0; i<list.tagCount() && i<64 && left[0]>0; i++)
                            data.add(compound(list.getCompoundTagAt(i),depth+1,left));
                        out.add(name,data);
                    } else out.add(name,obj("listType",list.func_150303_d(),"length",list.tagCount()));
                    break;
                case 10: out.add(name,compound(tag.getCompoundTag(name),depth+1,left)); break;
                default: out.add(name,obj("omittedType",type));
            }
        }
        return out;
    }
}
