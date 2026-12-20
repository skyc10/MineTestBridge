package mtb.forge;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import net.minecraft.block.Block;
import net.minecraft.init.Blocks;
import net.minecraft.world.ChunkPosition;
import net.minecraft.world.chunk.Chunk;
import mtb.blueprint.Placement;
import mtb.blueprint.VoxelPlan;
import mtb.core.Problem;

/** Registry identities are resolved only on the server thread. Compact codes never leave this task. */
final class BlueprintPalette {
    static final int AIR = 0, PRESERVE = -1, UNLOADED = -2;
    private static final Set<String> SYMMETRIC = new HashSet<>(Arrays.asList(
            "air", "stone", "cobblestone", "stonebrick", "brick_block", "dirt", "grass", "planks", "glass",
            "stained_glass", "wool", "hardened_clay", "stained_hardened_clay", "clay", "obsidian",
            "iron_block", "gold_block", "diamond_block", "emerald_block", "redstone_block", "lapis_block",
            "glowstone", "coal_block", "sandstone", "bedrock", "netherrack", "nether_brick", "end_stone"));
    private static final Set<String> FACING = new HashSet<>(Arrays.asList(
            "chest", "trapped_chest", "furnace", "lit_furnace", "ladder", "wall_sign"));

    private final Map<Block, Integer> identities = new IdentityHashMap<>();
    private final List<String> names = new ArrayList<>();

    BlueprintPalette() { code(Blocks.air, 0, false); }

    private int code(Block block, int meta, boolean tile) {
        Integer id = identities.get(block);
        if (id == null) {
            String name = Block.blockRegistry.getNameForObject(block);
            if (name == null) throw new Problem("UNKNOWN_BLOCK", "Observed unregistered block");
            id = names.size();
            identities.put(block, id);
            names.add(name);
        }
        return (id << 5) | (meta << 1) | (tile ? 1 : 0);
    }

    String display(int state) {
        if (state == PRESERVE) return "PRESERVE";
        if (state == UNLOADED) return "UNLOADED";
        return names.get(state >>> 5) + "@" + ((state >>> 1) & 15) + ((state & 1) == 1 ? "+tile" : "");
    }

    int read(ForgeContext ctx, int x, int y, int z) {
        if (!ctx.world.blockExists(x, y, z)) return UNLOADED;
        Chunk chunk = ctx.world.getChunkFromBlockCoords(x, z);
        // World#getTileEntity may create a tile and getTileEntityUnsafe may remove one.
        // Read the map without either side effect, including invalid references as occupied.
        int meta = chunk.getBlockMetadata(x & 15, y, z & 15);
        if (meta < 0 || meta > 15) throw new Problem("UNSUPPORTED", "Extended metadata", x, y, z);
        boolean tile = !chunk.chunkTileEntityMap.isEmpty()
                && chunk.chunkTileEntityMap.containsKey(new ChunkPosition(x & 15, y, z & 15));
        return code(chunk.getBlock(x & 15, y, z & 15), meta, tile);
    }

    final class Resolved {
        final Block[] blocks;
        final int[] metas;
        final int[] states;
        int air;

        Resolved(ForgeContext ctx, Placement placement, boolean build) {
            VoxelPlan plan = placement.plan;
            blocks = new Block[plan.materials()];
            metas = new int[blocks.length];
            states = new int[blocks.length];
            for (int i = 0; i < blocks.length; i++) {
                String name = plan.key(i);
                Block block = Block.getBlockFromName(name);
                if (block == null || !name.equals(Block.blockRegistry.getNameForObject(block))) {
                    throw new Problem("UNKNOWN_BLOCK", "Unresolved block " + name);
                }
                int meta = transformedMeta(name, plan.meta(i), placement);
                boolean tile = block.hasTileEntity(meta);
                if (block == Blocks.air) {
                    if (meta != 0) throw new Problem("INVALID_BLUEPRINT", "Expected air metadata 0");
                    air += plan.count(i);
                } else if (build && (!ctx.writable(name) || tile)) {
                    throw new Problem("PERMISSION_DENIED", "Native blueprint writes disabled for " + name);
                }
                blocks[i] = block;
                metas[i] = meta;
                states[i] = code(block, meta, tile);
            }
        }
    }

    private static int transformedMeta(String name, int meta, Placement p) {
        if (p.rotation == 0 && "none".equals(p.mirror)) return meta;
        if (name.startsWith("minecraft:")) {
            String block = name.substring("minecraft:".length());
            if (SYMMETRIC.contains(block)) return meta;
            boolean swap = p.rotation == 90 || p.rotation == 270;
            if ("quartz_block".equals(block) && meta <= 4) return swap && meta >= 3 ? 7 - meta : meta;
            if ("log".equals(block) || "log2".equals(block) || "hay_block".equals(block)) {
                int axis = meta & 12;
                return swap && (axis == 4 || axis == 8) ? meta ^ 12 : meta;
            }
            if (FACING.contains(block) && meta >= 2 && meta <= 5) {
                int[] clockwise = {2, 5, 3, 4}; // north, east, south, west
                int direction = meta == 2 ? 0 : meta == 5 ? 1 : meta == 3 ? 2 : 3;
                if ("x".equals(p.mirror)) direction = 4 - direction;
                if ("z".equals(p.mirror)) direction = 6 - direction;
                return clockwise[(direction + p.rotation / 90) % 4];
            }
        }
        throw new Problem("UNSUPPORTED", "No metadata transform for " + name + "@" + meta);
    }
}
