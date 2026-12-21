package mtb.time;

import com.google.gson.JsonObject;
import mtb.core.Problem;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import mtb.time.hook.Gate;
import net.minecraft.server.MinecraftServer;
import net.minecraft.block.Block;
import static mtb.core.Json.*;

final class Window implements ForgeAdapter {
    private final boolean experiment;
    Window(boolean experiment) { this.experiment = experiment; }

    private int count, previousServer;
    private long first, previousWorld, startNs, tokens, firstNs;
    private boolean started;
    private JsonObject completed;
    private Block until;
    private int[] at;

    public JsonObject execute(ForgeContext ctx, JsonObject step) {
        MinecraftServer server=MinecraftServer.getServer();
        if (!server.isDedicatedServer() || !server.isServerRunning() || !Gate.available()
                || !Boolean.getBoolean("mtb.time.control") || !ctx.allowed(ctx.actorId)
                || experiment != Boolean.getBoolean("mtb.time.gtnh")
                || !"server_actor".equals(ctx.actorKind) || server.getCurrentPlayerCount()!=0)
            throw new Problem("PERMISSION_DENIED","Time control requires an empty opted-in test server");
        int ticks=num(step,"ticks",0), rate=num(step,"rate",0), hold=num(step,"holdMs",0);
        if (ticks<1 || ticks>1200 || rate<1 || rate>Gate.maxRate() || hold<0 || hold>1000)
            throw new Problem("INVALID_ARGUMENT","Invalid tick window");
        int current=server.getTickCounter();
        long world=ctx.world.getTotalWorldTime(), now=System.nanoTime();
        if (!started) {
            until=null;
            if (step.has("untilBlock")) {
                at=pos(step,"at");
                ctx.requireLoaded(at[0],at[1],at[2]);
                String id=str(step,"untilBlock","");
                until=(Block)Block.blockRegistry.getObject(id);
                if (until==null || !id.equals(Block.blockRegistry.getNameForObject(until)))
                    throw new Problem("UNKNOWN_BLOCK","Unregistered stop condition",at[0],at[1],at[2]);
            }
            first=ctx.tick;
            tokens=Gate.grants();
            startNs=now;
            count=0;
            started=true;
        } else if (completed!=null) {
            if (Gate.grants()-tokens!=count || current!=previousServer+1 || world-previousWorld!=1
                    || ctx.tick-first!=count+1)
                throw new Problem("TIME_DISCONTINUITY","No natural tick after controlled window");
            JsonObject result=completed;
            completed=null;
            started=false;
            result.addProperty("resumed",true);
            result.addProperty("resumeTick",ctx.tick);
            return result;
        } else {
            count++;
            if (ctx.tick-first!=count || current!=previousServer+1 || world-previousWorld!=1
                    || Gate.grants()-tokens!=count)
                throw new Problem("TIME_DISCONTINUITY","Bridge, vanilla, world and scheduler ticks must agree");
            if (count==1) {
                firstNs=now-startNs;
                if (firstNs<hold*1000000L || Gate.lastDelay()<hold)
                    throw new Problem("TIME_DISCONTINUITY","Requested delay was interrupted");
            }
            Block actual=null;
            if (until!=null) {
                ctx.requireLoaded(at[0],at[1],at[2]);
                ctx.charge(1);
                actual=ctx.world.getBlock(at[0],at[1],at[2]);
            }
            boolean hit=until!=null && actual==until;
            if (hit || count==ticks) {
                previousWorld=world;
                previousServer=current;
                completed=obj("mode","controlled_ticks","ticks",count,"requestedRate",rate,"holdMs",hold,
                        "firstIntervalNs",firstNs,"elapsedNs",now-startNs,"grants",Gate.grants()-tokens,
                        "startTick",first,"endTick",ctx.tick,"serverTick",current,"worldTick",world,
                        "worldDelta",count,"stopReason",hit ? "BLOCK" : "LIMIT");
                if (experiment) completed.addProperty("scheduler","gtnh-2.9.3-experimental");
                if (until!=null) {
                    completed.add("xyz",value(at));
                    completed.addProperty("block",Block.blockRegistry.getNameForObject(actual));
                }
                return null;
            }
        }
        previousWorld=world;
        previousServer=current;
        ctx.progress(obj("completed",count,"ticks",ticks,"nextHoldMs",count==0 ? hold : 0));
        Gate.arm(rate,count==0 ? hold : 0);
        return null;
    }

    public void close(ForgeContext ctx) { Gate.reset(); }
}
