package mtb.forge;

import com.google.gson.*;
import java.util.*;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.world.ChunkPosition;

import static mtb.core.Json.*;

/** Bounded, same-level walkability probe for a standing player. Does not move the actor. */
final class PathProbe {
    private final ArrayDeque<ChunkPosition> frontier = new ArrayDeque<>();
    private final Map<ChunkPosition,ChunkPosition> parents = new HashMap<>();
    private final ChunkPosition end;
    private final int y, max;
    private final int[] start;
    private int blocked;
    private int[] first;

    PathProbe(ForgeContext ctx, JsonObject s) {
        start = pos(s,"at");
        int[] goal = pos(s,"end");
        y = start[1];
        max = num(s,"maxNodes",1024);
        if (max > 8192 || goal[1] != y) throw new Problem("UNSUPPORTED","Same-level path of at most 8192 nodes required");
        end = new ChunkPosition(goal[0],y,goal[2]);
        visit(ctx,start[0],start[2],null);
    }

    private void visit(ForgeContext ctx,int x,int z,ChunkPosition from) {
        ChunkPosition p = new ChunkPosition(x,y,z);
        if (parents.containsKey(p) || parents.size() >= max) return;
        ctx.requireLoaded(x,y-1,z);
        ctx.requireLoaded(x,y+1,z);
        ctx.charge(3);
        parents.put(p,from);
        Block floor = ctx.world.getBlock(x,y-1,z);
        if (!floor.getMaterial().blocksMovement() ||
                ctx.world.getBlock(x,y,z).getCollisionBoundingBoxFromPool(ctx.world,x,y,z) != null ||
                ctx.world.getBlock(x,y+1,z).getCollisionBoundingBoxFromPool(ctx.world,x,y+1,z) != null) {
            blocked++;
            if (first == null) first = new int[]{x,y,z};
        } else frontier.add(p);
    }

    JsonObject advance(ForgeContext ctx) {
        long until = System.nanoTime()+2000000;
        while (!frontier.isEmpty() && System.nanoTime()<until) {
            ChunkPosition p = frontier.remove();
            int x = p.chunkPosX,z = p.chunkPosZ;
            if (p.equals(end)) {
                LinkedList<int[]> route = new LinkedList<>();
                while (p != null) { route.addFirst(new int[]{p.chunkPosX,y,p.chunkPosZ}); p = parents.get(p); }
                return obj("reachable",true,"path",route,"visited",parents.size(),"model","level_grid");
            }
            visit(ctx,x+1,z,p);
            visit(ctx,x-1,z,p);
            visit(ctx,x,z+1,p);
            visit(ctx,x,z-1,p);
        }
        if (!frontier.isEmpty()) return null;
        if (parents.size() >= max) throw new Problem("SEARCH_LIMIT","Cannot determine reachability within node limit");
        return obj("reachable",false,"xyz",first,"blocked",blocked,"visited",parents.size(),"model","level_grid");
    }
}
