package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.init.Blocks;
import net.minecraft.inventory.Container;
import net.minecraft.inventory.Slot;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.server.MinecraftServer;
import net.minecraft.tileentity.TileEntity;
import net.minecraft.tileentity.TileEntityChest;
import net.minecraft.util.AxisAlignedBB;
import net.minecraft.util.MathHelper;
import net.minecraft.util.MovingObjectPosition;
import net.minecraft.util.Vec3;
import net.minecraft.world.ChunkCoordIntPair;
import net.minecraft.world.ChunkPosition;
import net.minecraft.world.chunk.Chunk;
import net.minecraftforge.common.util.ForgeDirection;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;
import static mtb.core.Json.pos;

/** All geometry checks and native block interactions run on the server thread. */
final class ActorWorld {
    private Dig dig;

    static JsonArray xyz(EntityPlayerMP p) {
        return arr(MathHelper.floor_double(p.posX), MathHelper.floor_double(p.posY),
                MathHelper.floor_double(p.posZ));
    }

    static Problem at(String code, String message, int[] a) {
        return new Problem(code, message, a[0], a[1], a[2]);
    }

    static void permitted(ForgeContext ctx, String key) {
        if (key == null || !ctx.writable(key)) throw new Problem("PERMISSION_DENIED", "Disallowed " + key);
    }

    static void protectedAt(ForgeContext ctx, EntityPlayerMP p, int x, int y, int z) {
        ctx.requireLoaded(x,y,z);
        if (MinecraftServer.getServer().isBlockProtected(ctx.world, x, y, z, p)) {
            throw new Problem("PERMISSION_DENIED", "Spawn protection", x,y,z);
        }
    }

    static void ensureSpace(ForgeContext ctx, EntityPlayerMP p, double px, double py, double pz) {
        int x = MathHelper.floor_double(px), y = MathHelper.floor_double(py), z = MathHelper.floor_double(pz);
        if (!Double.isFinite(px) || !Double.isFinite(py) || !Double.isFinite(pz)) {
            throw new Problem("INVALID_POSITION", "Non-finite player position");
        }
        double half = p.width * .5;
        AxisAlignedBB box = AxisAlignedBB.getBoundingBox(px - half, py, pz - half, px + half, py + p.height, pz + half);
        int lowX = MathHelper.floor_double(box.minX), highX = MathHelper.floor_double(box.maxX);
        int lowZ = MathHelper.floor_double(box.minZ), highZ = MathHelper.floor_double(box.maxZ);
        int top = MathHelper.floor_double(box.maxY - 1e-6);
        for (int bx : new int[]{lowX, highX}) {
            for (int bz : new int[]{lowZ, highZ}) {
                ctx.requireLoaded(bx, y, bz);
                ctx.requireLoaded(bx, top, bz);
            }
        }
        if (!ctx.world.getCollidingBoundingBoxes(p, box).isEmpty()) {
            throw new Problem("COLLISION", "Destination occupied", x, y, z);
        }
    }

    private static void stand(ForgeContext ctx, ActorOps.Member member, int x, int y, int z, boolean teleport) {
        EntityPlayerMP p = teleport ? member.online() : member.located();
        ctx.check(x,y,z);
        ctx.check(x,y+1,z);
        if (teleport) ctx.load(x, y, z);
        ensureSpace(ctx,p,x+.5,y,z+.5);
        if (teleport) {
            p.setPositionAndRotation(x + .5, y, z + .5, p.rotationYaw, p.rotationPitch);
            member.positioned = true;
        } else {
            double dx = x + .5 - p.posX, dz = z + .5 - p.posZ;
            if (Math.abs(Math.abs(dx) + Math.abs(dz) - 1) > .00001 || Math.abs(y - p.posY) > .00001) {
                throw new Problem("INVALID_ARGUMENT", "player.move takes one horizontal step");
            }
            ctx.requireLoaded(MathHelper.floor_double(p.posX), y, MathHelper.floor_double(p.posZ));
            p.moveEntity(dx, 0, dz);
            if (Math.abs(p.posX - x - .5) > .00001 || Math.abs(p.posZ - z - .5) > .00001
                    || Math.abs(p.posY - y) > .00001) {
                throw new Problem("COLLISION", "Movement stopped short", x, y, z);
            }
        }
    }

    JsonObject move(ForgeContext ctx, JsonObject step, ActorOps.Member member, boolean teleport) {
        int[] a = pos(step, "at");
        ctx.charge(2);
        stand(ctx, member, a[0], a[1], a[2], teleport);
        return obj("xyz", xyz(member.entity), "method", teleport ? "setPositionAndRotation" : "moveEntity");
    }

    /** Aim through the actual collision trace, accepting a face only if that face was hit first. */
    private static MovingObjectPosition aim(ForgeContext ctx, EntityPlayerMP p, int[] a, int face) {
        if (face < -1 || face > 5) throw at("INVALID_FACE", "Face must be 0..5", a);
        protectedAt(ctx, p, a[0], a[1], a[2]);
        ForgeDirection d = ForgeDirection.getOrientation(face);
        double tx = a[0] + .5 + d.offsetX * .499;
        double ty = a[1] + .5 + d.offsetY * .499;
        double tz = a[2] + .5 + d.offsetZ * .499;
        if (face >= 0 && ctx.world.getBlock(a[0],a[1],a[2]) == Blocks.chest) {
            // A chest's hit box is inset from its block boundaries.
            tx = a[0] + .5 + d.offsetX * .436;
            ty = a[1] + .4375 + d.offsetY * .436;
            tz = a[2] + .5 + d.offsetZ * .436;
        }
        double dx = tx - p.posX, dy = ty - p.posY - p.getEyeHeight(), dz = tz - p.posZ;
        double reach = p.theItemInWorldManager.getBlockReachDistance();
        if (!(reach > 0) || !Double.isFinite(reach) || !Double.isFinite(dx + dy + dz)
                || dx * dx + dy * dy + dz * dz > reach * reach) {
            throw at("OUT_OF_REACH", "Beyond server block reach", a);
        }
        int px = MathHelper.floor_double(p.posX), pz = MathHelper.floor_double(p.posZ);
        int py = MathHelper.floor_double(p.posY + p.getEyeHeight());
        // Vanilla reach < one chunk. Check every crossed chunk before rayTraceBlocks can load it.
        for (int x = Math.min(px, a[0]); x <= Math.max(px, a[0]); x = (x | 15) + 1) {
            for (int z = Math.min(pz, a[2]); z <= Math.max(pz, a[2]); z = (z | 15) + 1) {
                ctx.requireLoaded(x, py, z);
            }
        }
        ctx.requireLoaded(px, py, pz);
        float yaw = (float)Math.toDegrees(Math.atan2(-dx, dz));
        float pitch = (float)-Math.toDegrees(Math.atan2(dy, Math.sqrt(dx * dx + dz * dz)));
        p.setPositionAndRotation(p.posX, p.posY, p.posZ, yaw, pitch);
        MovingObjectPosition hit = ctx.world.rayTraceBlocks(
                Vec3.createVectorHelper(p.posX, p.posY + p.getEyeHeight(), p.posZ),
                Vec3.createVectorHelper(tx, ty, tz));
        if (hit == null || hit.blockX != a[0] || hit.blockY != a[1] || hit.blockZ != a[2]
                || (face >= 0 && hit.sideHit != face)) {
            String message = hit == null ? "Ray missed the block" : "First hit "
                    + hit.blockX + "," + hit.blockY + "," + hit.blockZ + " face " + hit.sideHit;
            Problem blocked = at("NO_LINE_OF_SIGHT", message, a);
            if (face >= 0) blocked.details.addProperty("requestedFace", face);
            if (hit != null) {
                blocked.details.add("obstruction", obj("xyz", new int[]{hit.blockX,hit.blockY,hit.blockZ},
                        "face", hit.sideHit));
            }
            throw blocked;
        }
        return hit;
    }

    private static void checkHeld(ForgeContext ctx, EntityPlayerMP p) {
        ItemStack held = p.getHeldItem();
        if (held != null) permitted(ctx, ActorInventory.key(held));
    }

    static JsonObject activate(ForgeContext ctx, EntityPlayerMP p, int[] a, int face, JsonArray events) {
        return activate(ctx, p, a, face, events, false);
    }

    private static JsonObject activate(ForgeContext ctx, EntityPlayerMP p, int[] a, int face, JsonArray events,
            boolean deny) {
        int x = a[0], y = a[1], z = a[2];
        ctx.requireLoaded(x,y,z);
        permitted(ctx, blockKey(ctx, x, y, z));
        if (ctx.world.getBlock(x, y, z) == Blocks.chest) {
            single(ctx, a);
            chest(ctx, a);
        }
        checkHeld(ctx, p);
        MovingObjectPosition hit = aim(ctx, p, a, face);
        ForgeDirection side = ForgeDirection.getOrientation(hit.sideHit);
        int ax = x + side.offsetX, ay = y + side.offsetY, az = z + side.offsetZ;
        if (p.getHeldItem() != null) {
            protectedAt(ctx, p, ax, ay, az);
            if (ctx.world.getBlock(ax, ay, az) != Blocks.air) permitted(ctx, blockKey(ctx, ax, ay, az));
            if (p.getHeldItem().getItem() == Item.getItemFromBlock(Blocks.chest)) {
                // Vanilla chest placement rewrites its partner's metadata when joining a double chest.
                boolean replaces = ctx.world.getBlock(x,y,z).isReplaceable(ctx.world,x,y,z);
                single(ctx, replaces ? a : new int[]{ax,ay,az});
            }
        }
        boolean handled, injected;
        try (ActorEvents.Scope scope = new ActorEvents.Scope(ctx, p, events, a, hit.sideHit, false, true)) {
            if (deny) scope.denyAt = a;
            handled = p.theItemInWorldManager.activateBlockOrUseItem(p, ctx.world, p.getHeldItem(),
                    x, y, z, hit.sideHit, (float)(hit.hitVec.xCoord - x), (float)(hit.hitVec.yCoord - y),
                    (float)(hit.hitVec.zCoord - z));
            // Match NetHandlerPlayServer after native item consumption. Never decrement on our own.
            if (p.getHeldItem() != null && p.getHeldItem().stackSize == 0) {
                p.inventory.mainInventory[p.inventory.currentItem] = null;
            }
            scope.check();
            injected = scope.cancelledByFixture();
        }
        return obj("xyz", a, "face", hit.sideHit, "handled", handled, "injected", injected, "yaw", p.rotationYaw,
                "pitch", p.rotationPitch, "events", events, "method", "ItemInWorldManager.activateBlockOrUseItem");
    }

    private static String blockKey(ForgeContext ctx, int x, int y, int z) {
        return Block.blockRegistry.getNameForObject(ctx.world.getBlock(x, y, z));
    }

    // Reading the provider's loaded index cannot generate a chunk or remove an unload request.
    private static Chunk resident(ForgeContext ctx, int x, int y, int z) {
        ctx.requireLoaded(x,y,z);
        long packed = ChunkCoordIntPair.chunkXZ2Int(x >> 4, z >> 4);
        Chunk chunk = (Chunk)ctx.world.theChunkProviderServer.loadedChunkHashMap.getValueByKey(packed);
        if (chunk == null || !chunk.isChunkLoaded || chunk.worldObj != ctx.world
                || chunk.xPosition != (x >> 4) || chunk.zPosition != (z >> 4)) {
            throw new Problem("CHUNK_UNLOADED", "No resident chunk for observation", x,y,z);
        }
        return chunk;
    }

    static void single(ForgeContext ctx, int[] a) {
        int x = a[0], y = a[1], z = a[2];
        ctx.requireLoaded(x, y + 1, z);
        for (int i = 2; i < 6; i++) {
            ForgeDirection d = ForgeDirection.getOrientation(i);
            int nx = x + d.offsetX, nz = z + d.offsetZ;
            if (resident(ctx,nx,y,nz).getBlock(nx & 15,y,nz & 15) == Blocks.chest) {
                throw at("DOUBLE_CHEST", "Only standalone single chests are supported", a);
            }
        }
    }

    static TileEntityChest chest(ForgeContext ctx, int[] a) {
        Chunk chunk = resident(ctx,a[0],a[1],a[2]);
        // World.getTileEntity can create a missing tile. A read must never repair its own evidence.
        TileEntity tile = chunk.chunkTileEntityMap.get(new ChunkPosition(a[0] & 15,a[1],a[2] & 15));
        if (chunk.getBlock(a[0] & 15,a[1],a[2] & 15) != Blocks.chest
                || !(tile instanceof TileEntityChest)) {
            throw at("MISSING_BOX", "Expected minecraft:chest and its tile", a);
        }
        TileEntityChest box = (TileEntityChest)tile;
        if (box.isInvalid() || box.getWorldObj() != ctx.world || box.xCoord != a[0]
                || box.yCoord != a[1] || box.zCoord != a[2]) {
            throw at("MISSING_BOX", "Invalid or misplaced chest tile", a);
        }
        return box;
    }

    private static void requireEmpty(ForgeContext ctx, int x, int y, int z) {
        if (ctx.world.getBlock(x, y, z) != Blocks.air || WorldOps.tile(ctx.world, x, y, z) != null) {
            throw new Problem("OCCUPIED", "Fixture requires an empty position", x, y, z);
        }
        if (!ctx.world.checkNoEntityCollision(AxisAlignedBB.getBoundingBox(x,y,z,x+1,y+1,z+1))) {
            throw new Problem("COLLISION", "Fixture conflicts with an entity", x, y, z);
        }
    }

    private static void put(ForgeContext ctx, Block block, int x, int y, int z) {
        requireEmpty(ctx, x, y, z);
        if (!ctx.world.setBlock(x, y, z, block, 0, 3) || ctx.world.getBlock(x, y, z) != block) {
            throw new Problem("PLACEMENT_FAILED", "Fixture block rejected", x, y, z);
        }
    }

    JsonObject box(ForgeContext ctx, JsonObject step, ActorOps.Member member, JsonObject evidence) {
        EntityPlayerMP p = member.online();
        int[] a = pos(step, "at");
        int x = a[0], y = a[1], z = a[2];
        ItemStack supplied = ActorInventory.supply(ctx, step);
        boolean byPlayer = step.has("byPlayer") && step.get("byPlayer").getAsBoolean();
        permitted(ctx, "minecraft:chest");
        if (byPlayer) permitted(ctx, "minecraft:stone");
        if (ActorInventory.slots(p.inventory).size() != 0 || p.inventory.getItemStack() != null) {
            throw at("OCCUPIED", "Fixture requires an empty actor inventory", a);
        }
        ctx.charge(byPlayer ? 10 : 8);
        // Validate the full box, lid, adjacent cells and actor stance before acquiring any lease.
        ctx.check(x,y+1,z);
        ctx.check(x,y+1,z+2);
        if (byPlayer) {
            ctx.check(x,y-1,z);
            ctx.check(x,y-1,z+2);
        }
        for (int i = 2; i < 6; i++) {
            ForgeDirection d = ForgeDirection.getOrientation(i);
            ctx.check(x + d.offsetX, y, z + d.offsetZ);
        }
        ctx.load(x,y,z);
        for (int i = 2; i < 6; i++) {
            ForgeDirection d = ForgeDirection.getOrientation(i);
            int nx = x + d.offsetX, nz = z + d.offsetZ;
            if ((nx >> 4) != (x >> 4) || (nz >> 4) != (z >> 4)) ctx.load(nx, y, nz);
        }
        if ((z >> 4) != ((z + 2) >> 4)) ctx.load(x, y, z + 2);
        protectedAt(ctx, p, x,y,z);
        single(ctx, a);
        requireEmpty(ctx, x,y,z);
        requireEmpty(ctx, x,y+1,z);
        int consumed = 0;
        if (byPlayer) {
            protectedAt(ctx, p, x,y-1,z);
            protectedAt(ctx, p, x,y-1,z+2);
            requireEmpty(ctx, x,y-1,z);
            requireEmpty(ctx, x,y-1,z+2);
        }
        stand(ctx, member, x, y, z + 2, true);
        p.setSneaking(false);
        JsonObject result = obj("xyz", a, "box", step.get("id").getAsString() + ".box",
                "placedBy", byPlayer ? "player" : "fixture");
        if (byPlayer) {
            // The two scaffolds and the chest item are fixture setup. Only the player places the chest.
            put(ctx, Blocks.stone, x, y - 1, z);
            put(ctx, Blocks.stone, x, y - 1, z + 2);
            result.add("supports", arr(new int[]{x,y-1,z}, new int[]{x,y-1,z+2}));
            p.inventory.currentItem = 0;
            p.inventory.setInventorySlotContents(0, new ItemStack(Blocks.chest));
            int before = p.getHeldItem().stackSize;
            JsonArray events = new JsonArray();
            evidence.add("events", events);
            JsonObject interaction = activate(ctx, p, new int[]{x,y-1,z}, 1, events);
            result.add("interaction", interaction);
            consumed = before - (p.getHeldItem() == null ? 0 : p.getHeldItem().stackSize);
            if (!interaction.get("handled").getAsBoolean() || consumed != 1 || p.getHeldItem() != null) {
                throw at("PLACEMENT_FAILED", "Chest not consumed by player interaction", a);
            }
        } else {
            put(ctx, Blocks.chest, x, y, z);
        }
        TileEntityChest box = chest(ctx, a);
        if (ActorInventory.slots(box).size() != 0) throw at("OCCUPIED", "Expected empty chest", a);
        result.addProperty("consumed", consumed);
        result.addProperty("block", blockKey(ctx, x, y, z));
        result.addProperty("meta", ctx.world.getBlockMetadata(x, y, z));
        if (p.inventory.getStackInSlot(0) != null || p.inventory.getItemStack() != null) {
            throw at("OCCUPIED", "Placement left an item in the supply slot or on the cursor", a);
        }
        p.inventory.setInventorySlotContents(0, supplied);
        result.add("supplied", ActorInventory.stack(p.inventory.getStackInSlot(0)));
        return result;
    }

    JsonObject interact(ForgeContext ctx, JsonObject step, ActorOps.Member member, JsonObject evidence,
            boolean deny) {
        EntityPlayerMP p = member.located();
        ctx.charge(p.getHeldItem() == null ? 1 : 2);
        int[] a = pos(step, "at");
        int face = step.has("face") ? step.get("face").getAsInt() : -1;
        JsonArray events = new JsonArray();
        evidence.add("events", events);
        try {
            JsonObject result = activate(ctx, p, a, face, events, deny);
            result.addProperty("block", blockKey(ctx, a[0],a[1],a[2]));
            result.addProperty("meta", ctx.world.getBlockMetadata(a[0],a[1],a[2]));
            Container window = p.openContainer;
            if (window != p.inventoryContainer) {
                JsonArray slots = new JsonArray();
                for (int i = 0; i < Math.min(256, window.inventorySlots.size()); i++) {
                    Slot slot = window.getSlot(i);
                    slots.add(obj("slot", i, "stack", ActorInventory.stack(slot.getStack())));
                }
                result.add("container", obj("side", "server", "window", window.windowId,
                        "size", window.inventorySlots.size(), "slots", slots));
            }
            return result;
        } finally {
            member.closeWindow();
        }
    }

    private static final class Dig {
        final EntityPlayerMP player;
        final int[] a;
        final String key;
        final int meta;
        final TileEntity tile;
        final JsonArray events = new JsonArray();
        long lastTick;
        int ticks = 1;

        Dig(EntityPlayerMP p, int[] a, String key, int meta, TileEntity tile, long tick) {
            player = p;
            this.a = a;
            this.key = key;
            this.meta = meta;
            this.tile = tile;
            lastTick = tick;
        }
    }

    boolean mining() { return dig != null; }

    void cancelMining() {
        if (dig == null) return;
        dig.player.theItemInWorldManager.cancelDestroyingBlock(dig.a[0], dig.a[1], dig.a[2]);
        dig = null;
    }

    JsonObject mine(ForgeContext ctx, JsonObject step, ActorOps.Member member, JsonObject evidence) {
        EntityPlayerMP p = member.located();
        int[] a = pos(step, "at");
        int x = a[0], y = a[1], z = a[2];
        int face = step.has("face") ? step.get("face").getAsInt() : -1;
        ctx.requireLoaded(x,y,z);
        String key = blockKey(ctx,x,y,z);
        permitted(ctx, key);
        int meta = ctx.world.getBlockMetadata(x,y,z);
        TileEntity tile = WorldOps.tile(ctx.world,x,y,z);
        if (ctx.world.getBlock(x,y,z) == Blocks.chest) {
            single(ctx,a);
            chest(ctx,a);
        }
        checkHeld(ctx, p);
        MovingObjectPosition hit = aim(ctx, p, a, face);
        float speed = ctx.world.getBlock(x,y,z).getPlayerRelativeBlockHardness(p,ctx.world,x,y,z);
        if (!(speed > 0)) throw at("UNBREAKABLE", key, a);
        boolean first = dig == null;
        if (first) {
            ctx.charge(2);
            // Vanilla onBlockClicked also calls extinguishFire on the block touching this face.
            ForgeDirection d = ForgeDirection.getOrientation(hit.sideHit);
            int ax = x + d.offsetX, ay = y + d.offsetY, az = z + d.offsetZ;
            ctx.requireLoaded(ax,ay,az);
            if (ctx.world.getBlock(ax,ay,az) == Blocks.fire) {
                throw new Problem("PERMISSION_DENIED", "Refusing adjacent fire removal", ax,ay,az);
            }
            dig = new Dig(p, a, key, meta, tile, ctx.tick);
            evidence.add("events", dig.events);
        } else if (p != dig.player || !key.equals(dig.key) || meta != dig.meta || tile != dig.tile) {
            throw at("BLOCK_CHANGED", "Target changed while mining", a);
        } else if (ctx.tick == dig.lastTick) {
            return null;
        }
        try (ActorEvents.Scope scope = new ActorEvents.Scope(ctx, p, dig.events, a, hit.sideHit, true, first)) {
            if (first) {
                p.theItemInWorldManager.onBlockClicked(x,y,z,hit.sideHit);
            } else {
                dig.lastTick = ctx.tick;
                ++dig.ticks;
                p.theItemInWorldManager.updateBlockRemoving();
                if (speed * dig.ticks >= 1F) {
                    p.theItemInWorldManager.uncheckedTryHarvestBlock(x,y,z);
                }
            }
            scope.check();
        }
        String after = blockKey(ctx,x,y,z);
        if (key.equals(after)) {
            if (speed * dig.ticks >= 1F) throw at("BREAK_REFUSED", key, a);
            return null;
        }
        JsonObject result = obj("xyz", a, "face", hit.sideHit, "blockBefore", key, "blockAfter", after,
                "ticks", dig.ticks, "events", dig.events, "method", "ItemInWorldManager.onBlockClicked");
        dig = null;
        return result;
    }
}
