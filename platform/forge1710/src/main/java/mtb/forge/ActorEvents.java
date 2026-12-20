package mtb.forge;

import com.google.gson.JsonArray;
import cpw.mods.fml.common.eventhandler.Event;
import cpw.mods.fml.common.eventhandler.EventPriority;
import cpw.mods.fml.common.eventhandler.SubscribeEvent;
import mtb.core.Problem;
import net.minecraft.block.Block;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.init.Blocks;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.World;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.common.util.BlockSnapshot;
import net.minecraftforge.event.entity.player.PlayerInteractEvent;
import net.minecraftforge.event.world.BlockEvent;

import static mtb.core.Json.obj;

/** Synchronous evidence for the current actor only, never a global permission change. */
public final class ActorEvents {
    private static final ActorEvents LISTENER = new ActorEvents();
    private static final ThreadLocal<Scope> CURRENT = new ThreadLocal<>();
    private static boolean installed;

    private ActorEvents() {}

    public static synchronized void install() {
        if (!installed) {
            MinecraftForge.EVENT_BUS.register(LISTENER);
            installed = true;
        }
    }

    static final class Scope implements AutoCloseable {
        final ForgeContext ctx;
        final EntityPlayerMP player;
        final JsonArray log;
        private final int[] target;
        private final int face;
        private final boolean mining, expectClick;
        int[] denyAt;
        private PlayerInteractEvent click, injected;
        private boolean observed, blockEvent;
        private Problem denied;

        Scope(ForgeContext ctx, EntityPlayerMP player, JsonArray log, int[] target, int face,
                boolean mining, boolean expectClick) {
            if (!installed || CURRENT.get() != null) {
                throw new Problem("MISSING_HOOK", "Actor event hook unavailable or reentrant");
            }
            this.ctx = ctx;
            this.player = player;
            this.log = log;
            this.target = target;
            this.face = face;
            this.mining = mining;
            this.expectClick = expectClick;
            CURRENT.set(this);
        }

        void check() {
            if (denied != null) throw denied;
            if (expectClick && click == null) {
                throw ActorWorld.at("MISSING_HOOK", "Expected Forge interaction was not observed", target);
            }
            if (denyAt != null && !cancelledByFixture()) {
                throw ActorWorld.at("FAULT_NOT_INJECTED", "Matching Forge cancellation not observed", denyAt);
            }
        }

        boolean cancelledByFixture() {
            return injected != null && observed && injected.isCanceled();
        }

        @Override public void close() {
            CURRENT.remove();
        }

        boolean matches(World world, int x, int y, int z) {
            return world == ctx.world && x == target[0] && y == target[1] && z == target[2];
        }

        void reject(Problem failure, Event event) {
            if (denied == null) denied = failure;
            event.setCanceled(true);
        }

        void validate(int x, int y, int z, Block block) {
            ctx.requireLoaded(x, y, z);
            String key = block == null ? null : Block.blockRegistry.getNameForObject(block);
            if (key == null || !ctx.writable(key)
                    || MinecraftServer.getServer().isBlockProtected(ctx.world, x, y, z, player)) {
                throw new Problem("PERMISSION_DENIED", "Protected or disallowed " + key, x, y, z);
            }
        }

        void placement(BlockSnapshot snapshot) {
            int x = snapshot.x, y = snapshot.y, z = snapshot.z;
            if (snapshot.world != ctx.world || snapshot.dimId != ctx.world.provider.dimensionId) {
                throw new Problem("PERMISSION_DENIED", "Placement outside the task world", x,y,z);
            }
            // BlockSnapshot.getCurrentBlock() can load a chunk. Validate the location first.
            ctx.requireLoaded(x,y,z);
            Block old = snapshot.getReplacedBlock();
            if (old != Blocks.air) {
                validate(x,y,z,old);
                if (old.hasTileEntity(snapshot.meta)) {
                    throw new Problem("PERMISSION_DENIED", "Refusing to replace a tile", x,y,z);
                }
            }
            validate(x,y,z,snapshot.getCurrentBlock());
        }

        void record(BlockEvent event, String type) {
            log.add(obj("event", type, "xyz", new int[]{event.x,event.y,event.z}, "tick", ctx.tick,
                    "cancelled", event.isCanceled()));
            if (event.isCanceled() && denied == null) {
                denied = new Problem("EVENT_CANCELLED", type, event.x, event.y, event.z);
            }
        }
    }

    @SubscribeEvent(priority = EventPriority.HIGHEST, receiveCanceled = true)
    public void inject(PlayerInteractEvent event) {
        Scope s = CURRENT.get();
        if (s == null || s.player != event.entityPlayer) return;
        PlayerInteractEvent.Action expected = s.mining ? PlayerInteractEvent.Action.LEFT_CLICK_BLOCK
                : PlayerInteractEvent.Action.RIGHT_CLICK_BLOCK;
        if (!s.expectClick || s.click != null || event.action != expected || event.face != s.face
                || !s.matches(event.world,event.x,event.y,event.z)) {
            s.reject(new Problem("PERMISSION_DENIED", "Unexpected nested or redirected interaction",
                    event.x,event.y,event.z), event);
            return;
        }
        s.click = event;
        if (s.denyAt == null || event.isCanceled()) return;
        s.injected = event;
        event.setCanceled(true);
    }

    @SubscribeEvent(priority = EventPriority.LOWEST, receiveCanceled = true)
    public void interact(PlayerInteractEvent event) {
        Scope s = CURRENT.get();
        if (s == null || s.player != event.entityPlayer) return;
        s.log.add(obj("event", event.action.name(), "xyz", new int[]{event.x,event.y,event.z},
                "tick", s.ctx.tick, "face", event.face, "cancelled", event.isCanceled(), "injected", s.injected == event,
                "useBlock", event.useBlock.name(), "useItem", event.useItem.name()));
        if (s.injected == event) {
            s.observed = event.isCanceled();
            if (!s.observed) event.setCanceled(true);
            return;
        }
        if (s.denied != null) {
            event.setCanceled(true);
            return;
        }
        if (event.isCanceled() || event.useBlock == Event.Result.DENY || event.useItem == Event.Result.DENY) {
            // A restricted action may neither fall back to placing the held item nor progress to mining.
            // Keep the original mod decision in the log, distinct from MTB's conservative stop.
            s.denied = new Problem(event.isCanceled() ? "EVENT_CANCELLED" : "USE_DENIED",
                    event.action + " useBlock=" + event.useBlock
                    + " useItem=" + event.useItem, event.x, event.y, event.z);
            if (!event.isCanceled()) event.setCanceled(true);
        }
    }

    @SubscribeEvent(priority = EventPriority.LOWEST, receiveCanceled = true)
    public void place(BlockEvent.PlaceEvent event) {
        Scope s = CURRENT.get();
        if (s == null || s.player != event.player) return;
        try {
            if (s.mining || s.blockEvent || s.click == null || s.injected != null
                    || event.world != s.ctx.world || s.denied != null) {
                throw new Problem("PERMISSION_DENIED", "Unexpected placement", event.x,event.y,event.z);
            }
            s.blockEvent = true;
            if (event instanceof BlockEvent.MultiPlaceEvent) {
                s.ctx.charge(((BlockEvent.MultiPlaceEvent)event).getReplacedBlockSnapshots().size() - 1);
                for (BlockSnapshot snapshot : ((BlockEvent.MultiPlaceEvent)event).getReplacedBlockSnapshots()) {
                    s.placement(snapshot);
                }
            } else {
                s.placement(event.blockSnapshot);
            }
        } catch (Problem denied) {
            s.reject(denied, event); // Forge restores the placement's captured block snapshots.
        }
        s.record(event, "PLACE");
    }

    @SubscribeEvent(priority = EventPriority.LOWEST, receiveCanceled = true)
    public void harvest(BlockEvent.BreakEvent event) {
        Scope s = CURRENT.get();
        if (s == null || s.player != event.getPlayer()) return;
        try {
            if (!s.mining || s.blockEvent || s.denied != null || !s.matches(event.world,event.x,event.y,event.z)) {
                throw new Problem("PERMISSION_DENIED", "Unexpected break target", event.x,event.y,event.z);
            }
            s.blockEvent = true;
            s.validate(event.x, event.y, event.z, event.block);
        } catch (Problem denied) {
            s.reject(denied, event);
        }
        s.record(event, "BREAK");
    }
}
