package mtb.gt;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import gregtech.api.interfaces.tileentity.IGregTechTileEntity;
import mtb.core.Problem;
import mtb.forge.Adapters;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import net.minecraft.block.Block;
import net.minecraft.tileentity.TileEntity;
import net.minecraft.world.ChunkPosition;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;
import static mtb.core.Json.pos;

final class GtAdapter implements ForgeAdapter {
    private GtDiscovery cursor;
    private final GtPowerSetup power = new GtPowerSetup();
    private long waitStart = -1;
    private IGregTechTileEntity tracked;
    private JsonArray samples;
    private long previousTick, missedTicks;

    static void register() {
        String[] ops = Boolean.getBoolean("mtb.gt.fixture")
                ? new String[] {"gt.read", "gt.ports", "gt.timeline", "gt.discover", "gt.fixture",
                        "gt.powerRead", "gt.powerSetup", "gt.powerConnect", "gt.powerFeed", "gt.waitFull",
                        "gt.powerCut", "gt.powerRestore"}
                : new String[] {"gt.read", "gt.ports", "gt.timeline", "gt.discover", "gt.powerRead", "gt.waitFull"};
        Adapters.register("gt", GtModule.VERSION, GtAdapter::new, ops);
    }

    @Override
    public JsonObject execute(ForgeContext ctx, JsonObject step) {
        String op = step.get("op").getAsString();
        if ("gt.discover".equals(op)) {
            if (cursor == null) cursor = new GtDiscovery(step);
            JsonObject page = cursor.nextPage(ctx.tick);
            if (page != null) cursor = null;
            else if (ctx.tick % 10 == 0) ctx.progress(cursor.progress());
            return page;
        }
        int[] p = pos(step, "at");
        if ("gt.powerSetup".equals(op)) return power.install(ctx, p, step);
        if ("gt.powerConnect".equals(op) || "gt.powerFeed".equals(op))
            return power.supply(ctx, p, "gt.powerConnect".equals(op));
        if ("gt.powerCut".equals(op) || "gt.powerRestore".equals(op))
            return power.switchOutput(ctx, p, "gt.powerCut".equals(op));
        if ("gt.waitFull".equals(op)) {
            int limit = number(step, "ticks", 0, 1, 12000);
            if (waitStart < 0) waitStart = ctx.tick;
            JsonObject state = GtPower.read(ctx,p);
            JsonObject machine = state.getAsJsonObject("machine");
            int count = machine.getAsJsonObject("output").get("count").getAsInt();
            long elapsed = ctx.tick - waitStart;
            if (count == 64 && !machine.get("active").getAsBoolean()) {
                state.addProperty("waited",elapsed);
                waitStart = -1;
                return state;
            }
            if (elapsed >= limit) throw failure("GT_WAIT_LIMIT","Full output not observed, count=" + count,p);
            if (elapsed % 20 == 0) ctx.progress(obj("elapsed",elapsed,"count",count,"limit",limit));
            return null;
        }
        if ("gt.powerRead".equals(op)) return GtPower.read(ctx, p);
        if ("gt.fixture".equals(op)) return GtFixture.install(ctx, step, p);
        if ("gt.timeline".equals(op)) return timeline(ctx, step, p);
        boolean ports = "gt.ports".equals(op);
        if (!ports && !"gt.read".equals(op)) throw new Problem("UNSUPPORTED", "Unknown GT operation");
        ctx.requireLoaded(p[0], p[1], p[2]);
        ctx.charge(1);
        IGregTechTileEntity tile = tile(ctx, p);
        JsonObject out = identity(ctx, tile, p);
        if (ports) GtPorts.inspect(tile, out);
        else GtValues.inspect(tile, step, out);
        return out;
    }

    private JsonObject timeline(ForgeContext ctx, JsonObject step, int[] p) {
        int ticks = number(step, "ticks", 0, 1, 200);
        ctx.requireLoaded(p[0], p[1], p[2]);
        ctx.charge(1);
        IGregTechTileEntity tile = tile(ctx, p);
        if (samples == null) {
            tracked = tile;
            samples = new JsonArray();
            missedTicks = 0;
        } else {
            if (tile != tracked) throw failure("GT_TILE_CHANGED", "Tile replaced while sampling", p);
            if (ctx.tick <= previousTick) throw failure("GT_TICK_ORDER", "Non-monotonic sample", p);
            missedTicks += ctx.tick - previousTick - 1;
        }
        JsonObject sample = obj("tick", ctx.tick);
        GtValues.runningState(tile, sample);
        samples.add(sample);
        previousTick = ctx.tick;
        if (samples.size() < ticks) {
            if (samples.size() % 10 == 0) ctx.progress(obj("count", samples.size(), "total", ticks));
            return null;
        }
        JsonObject out = identity(ctx, tile, p);
        out.addProperty("count", samples.size());
        out.addProperty("missedTicks", missedTicks);
        out.add("samples", samples);
        samples = null;
        tracked = null;
        return out;
    }

    @Override
    public void close(ForgeContext ctx) {
        cursor = null;
        tracked = null;
        samples = null;
    }

    /** World.getTileEntity may create a missing tile. Inspect only the map of an existing chunk. */
    static TileEntity peek(ForgeContext ctx, int x, int y, int z) {
        ctx.requireLoaded(x, y, z);
        return ctx.world.getChunkFromChunkCoords(x >> 4, z >> 4).chunkTileEntityMap
                .get(new ChunkPosition(x & 15, y, z & 15));
    }

    static IGregTechTileEntity tile(ForgeContext ctx, int[] p) {
        TileEntity raw = peek(ctx, p[0], p[1], p[2]);
        if (!(raw instanceof IGregTechTileEntity)) {
            throw failure("GT_NOT_MACHINE", "Expected a GregTech tile", p);
        }
        IGregTechTileEntity tile = (IGregTechTileEntity) raw;
        IMetaTileEntity mte = tile.getMetaTileEntity();
        if (raw.isInvalid() || !tile.canAccessData() || mte == null || mte.getBaseMetaTileEntity() != tile) {
            throw failure("GT_TILE_UNAVAILABLE", "Uninitialized or detached meta tile", p);
        }
        return tile;
    }

    static JsonObject identity(ForgeContext ctx, IGregTechTileEntity tile, int[] p) {
        Block block = ctx.world.getBlock(p[0], p[1], p[2]);
        return obj("xyz", arr(p[0], p[1], p[2]), "tick", ctx.tick, "source", "gregtech.tile",
                "block", Block.blockRegistry.getNameForObject(block),
                "meta", ctx.world.getBlockMetadata(p[0], p[1], p[2]),
                "name", tile.getMetaTileEntity().getMetaName(), "metaTileId", tile.getMetaTileID(),
                "facing", tile.getFrontFacing().name());
    }

    static Problem failure(String code, String message, int[] p) {
        return new Problem(code, message, p[0], p[1], p[2]);
    }

    static int number(JsonObject step, String field, int fallback, int min, int max) {
        int value = step.has(field) ? step.get(field).getAsInt() : fallback;
        if (value < min || value > max) {
            throw new Problem("INVALID_ARGUMENT", field + " outside [" + min + "," + max + "]");
        }
        return value;
    }
}
