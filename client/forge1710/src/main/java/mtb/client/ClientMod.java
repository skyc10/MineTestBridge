package mtb.client;

import com.google.gson.JsonObject;
import cpw.mods.fml.common.Mod;
import cpw.mods.fml.common.SidedProxy;
import cpw.mods.fml.common.event.FMLInitializationEvent;
import cpw.mods.fml.common.network.NetworkRegistry;
import cpw.mods.fml.common.network.simpleimpl.IMessage;
import cpw.mods.fml.common.network.simpleimpl.IMessageHandler;
import cpw.mods.fml.common.network.simpleimpl.MessageContext;
import cpw.mods.fml.common.network.simpleimpl.SimpleNetworkWrapper;
import cpw.mods.fml.relauncher.Side;
import io.netty.buffer.ByteBuf;
import java.io.IOException;
import net.minecraft.network.INetHandler;

@Mod(modid = "mtb_client", name = "MineTestBridge Client", version = "0.3.0",
     dependencies = "after:minetestbridge", acceptableRemoteVersions = "*")
public final class ClientMod {
    @SidedProxy(clientSide = "mtb.client.visual.ClientProxy", serverSide = "mtb.client.server.ServerProxy")
    public static Endpoint endpoint;
    public static SimpleNetworkWrapper channel;

    @Mod.EventHandler
    public void init(FMLInitializationEvent event) {
        channel = NetworkRegistry.INSTANCE.newSimpleChannel("mtb_client");
        channel.registerMessage(new CommandHandler(), Command.class, 0, Side.CLIENT);
        channel.registerMessage(new ReplyHandler(), Reply.class, 1, Side.SERVER);
        endpoint.init();
    }

    public interface Endpoint {
        void init();
        void receive(INetHandler connection, Packet message);
    }

    // Netty only copies a bounded byte array and hands it to a game-thread queue.
    public abstract static class Packet implements IMessage {
        private byte[] bytes;
        Packet() {}
        Packet(JsonObject object) { bytes = Wire.encode(object); }

        public JsonObject decode() throws IOException { return Wire.decode(bytes); }

        @Override public final void toBytes(ByteBuf out) { out.writeBytes(bytes); }

        @Override public final void fromBytes(ByteBuf in) {
            int length = in.readableBytes();
            if (length <= 0 || length > Wire.MAX_BYTES) throw new IllegalArgumentException("Invalid client packet");
            bytes = new byte[length];
            in.readBytes(bytes);
        }
    }

    public static final class Command extends Packet {
        public Command() {}
        public Command(JsonObject object) { super(object); }
    }

    public static final class Reply extends Packet {
        public Reply() {}
        public Reply(JsonObject object) { super(object); }
    }

    public static final class CommandHandler implements IMessageHandler<Command, IMessage> {
        @Override public IMessage onMessage(Command msg, MessageContext ctx) {
            if (ctx.side == Side.CLIENT) endpoint.receive(ctx.netHandler, msg);
            return null;
        }
    }

    public static final class ReplyHandler implements IMessageHandler<Reply, IMessage> {
        @Override public IMessage onMessage(Reply msg, MessageContext ctx) {
            if (ctx.side == Side.SERVER) endpoint.receive(ctx.netHandler, msg);
            return null;
        }
    }
}
