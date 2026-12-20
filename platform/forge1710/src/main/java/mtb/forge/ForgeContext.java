package mtb.forge;

import com.google.gson.JsonObject;
import java.util.*;
import java.util.function.Consumer;
import mtb.core.*;
import net.minecraft.world.ChunkCoordIntPair;
import net.minecraft.world.WorldServer;
import net.minecraftforge.common.ForgeChunkManager;
import net.minecraftforge.common.ForgeChunkManager.Ticket;

import static mtb.core.Json.*;

/** Per-task capabilities and leases. Access exclusively from the server tick thread. */
public final class ForgeContext {
    public final WorldServer world;
    public final JsonObject scenario;
    public final String actorId, actorKind;
    public final Map<String,JsonObject> results;
    public final ActorOps actors = new ActorOps();
    public long tick;
    private final Policy policy;
    private final Budget budget;
    private final Object mod;
    private final Map<ChunkCoordIntPair,Ticket> held = new HashMap<>();
    private final List<Ticket> tickets = new ArrayList<>();
    private final Consumer<JsonObject> progress;

    ForgeContext(Object mod, WorldServer world, Policy policy, JsonObject scenario,
                 Map<String,JsonObject> results, Consumer<JsonObject> progress) {
        this.mod = mod;
        this.world = world;
        this.scenario = scenario;
        this.results = results;
        this.policy = policy;
        this.progress = progress;
        actorId = str(scenario.getAsJsonObject("actor"), "id", "");
        actorKind = str(scenario.getAsJsonObject("actor"), "kind", "");
        budget = new Budget(policy, scenario.getAsJsonObject("limits"));
    }

    public String session() { return policy.session; }
    public void progress(JsonObject data) { progress.accept(data); }
    public boolean allowed(String actor) { return policy.allowed(actor); }
    public boolean writable(String key) { return policy.writable(key); }
    public void check(int x, int y, int z) { budget.check(x,y,z); }
    public void charge(int n) { budget.charge(n); }
    public JsonObject usage() { return budget.usage(); }

    public boolean loaded(int x, int y, int z) {
        check(x,y,z);
        return world.getChunkProvider().chunkExists(x>>4,z>>4);
    }

    public void requireLoaded(int x, int y, int z) {
        if (!loaded(x,y,z)) throw new Problem("CHUNK_UNLOADED", "Explicit world.load required", x,y,z);
    }

    public void load(int x, int y, int z) {
        check(x,y,z);
        if (!allowed(actorId)) throw new Problem("PERMISSION_DENIED", "Chunk load denied", x,y,z);
        ChunkCoordIntPair c = new ChunkCoordIntPair(x>>4,z>>4);
        if (!held.containsKey(c)) {
            Ticket ticket = tickets.isEmpty() ? null : tickets.get(tickets.size()-1);
            if (ticket == null || (ticket.getChunkListDepth() > 0 &&
                    ticket.getChunkList().size() >= ticket.getChunkListDepth())) {
                ticket = ForgeChunkManager.requestTicket(mod, world, ForgeChunkManager.Type.NORMAL);
                if (ticket == null) throw new Problem("NO_TICKET", "Forge refused the chunk lease", x,y,z);
                tickets.add(ticket);
            }
            ForgeChunkManager.forceChunk(ticket,c);
            held.put(c,ticket);
        }
        world.theChunkProviderServer.loadChunk(c.chunkXPos,c.chunkZPos);
        requireLoaded(x,y,z);
    }

    void unload(int x, int y, int z) {
        requireLoaded(x,y,z);
        ChunkCoordIntPair c = new ChunkCoordIntPair(x>>4,z>>4);
        Ticket t = held.remove(c);
        if (t == null) throw new Problem("NO_TICKET", "Can only unload a task-owned chunk", x,y,z);
        ForgeChunkManager.unforceChunk(t,c);
        if (world.getPersistentChunks().containsKey(c))
            throw new Problem("CHUNK_IN_USE", "Another lease holds the chunk",x,y,z);
        world.theChunkProviderServer.unloadChunksIfNotNearSpawn(c.chunkXPos,c.chunkZPos);
    }

    void release() {
        try {
            actors.close(this);
        } finally {
            for (Ticket t : tickets) ForgeChunkManager.releaseTicket(t);
            held.clear();
            tickets.clear();
        }
    }
}
