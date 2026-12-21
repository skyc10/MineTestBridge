package mtb.client.server;

import cpw.mods.fml.common.FMLCommonHandler;
import cpw.mods.fml.common.Loader;
import cpw.mods.fml.common.eventhandler.EventPriority;
import cpw.mods.fml.common.eventhandler.SubscribeEvent;
import cpw.mods.fml.common.gameevent.TickEvent;
import java.util.concurrent.ArrayBlockingQueue;
import mtb.client.ClientMod;
import net.minecraft.network.INetHandler;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.entity.player.PlayerOpenContainerEvent;

/** No client-side classes are resolved on the dedicated server. */
public final class ServerProxy implements ClientMod.Endpoint {
    // The game thread publishes immutable snapshots. Netty only selects an existing per-connection queue.
    private static volatile Mailbox[] targets = new Mailbox[0];

    @Override public void init() {
        if (Loader.isModLoaded("minetestbridge")) {
            ClientAdapter.register();
            MinecraftForge.EVENT_BUS.register(this);
            FMLCommonHandler.instance().bus().register(this);
        }
    }

    @SubscribeEvent(priority = EventPriority.LOWEST)
    public void onContainerCheck(PlayerOpenContainerEvent event) {
        ServerChestTimeline.observe(event);
    }

    @SubscribeEvent(priority = EventPriority.LOWEST)
    public void onWorldEnd(TickEvent.WorldTickEvent event) {
        if (event.side.isServer() && event.phase == TickEvent.Phase.END) {
            ServerChestTimeline.worldEnd(event.world);
        }
    }

    @Override public void receive(INetHandler connection, ClientMod.Packet message) {
        if (!(message instanceof ClientMod.Reply)) return;
        for (Mailbox box : targets) {
            if (box.connection == connection) {
                box.replies.offer(message);
                return;
            }
        }
    }

    static final class Mailbox {
        final INetHandler connection;
        final ArrayBlockingQueue<ClientMod.Packet> replies = new ArrayBlockingQueue<>(4);

        Mailbox(INetHandler connection) { this.connection = connection; }
    }

    static Mailbox claim(INetHandler connection) {
        Mailbox[] current = targets;
        if (current.length >= 2 || (current.length == 1 && current[0].connection == connection)) {
            throw new IllegalStateException("Only one outstanding command per paired connection is allowed");
        }
        Mailbox box = new Mailbox(connection);
        targets = current.length == 0 ? new Mailbox[]{box} : new Mailbox[]{current[0], box};
        return box;
    }

    static void release(Mailbox box) {
        Mailbox[] current = targets;
        if (current.length == 1 && current[0] == box) targets = new Mailbox[0];
        if (current.length == 2 && current[0] == box) targets = new Mailbox[]{current[1]};
        if (current.length == 2 && current[1] == box) targets = new Mailbox[]{current[0]};
    }
}
