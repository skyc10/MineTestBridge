package mtb.forge;

import com.google.gson.JsonObject;
import java.util.HashSet;
import java.util.Set;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.init.Blocks;
import net.minecraft.world.ChunkPosition;
import net.minecraft.world.chunk.Chunk;

/** Server-thread walkability observation. Does not move the actor or request any chunks. */
final class PathProbe {
    // Whitelist simple, static shapes only. Calling arbitrary collision hooks with a World can
    // synchronously provide neighbouring chunks, mutate shared bounds, or create tile entities.
    private static final Set<String> FULL = names(
            "stone grass dirt cobblestone planks bedrock sand gravel gold_ore iron_ore coal_ore log log2 "
            + "sponge glass stained_glass lapis_ore lapis_block sandstone wool gold_block iron_block "
            + "double_stone_slab double_wooden_slab brick_block bookshelf mossy_cobblestone obsidian "
            + "diamond_ore diamond_block crafting_table redstone_ore lit_redstone_ore snow ice packed_ice "
            + "clay pumpkin lit_pumpkin netherrack glowstone stonebrick melon_block nether_brick end_stone "
            + "emerald_ore emerald_block redstone_block quartz_ore quartz_block stained_hardened_clay "
            + "hardened_clay coal_block hay_block");
    private static final Set<String> OPEN = names(
            "air torch unlit_redstone_torch redstone_torch redstone_wire yellow_flower red_flower tallgrass "
            + "sapling brown_mushroom red_mushroom deadbush");
    private final WalkSearch search;

    PathProbe(ForgeContext ctx, JsonObject request) {
        search = new WalkSearch((x, y, z) -> read(ctx, x, y, z), request);
    }

    private static Set<String> names(String list) {
        Set<String> keys = new HashSet<>();
        for (String key : list.split(" ")) keys.add("minecraft:" + key);
        return keys;
    }

    private static WalkSearch.Cell read(ForgeContext ctx, int x, int y, int z) {
        if (y < 0 || y >= 256) throw new Problem("OUT_OF_BOUNDS", "Outside world height", x, y, z);
        ctx.requireLoaded(x, y, z);
        try {
            ctx.charge(1);
        } catch (Problem p) {
            if (p.xyz == null) p.details.add("xyz", mtb.core.Json.arr(x, y, z));
            throw p;
        }
        // No scheduling point between the loaded check and the same-thread chunk lookup.
        Chunk chunk = ctx.world.getChunkFromChunkCoords(x >> 4, z >> 4);
        if (!chunk.isChunkLoaded || chunk.xPosition != (x >> 4) || chunk.zPosition != (z >> 4)) {
            throw new Problem("CHUNK_UNLOADED", "Incomplete path region", x, y, z);
        }
        Block block = chunk.getBlock(x & 15, y, z & 15);
        String key = WorldOps.key(block);
        int meta = chunk.getBlockMetadata(x & 15, y, z & 15);
        boolean tile = !chunk.chunkTileEntityMap.isEmpty()
                && chunk.chunkTileEntityMap.containsKey(new ChunkPosition(x & 15, y, z & 15));
        if (!tile && key != null && meta >= 0 && meta <= 15) {
            if (OPEN.contains(key) && (block != Blocks.air || meta == 0)) {
                return new WalkSearch.Cell(key, meta, false);
            }
            if (FULL.contains(key) && block.getMaterial().blocksMovement()
                    && block.getBlockBoundsMinX() == 0 && block.getBlockBoundsMaxX() == 1
                    && block.getBlockBoundsMinY() == 0 && block.getBlockBoundsMaxY() == 1
                    && block.getBlockBoundsMinZ() == 0 && block.getBlockBoundsMaxZ() == 1) {
                return new WalkSearch.Cell(key, meta, true);
            }
        }
        Problem p = new Problem("UNSUPPORTED_TERRAIN", "No safe full-cube or open-cell classification", x, y, z);
        p.details.addProperty("block", key);
        p.details.addProperty("meta", meta);
        p.details.addProperty("tile", tile);
        throw p;
    }

    JsonObject advance(ForgeContext ctx) {
        JsonObject result = search.advance(ctx.tick, 128, System.nanoTime() + 2_000_000L);
        if (result == null) ctx.progress(search.progress());
        return result;
    }
}
