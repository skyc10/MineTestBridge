package mtb.client.visual;

import com.google.gson.JsonObject;
import java.lang.ref.WeakReference;
import mtb.client.ChestSample;
import mtb.client.TickHistory;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.inventory.GuiChest;
import net.minecraft.network.INetHandler;

/** Main-thread END samples, including idle ticks between paired chest commands. */
final class ClientChestTimeline {
    private final String key;
    private final WeakReference<INetHandler> connection;
    private final long expires;
    private long initCount, accepted, sampled;
    private int windowId;
    private TickHistory history = new TickHistory(TickHistory.CLIENT_ROWS);
    private JsonObject trace;

    ClientChestTimeline(String key, INetHandler connection, long expires, ScreenReader screens) {
        this.key = key;
        this.connection = new WeakReference<>(connection);
        this.expires = expires;
        initCount = screens.chestInits();
    }

    boolean matches(String task) { return key.equals(task); }

    boolean active(Minecraft mc) {
        return connection.get() == mc.getNetHandler() && (trace != null || (System.currentTimeMillis() <= expires
                && chest(mc) && windowId == mc.thePlayer.openContainer.windowId));
    }

    private boolean chest(Minecraft mc) {
        return mc.currentScreen instanceof GuiChest && mc.thePlayer.openContainer != null
                && ((GuiChest) mc.currentScreen).inventorySlots == mc.thePlayer.openContainer;
    }

    void begin(long tick) {
        accepted = tick;
        trace = new JsonObject();
        trace.addProperty("acceptedTick", tick);
    }

    // GameAction runs once per END callback, beginning on the tick the command is accepted.
    void marker(String name, int elapsed) {
        trace.addProperty(name, accepted + elapsed - 1);
    }

    void counts(String name, int[] pair) {
        trace.add(name, GameAction.numbers(pair[0], pair[1]));
    }

    void sample(Minecraft mc, ScreenReader screens, long tick) {
        if (tick <= sampled) return;
        sampled = tick;
        JsonObject state;
        try {
            boolean gui = chest(mc);
            if (gui && windowId == 0) windowId = mc.thePlayer.openContainer.windowId;
            state = ChestSample.read(mc.thePlayer, gui && windowId == mc.thePlayer.openContainer.windowId);
            state.addProperty("chestGui", gui);
            state.addProperty("guiInits", screens.chestInits() - initCount);
            initCount = screens.chestInits();
        } catch (RuntimeException | LinkageError ignored) {
            state = ChestSample.unavailable();
        }
        history.add(tick, mc.theWorld.getTotalWorldTime(), state);
    }

    void finish(JsonObject reply, long tick) {
        if (trace == null) return;
        trace.addProperty("replyTick", tick);
        trace.add("observations", history.snapshot());
        reply.add("trace", trace);
        history = new TickHistory(TickHistory.CLIENT_ROWS);
        trace = null;
    }
}
