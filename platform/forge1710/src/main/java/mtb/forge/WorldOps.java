package mtb.forge;

import com.google.gson.*;
import java.util.*;
import mtb.core.Problem;
import mtb.core.FieldSeries;
import mtb.core.ObservationWindow;
import mtb.core.TickTrace;
import net.minecraft.block.Block;
import net.minecraft.init.Blocks;
import net.minecraft.server.MinecraftServer;
import net.minecraft.tileentity.TileEntity;
import net.minecraft.util.AxisAlignedBB;
import net.minecraft.world.*;
import net.minecraft.world.chunk.Chunk;

import static mtb.core.Json.*;

/** World mutations are explicit fixture/fault operations. No player or machine outputs are simulated. */
final class WorldOps {
    private long started = -1;
    private VolumeScan scan;
    private PathProbe path;
    private FieldSeries series;
    private TickTrace clock;
    private ObservationWindow window;
    private TileEntity watched;
    private JsonArray timeline = new JsonArray();
    private final List<Long> samples = new ArrayList<>();
    private long peak;

    static String key(Block b) { return Block.blockRegistry.getNameForObject(b); }

    static Block resolve(String name) {
        Block block = (Block)Block.blockRegistry.getObject(name);
        if (block == null || !name.equals(key(block))) throw new Problem("UNKNOWN_BLOCK","Unregistered block " + name);
        return block;
    }

    static TileEntity tile(WorldServer world, int x, int y, int z) {
        Chunk chunk = world.getChunkFromChunkCoords(x>>4,z>>4);
        return chunk.chunkTileEntityMap.get(new ChunkPosition(x & 15,y,z & 15));
    }

    static JsonObject block(ForgeContext ctx, int x, int y, int z) {
        ctx.requireLoaded(x,y,z);
        Block b = ctx.world.getBlock(x,y,z);
        return obj("xyz",new int[]{x,y,z},"block",key(b),"meta",ctx.world.getBlockMetadata(x,y,z),
                "tile",tile(ctx.world,x,y,z) != null,"tick",ctx.tick,"loaded",true);
    }

    private JsonObject mutate(ForgeContext ctx, JsonObject s, String op, int x, int y, int z) {
        if (!ctx.allowed(ctx.actorId)) throw new Problem("PERMISSION_DENIED","Actor is read only", x,y,z);
        boolean power = "fault.power".equals(op);
        boolean remove = "fault.remove".equals(op) || "world.break".equals(op) || (power && !flag(s,"enabled"));
        String name = power ? "minecraft:redstone_block" : str(s,"block","");
        Block requested = name.isEmpty() ? null : resolve(name);
        if (flag(s,"load")) ctx.load(x,y,z);
        ctx.requireLoaded(x,y,z);
        ctx.charge(1);
        WorldServer w = ctx.world;
        JsonObject before = block(ctx,x,y,z);
        Block old = w.getBlock(x,y,z);
        int meta = num(s,"meta",0);
        if (tile(w,x,y,z) != null || old.hasTileEntity(w.getBlockMetadata(x,y,z)))
            throw new Problem("PROTECTED_TILE","Fixture operations cannot replace a tile",x,y,z);
        if (remove) {
            if (old == Blocks.air || (requested != null && old != requested) ||
                    (s.has("meta") && w.getBlockMetadata(x,y,z) != meta))
                throw new Problem("PRECONDITION","Unexpected removal target",x,y,z);
            if (!ctx.writable(key(old))) throw new Problem("PERMISSION_DENIED","Disallowed target",x,y,z);
            if (!w.setBlockToAir(x,y,z) || w.getBlock(x,y,z) != Blocks.air)
                throw new Problem("REMOVE_FAILED","Block remains present",x,y,z);
        } else {
            if (old != Blocks.air) throw new Problem("OCCUPIED","Position must be empty",x,y,z);
            if (requested == null || requested == Blocks.air || !ctx.writable(name) || requested.hasTileEntity(meta))
                throw new Problem("PERMISSION_DENIED","Use an approved fixture for tile entities",x,y,z);
            if (!w.checkNoEntityCollision(AxisAlignedBB.getBoundingBox(x,y,z,x+1,y+1,z+1)))
                throw new Problem("COLLISION","An entity occupies this position",x,y,z);
            if (!w.setBlock(x,y,z,requested,meta,3) || w.getBlock(x,y,z) != requested || w.getBlockMetadata(x,y,z) != meta)
                throw new Problem("PLACE_FAILED","Unexpected state after placement",x,y,z);
        }
        JsonObject after = block(ctx,x,y,z);
        after.add("before",before);
        after.addProperty("method",power ? "redstone_input" : "native_fixture");
        return after;
    }

    JsonObject execute(ForgeContext ctx, JsonObject step) {
        String op = str(step,"op","");
        if (started == -1) started = ctx.tick;
        JsonObject result = advance(ctx,step,op);
        if (result != null) {
            started = -1;
            scan = null;
            path = null;
            series = null;
            clock = null;
            window = null;
            watched = null;
        }
        return result;
    }

    private JsonObject advance(ForgeContext ctx, JsonObject step, String op) {
        long elapsed = ctx.tick - started;
        int ticks = num(step,"ticks",0);
        if ("wait.ticks".equals(op)) return elapsed >= ticks ? obj("elapsed",elapsed,"tick",ctx.tick) : null;
        if ("observe.clock".equals(op)) {
            if (clock == null) clock = new TickTrace(ticks, num(step,"stopAtGapMs",0));
            if (clock.add(ctx.tick, MinecraftServer.getServer().getTickCounter(),
                    ctx.world.getTotalWorldTime(), System.nanoTime())) return clock.result();
            ctx.progress(clock.progress());
            return null;
        }
        if ("observe.performance".equals(op)) {
            if (ticks > 12000) throw new Problem("BUDGET_EXCEEDED","At most 12,000 tick samples");
            MinecraftServer server = MinecraftServer.getServer();
            long time = server.tickTimeArray[Math.floorMod(server.getTickCounter()-1,100)];
            samples.add(time);
            Runtime runtime = Runtime.getRuntime();
            peak = Math.max(peak,runtime.totalMemory()-runtime.freeMemory());
            if (samples.size() < ticks) return null;
            Collections.sort(samples);
            JsonObject sample = obj("source","last_completed_server_tick","unit","ms","samples",samples.size(),
                    "medianMs",samples.get((samples.size()-1)/2)/1e6,
                    "p95Ms",samples.get((int)Math.ceil(samples.size()*.95)-1)/1e6,
                    "maxMs",samples.get(samples.size()-1)/1e6,"peakUsedHeapBytes",peak,
                    "loadedChunks",ctx.world.getChunkProvider().getLoadedChunkCount(),"firstTick",started,"lastTick",ctx.tick);
            samples.clear();
            peak = 0;
            return sample;
        }
        if (!step.has("at")) throw new Problem("UNSUPPORTED","Not a world operation");
        int[] p = pos(step,"at");
        int x = p[0], y = p[1], z = p[2];
        ctx.check(x,y,z);
        switch (op) {
            case "world.unload":
                if (elapsed == 0) { ctx.unload(x,y,z); return null; }
                if (ctx.loaded(x,y,z)) {
                    if (elapsed >= 100) throw new Problem("CHUNK_IN_USE","Spawn, player or another loader holds this chunk",p);
                    return null;
                }
                return obj("xyz",p,"loaded",false,"elapsed",elapsed,"tick",ctx.tick);
            case "world.load":
                ctx.load(x,y,z);
                return obj("xyz",p,"loaded",true,"tick",ctx.tick);
            case "world.chunk": return obj("xyz",p,"loaded",ctx.loaded(x,y,z),"tick",ctx.tick);
            case "world.get":
                ctx.charge(1);
                return block(ctx,x,y,z);
            case "world.set": case "world.break": case "fault.remove": case "fault.power": case "fault.obstruct":
                return mutate(ctx,step,op,x,y,z);
            case "world.scan": case "world.clearance":
                if (scan == null) scan = new VolumeScan(ctx,step);
                return scan.advance(ctx);
            case "world.reachable":
                if (path == null) path = new PathProbe(ctx,step);
                return path.advance(ctx);
            case "observe.tile":
                ctx.charge(1);
                return TileProbe.read(ctx,p,flag(step,"nbt"));
            case "observe.machine": return MachineFields.read(ctx,p,str(step,"field",""));
            case "observe.series": return sampleFields(ctx,step,p);
            case "wait.machine":
                JsonObject reading = MachineFields.read(ctx,p,str(step,"field",""),target(ctx,p));
                boolean match = ObservationWindow.matches(reading.get("value"),step.get("expected"),
                        str(step,"compare","eq"));
                return await(ctx,step,reading,match);
            case "observe.timeline":
                if (ticks > 2048) throw new Problem("BUDGET_EXCEEDED","At most 2048 samples");
                // Vanilla weak power may query strong power in the next ring.
                // Preflight those chunks before asking World, which otherwise provides them.
                for (int dx=-2; dx<=2; dx++) for (int dz=-2; dz<=2; dz++) {
                    if (Math.abs(dx)+Math.abs(dz) <= 2) ctx.requireLoaded(x+dx,y,z+dz);
                }
                ctx.check(x,y-2,z);
                ctx.check(x,y+2,z);
                ctx.charge(1);
                JsonObject sample = block(ctx,x,y,z);
                sample.addProperty("redstone",ctx.world.getBlockPowerInput(x,y,z));
                sample.addProperty("indirectPower",ctx.world.getStrongestIndirectPower(x,y,z));
                timeline.add(sample);
                if (timeline.size() < ticks) return null;
                JsonObject data = obj("xyz",p,"samples",timeline,"firstTick",started,"lastTick",ctx.tick);
                timeline = new JsonArray();
                return data;
            case "wait.block":
                if (elapsed == 0) resolve(str(step,"block",""));
                ctx.charge(1);
                JsonObject seen = block(ctx,x,y,z);
                boolean same = str(step,"block","").equals(str(seen,"block",""))
                        && (!step.has("meta") || num(seen,"meta",0)==num(step,"meta",0));
                return await(ctx,step,seen,same);
            default: throw new Problem("UNSUPPORTED",op);
        }
    }

    private TileEntity target(ForgeContext ctx,int[] p) {
        TileEntity current = MachineFields.target(ctx,p);
        if (watched!=null && watched!=current)
            throw new Problem("TILE_CHANGED","Block entity was replaced during observation",p);
        watched = current;
        return current;
    }

    private JsonObject await(ForgeContext ctx,JsonObject step,JsonObject reading,boolean match) {
        if (window==null) window = new ObservationWindow(step);
        boolean satisfied = window.observe(ctx.tick,match,reading);
        JsonObject state = window.progress();
        if (!satisfied) {
            ctx.progress(obj("observed",reading,"window",state));
            return null;
        }
        reading.add("window",state);
        reading.add("elapsed",state.get("elapsed"));
        reading.addProperty("matched",true);
        return reading;
    }

    private JsonObject sampleFields(ForgeContext ctx,JsonObject step,int[] p) {
        if (series==null) series = new FieldSeries(step);
        TileEntity te = target(ctx,p);
        JsonArray values = new JsonArray();
        try {
            for (JsonElement name : step.getAsJsonArray("fields"))
                values.add(MachineFields.read(ctx,p,name.getAsString(),te).get("value"));
            if (!series.add(ctx.tick,values)) {
                ctx.progress(series.progress());
                return null;
            }
        } catch (Problem failure) {
            failure.details.add("progress",series.progress());
            throw failure;
        }
        JsonObject result = series.result();
        result.add("xyz",value(p));
        result.addProperty("source",te.getClass().getName());
        JsonArray columns = new JsonArray();
        for (JsonElement name : step.getAsJsonArray("fields"))
            columns.add(MachineFields.describe().get(name.getAsString()));
        result.add("columns",columns);
        return result;
    }
}
