package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.mojang.authlib.GameProfile;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import mtb.core.Problem;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.nbt.NBTTagList;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.management.ItemInWorldManager;
import net.minecraft.util.MathHelper;
import net.minecraft.world.WorldSettings;
import net.minecraftforge.common.util.FakePlayer;

import static mtb.core.Json.obj;
import static mtb.core.Json.pos;

/** Per-task identities. These are server entities, never logins or client sessions. */
public final class ActorOps {
    private final Map<String, Member> members = new LinkedHashMap<>();
    private final ActorInventory inventory = new ActorInventory();
    private final ActorTeams teams = new ActorTeams();
    private final ActorWorld world = new ActorWorld();
    private String denyStep;
    private JsonObject evidence = new JsonObject();

    static final class Member {
        final String id;
        final String kind;
        final GameProfile profile;
        EntityPlayerMP entity;
        boolean positioned;
        private NBTTagList savedInventory;
        private int selected;
        private float yaw, pitch;
        private double x, y, z;
        private boolean sneaking;

        Member(String id, String kind) {
            if (!"server_actor".equals(kind) && !"fake_player".equals(kind)) {
                throw new Problem("UNSUPPORTED", "Requires real client transport: " + id);
            }
            this.id = id;
            this.kind = kind;
            UUID uuid = UUID.nameUUIDFromBytes(("MineTestBridge/" + kind + "/" + id)
                    .getBytes(StandardCharsets.UTF_8));
            // No user-controlled profile names, no unbounded statistics file names.
            profile = new GameProfile(uuid, "MTB_" + uuid.toString().replace("-", "").substring(0, 12));
        }

        // Reading a declared profile must not call EntityPlayerMP's randomized spawn or stats loader.
        boolean declared() {
            return entity == null && savedInventory == null;
        }

        private void checkIdentity(ForgeContext ctx) {
            MinecraftServer server = MinecraftServer.getServer();
            for (EntityPlayerMP connected : server.getConfigurationManager().playerEntityList) {
                if (profile.getId().equals(connected.getUniqueID())
                        || profile.getName().equalsIgnoreCase(connected.getGameProfile().getName())) {
                    throw new Problem("IDENTITY_IN_USE", "Synthetic identity conflicts with an online player");
                }
            }
            if (server.getConfigurationManager().func_152596_g(profile)) {
                throw new Problem("PRIVILEGED_ACTOR", "Synthetic players must not be operators");
            }
            if (entity != null && (!profile.getId().equals(entity.getUniqueID()) || entity.worldObj != ctx.world
                    || !profile.getName().equals(entity.getGameProfile().getName())
                    || "fake_player".equals(kind) != (entity instanceof FakePlayer)
                    || !(entity.playerNetServerHandler instanceof ActorConnection))) {
                throw new Problem("WRONG_ACTOR", "Unexpected synthetic player or transport");
            }
        }

        private void create(ForgeContext ctx) {
            checkIdentity(ctx);
            MinecraftServer server = MinecraftServer.getServer();
            if ("server_actor".equals(kind)) {
                entity = new EntityPlayerMP(server, ctx.world, profile, new ItemInWorldManager(ctx.world));
            } else {
                entity = new FakePlayer(ctx.world, profile);
            }
            new ActorConnection(server, entity);
            entity.theItemInWorldManager.setGameType(WorldSettings.GameType.SURVIVAL);
            checkIdentity(ctx);
        }

        /** Only a write action may initialize an entity, including a race's two inventory fixtures. */
        void prepare(ForgeContext ctx) {
            if (!ctx.allowed(ctx.actorId)) throw new Problem("PERMISSION_DENIED", ctx.actorId);
            if (declared()) create(ctx);
            else checkIdentity(ctx);
        }

        EntityPlayerMP online() {
            if (declared()) throw new Problem("ACTOR_NOT_CREATED", "No entity for declared actor " + id);
            if (entity == null) throw new Problem("DISCONNECTED", id);
            return entity;
        }

        EntityPlayerMP located() {
            EntityPlayerMP p = online();
            if (!positioned) throw new Problem("UNPOSITIONED", "Use player.teleport first: " + id);
            return p;
        }

        void disconnect() {
            EntityPlayerMP p = online();
            if (p.openContainer != p.inventoryContainer || p.inventory.getItemStack() != null) {
                throw new Problem("BUSY", "Disconnect requires a closed container and an empty cursor");
            }
            savedInventory = (NBTTagList)p.inventory.writeToNBT(new NBTTagList()).copy();
            selected = p.inventory.currentItem;
            sneaking = p.isSneaking();
            yaw = p.rotationYaw;
            pitch = p.rotationPitch;
            x = p.posX;
            y = p.posY;
            z = p.posZ;
            entity = null;
        }

        void reconnect(ForgeContext ctx) {
            if (entity != null || savedInventory == null) {
                throw new Problem("ALREADY_CONNECTED", id);
            }
            if (positioned) {
                ctx.charge(2);
                int bx = MathHelper.floor_double(x), by = MathHelper.floor_double(y), bz = MathHelper.floor_double(z);
                ctx.requireLoaded(bx, by, bz);
                ctx.requireLoaded(bx, by + 1, bz);
            }
            try {
                create(ctx);
                if (positioned) ActorWorld.ensureSpace(ctx, entity, x, y, z);
                entity.inventory.readFromNBT((NBTTagList)savedInventory.copy());
                entity.inventory.currentItem = selected;
                entity.setSneaking(sneaking);
                entity.setPositionAndRotation(x, y, z, yaw, pitch);
                if (!savedInventory.equals(entity.inventory.writeToNBT(new NBTTagList()))) {
                    throw new Problem("RESTORE_MISMATCH", "Inventory changed during reconnect: " + id);
                }
                savedInventory = null;
            } finally {
                // A failed reconnect must not expose a half-restored inventory as live.
                if (savedInventory != null) entity = null;
            }
        }

        void closeWindow() {
            if (entity != null && entity.openContainer != entity.inventoryContainer) entity.closeScreen();
        }

        JsonObject state(ForgeContext ctx) {
            JsonObject info = obj("actor", id, "kind", kind, "uuid", profile.getId().toString(),
                    "profile", profile.getName(), "connected", entity != null, "networked", false,
                    "allowed", ctx.allowed(id), "inventoryAvailable", entity != null,
                    "lifecycle", declared() ? "declared" : entity == null ? "disconnected" : "active");
            info.add("scoreboard", ctx.actors.teams.observe(ctx, this));
            if (entity == null) return info;
            if (positioned) {
                info.add("xyz", ActorWorld.xyz(entity));
                info.addProperty("yaw", entity.rotationYaw);
                info.addProperty("pitch", entity.rotationPitch);
                info.addProperty("onGround", entity.onGround);
            }
            info.addProperty("sneaking", entity.isSneaking());
            info.addProperty("selected", entity.inventory.currentItem);
            info.add("slots", ActorInventory.slots(entity.inventory));
            info.add("cursor", ActorInventory.stack(entity.inventory.getItemStack()));
            return info;
        }
    }

    Member member(ForgeContext ctx, String id) {
        Member current = members.get(id);
        if (current != null) return current;
        JsonObject primary = ctx.scenario.getAsJsonObject("actor");
        if (primary.get("id").getAsString().equals(id)) return create(primary);
        if (ctx.scenario.has("actors")) {
            for (JsonElement actor : ctx.scenario.getAsJsonArray("actors")) {
                if (actor.getAsJsonObject().get("id").getAsString().equals(id)) {
                    return create(actor.getAsJsonObject());
                }
            }
        }
        throw new Problem("UNKNOWN_ACTOR", "Undeclared actor " + id);
    }

    private Member create(JsonObject actor) {
        String id = actor.get("id").getAsString();
        if (members.size() >= 16) throw new Problem("ACTOR_LIMIT", "At most 16 actors per task");
        Member member = new Member(id, actor.get("kind").getAsString());
        members.put(id, member);
        return member;
    }

    /** For trusted local adapters. A client principal is never substituted by a server actor. */
    public EntityPlayerMP player(ForgeContext ctx, String id) {
        requireWrite(ctx, id);
        Member member = member(ctx, id);
        member.prepare(ctx);
        return member.online();
    }

    static void requireWrite(ForgeContext ctx, String id) {
        if (!ctx.allowed(ctx.actorId) || !ctx.allowed(id)) throw new Problem("PERMISSION_DENIED", id);
    }

    public JsonObject failureEvidence() {
        return evidence;
    }

    /** One explicit right click only. No listener remains armed between game ticks. */
    private JsonObject arm(ForgeContext ctx, JsonObject step, Member member) {
        int[] a = pos(step, "at");
        member.located();
        ctx.requireLoaded(a[0], a[1], a[2]);
        JsonArray steps = ctx.scenario.getAsJsonArray("steps");
        for (int i = 0; i + 1 < steps.size(); i++) {
            JsonObject candidate = steps.get(i).getAsJsonObject();
            if (!candidate.get("id").equals(step.get("id"))) continue;
            JsonObject next = steps.get(i + 1).getAsJsonObject();
            String nextActor = next.has("actor") ? next.get("actor").getAsString() : ctx.actorId;
            if (nextActor.equals(member.id) && "player.interact".equals(next.get("op").getAsString())
                    && Arrays.equals(a, pos(next, "at"))) {
                denyStep = next.get("id").getAsString();
                return obj("armed", true, "xyz", a, "targetStep", denyStep);
            }
            break;
        }
        throw ActorWorld.at("FAULT_TARGET", "Expected an immediate player.interact at this position by this actor", a);
    }

    public JsonObject execute(ForgeContext ctx, JsonObject step) {
        try {
            JsonObject result = dispatch(ctx, step);
            if (result != null) evidence = new JsonObject();
            return result;
        } catch (Problem p) {
            if (p.xyz == null && !p.details.has("xyz") && evidence.has("xyz")) {
                p.details.add("xyz", evidence.get("xyz"));
            }
            throw p;
        }
    }

    private JsonObject dispatch(ForgeContext ctx, JsonObject step) {
        String op = step.get("op").getAsString();
        if (!world.mining()) evidence = new JsonObject();
        if (step.has("at")) evidence.add("xyz", step.get("at"));
        if (op.equals("inventory.read") || op.equals("inventory.inspect") || op.equals("fixture.attachBox")
                || op.equals("player.transfer") || op.equals("player.swap") || op.equals("player.race")) {
            return inventory.execute(ctx, step, evidence);
        }
        String id = step.has("actor") ? step.get("actor").getAsString() : ctx.actorId;
        if (!op.equals("player.state")) requireWrite(ctx, id);
        Member member = member(ctx, id);
        if (op.equals("player.state")) return member.state(ctx);
        if (op.equals("player.disconnect") && member.declared()) throw new Problem("ACTOR_NOT_CREATED", id);
        if (!op.equals("player.reconnect")) member.prepare(ctx);
        if (!evidence.has("before")) evidence.add("before", member.state(ctx));
        JsonObject result;
        try {
            switch (op) {
                case "fixture.box":
                    result = world.box(ctx, step, member, evidence);
                    inventory.bind(step, pos(step, "at"));
                    break;
                case "fixture.give":
                    result = ActorInventory.give(ctx, step, member.online());
                    break;
                case "fixture.team":
                    result = teams.assign(ctx, member, step.get("team").getAsString());
                    break;
                case "player.teleport":
                case "player.move":
                    result = world.move(ctx, step, member, op.equals("player.teleport"));
                    break;
                case "fault.denyInteraction":
                    result = arm(ctx, step, member);
                    break;
                case "player.interact":
                    boolean deny = step.get("id").getAsString().equals(denyStep);
                    denyStep = null;
                    result = world.interact(ctx, step, member, evidence, deny);
                    break;
                case "player.break":
                    result = world.mine(ctx, step, member, evidence);
                    if (result == null) return null;
                    break;
                case "player.disconnect":
                    member.disconnect();
                    result = member.state(ctx);
                    break;
                case "player.reconnect":
                    member.reconnect(ctx);
                    result = member.state(ctx);
                    break;
                case "player.sneak":
                    member.online().setSneaking(step.get("enabled").getAsBoolean());
                    result = member.state(ctx);
                    break;
                case "player.look":
                    int yaw = step.get("yaw").getAsInt(), pitch = step.get("pitch").getAsInt();
                    if (yaw < -360 || yaw > 360 || pitch < -90 || pitch > 90) {
                        throw new Problem("INVALID_ARGUMENT", "yaw -360..360; pitch -90..90");
                    }
                    EntityPlayerMP p = member.located();
                    p.setPositionAndRotation(p.posX, p.posY, p.posZ, yaw, pitch);
                    result = member.state(ctx);
                    break;
                case "player.select":
                    int slot = step.get("slot").getAsInt();
                    if (slot < 0 || slot > 8) throw new Problem("INVALID_SLOT", "Hotbar 0..8");
                    member.online().inventory.currentItem = slot;
                    result = member.state(ctx);
                    break;
                default:
                    throw new Problem("UNSUPPORTED", op);
            }
        } finally {
            evidence.add("after", member.state(ctx));
        }
        result.addProperty("actor", id);
        result.addProperty("kind", member.kind);
        result.addProperty("networked", false);
        result.add("before", evidence.get("before"));
        result.add("after", evidence.get("after"));
        return result;
    }

    public void close(ForgeContext ctx) {
        try {
            world.cancelMining();
            for (Member member : members.values()) member.closeWindow();
        } finally {
            teams.close(ctx);
            members.clear();
        }
    }
}
