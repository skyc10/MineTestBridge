package mtb.forge;

import com.google.gson.*;
import java.util.*;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.init.Blocks;

import static mtb.core.Json.*;

/** A bounded 3D scan, ordered Y/Z/X. Unloaded cells have a distinct status and no block name. */
final class VolumeScan {
    private final int[] at, size;
    private final int volume;
    private final boolean clearance, load;
    private final JsonArray cells = new JsonArray();
    private final long firstTick;
    private int index, unloaded, obstacles;
    private JsonObject first;

    VolumeScan(ForgeContext ctx, JsonObject step) {
        at = pos(step,"at");
        size = pos(step,"size");
        firstTick = ctx.tick;
        clearance = "world.clearance".equals(str(step,"op",""));
        load = flag(step,"load");
        long count = 1;
        for (int n : size) {
            count *= n;
            if (n <= 0 || count > (clearance ? 4194304 : 32768))
                throw new Problem("BUDGET_EXCEEDED","Split large snapshots into volumes of at most 32768 cells");
        }
        volume = (int)count;
        ctx.charge(volume);
    }

    JsonObject advance(ForgeContext ctx) {
        long until = System.nanoTime()+3000000;
        int end = Math.min(volume,index+4096);
        while (index < end && System.nanoTime() < until) {
            int x = at[0]+index%size[0], y = at[1]+index/size[0]/size[2], z = at[2]+index/size[0]%size[2];
            if (load && ((x & 15) == 0 || x == at[0]) && y == at[1] && ((z & 15) == 0 || z == at[2]))
                ctx.load(x,y,z);
            if (!ctx.loaded(x,y,z)) {
                unloaded++;
                JsonObject missing = obj("xyz",new int[]{x,y,z},"loaded",false,"kind","unloaded","tick",ctx.tick);
                if (first == null) first = missing;
                if (!clearance || cells.size()<64) cells.add(missing);
            } else if (clearance) {
                Block b = ctx.world.getBlock(x,y,z);
                if (b != Blocks.air || WorldOps.tile(ctx.world,x,y,z) != null) {
                    obstacles++;
                    if (cells.size()<64) {
                        JsonObject row = WorldOps.block(ctx,x,y,z);
                        row.addProperty("kind","obstacle");
                        row.addProperty("collision",b.getCollisionBoundingBoxFromPool(ctx.world,x,y,z) != null);
                        if (first == null) first = row;
                        cells.add(row);
                    }
                }
            } else cells.add(WorldOps.block(ctx,x,y,z));
            index++;
        }
        if (index < volume) {
            ctx.progress(obj("phase","scan","processed",index,"total",volume));
            return null;
        }
        JsonObject result = obj("origin",at,"size",size,"source","server_world","order","YZX","volume",volume,
                "firstTick",firstTick,"lastTick",ctx.tick,"unloaded",unloaded,"complete",unloaded == 0,
                "firstDifference",first,"cells",cells);
        if (clearance) {
            result.addProperty("total",obstacles+unloaded);
            result.addProperty("obstacles",obstacles);
            result.addProperty("clear",obstacles+unloaded == 0);
        }
        return result;
    }
}
