package mtb.client.visual;

import com.google.gson.JsonObject;
import cpw.mods.fml.common.gameevent.TickEvent;
import java.nio.IntBuffer;
import java.nio.file.Path;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import mtb.client.Wire;
import mtb.client.api.ClientAction;
import mtb.client.api.ClientFailure;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiDownloadTerrain;
import net.minecraft.client.gui.GuiScreen;
import net.minecraft.client.gui.inventory.GuiContainer;
import net.minecraft.client.settings.GameSettings;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.inventory.Container;
import net.minecraft.util.MathHelper;
import net.minecraft.world.chunk.Chunk;
import net.minecraft.world.chunk.EmptyChunk;
import org.lwjgl.BufferUtils;
import org.lwjgl.opengl.GL11;
import org.lwjgl.opengl.GL12;

import static mtb.client.ChestCheck.require;

final class RenderAction implements ClientAction {
    private final FrameSeries series;
    private final Path bridge;
    private final String task;
    private final String stepId;
    private FutureTask<JsonObject> image;
    private JsonObject result;
    private JsonObject start;
    private long startedMs;
    private final CaptureSession capture;
    private final ScreenReader screens;
    private GuiScreen screen;
    private Container container;
    private long draws;
    private int width, height;

    RenderAction(JsonObject step, Path bridge, String task, String stepId, boolean permitted, ScreenReader screens) {
        this.bridge = bridge;
        this.task = task;
        this.stepId = stepId;
        this.screens = screens;
        if ("client.frames".equals(Wire.string(step, "op"))) {
            series = new FrameSeries(step, System.currentTimeMillis());
            capture = null;
        } else {
            series = null;
            GameSettings options = Minecraft.getMinecraft().gameSettings;
            capture = new CaptureSession(step, permitted, new CaptureSession.Settings() {
                @Override public CaptureSession.Camera read() {
                    return new CaptureSession.Camera(options.hideGUI, options.thirdPersonView, options.fovSetting);
                }

                @Override public void write(CaptureSession.Camera camera) {
                    options.hideGUI = camera.hudHidden;
                    options.thirdPersonView = camera.perspective;
                    options.fovSetting = camera.fov;
                }
            });
        }
    }

    @Override public JsonObject execute(JsonObject step) {
        if (image == null) return result;
        if (!image.isDone()) return null;
        try {
            result.add("image", image.get());
            return result;
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new ClientFailure("CLIENT_CANCELLED", "PNG export was interrupted");
        } catch (ExecutionException failed) {
            throw new ClientFailure("CLIENT_IO", "Could not publish the PNG in this run's visual directory");
        }
    }

    void render(Minecraft mc, TickEvent.Phase phase) {
        if (result != null || image != null) return;
        if (series != null) {
            if (phase != TickEvent.Phase.END) return;
            if (series.paired() && !series.eligible(System.currentTimeMillis(), worldReady(mc))) return;
            if (start == null) {
                start = GameAction.pose(mc);
                startedMs = System.currentTimeMillis();
            }
            Runtime rt = Runtime.getRuntime();
            if (series.mark(System.nanoTime(), rt.totalMemory() - rt.freeMemory())) {
                long endedMs = System.currentTimeMillis();
                result = series.result();
                result.addProperty("startedMs", startedMs);
                result.addProperty("endedMs", endedMs);
                result.add("start", start);
                result.add("end", GameAction.pose(mc));
                result.addProperty("vsync", mc.gameSettings.enableVsync);
                result.addProperty("fpsLimit", mc.gameSettings.limitFramerate);
            }
            return;
        }
        boolean pendingFrame = false;
        try {
            checkTarget(mc);
            if (phase == TickEvent.Phase.START) {
                draws = screens.draws();
                capture.begin();
                pendingFrame = true;
                return;
            }
            require(screens.matches(draws, screen), "CAPTURE_PRIVATE", "Unexpected GUI drawn in this frame");
            if (!capture.end()) {
                pendingFrame = true;
                return;
            }
            int[] pixels = readPixels(width, height);
            result = GameAction.pose(mc);
            if (screen != null) result.addProperty("screenClass", screen.getClass().getSimpleName());
            result.addProperty("frameTimeMs", System.currentTimeMillis());
            capture.close();
            capture.annotate(result);
            publish(width, height, pixels);
        } finally {
            if (!pendingFrame) capture.close();
        }
    }

    private static boolean worldReady(Minecraft mc) {
        EntityPlayer player = mc.thePlayer;
        if (mc.renderViewEntity != player || mc.skipRenderWorld || mc.currentScreen instanceof GuiDownloadTerrain
                || mc.displayWidth <= 0 || mc.displayHeight <= 0) return false;
        // 1.7.10 ChunkProviderClient.chunkExists always returns true. Its cache returns an
        // EmptyChunk placeholder until terrain arrives, without requesting a chunk load.
        Chunk chunk = mc.theWorld.getChunkFromBlockCoords(MathHelper.floor_double(player.posX),
                MathHelper.floor_double(player.posZ));
        return chunk != null && !(chunk instanceof EmptyChunk) && chunk.isChunkLoaded;
    }

    private void checkTarget(Minecraft mc) {
        Container open = mc.thePlayer.openContainer;
        boolean controlled = mc.currentScreen instanceof GuiContainer && open != null
                && open != mc.thePlayer.inventoryContainer && ((GuiContainer) mc.currentScreen).inventorySlots == open;
        boolean privateHud = mc.gameSettings.chatVisibility == EntityPlayer.EnumChatVisibility.HIDDEN
                && !mc.gameSettings.showDebugInfo && !mc.gameSettings.keyBindPlayerList.getIsKeyPressed();
        capture.checkTarget(mc.renderViewEntity == mc.thePlayer, mc.currentScreen != null,
                controlled, open == null ? -1 : open.windowId, privateHud);
        if (container == null) {
            screen = mc.currentScreen;
            container = open;
            width = mc.displayWidth;
            height = mc.displayHeight;
            require(width > 0 && height > 0 && (long) width * height <= 8388608L,
                    "CAPTURE_SIZE", "Unexpected framebuffer size");
        }
        require(mc.currentScreen == screen && container == open, "CAPTURE_PRIVATE", "Window changed during capture");
        require(mc.displayWidth == width && mc.displayHeight == height, "CAPTURE_SIZE", "Framebuffer resized");
    }

    // At RenderTickEvent.END the world and any active GuiContainer are drawn before display swap.
    private static int[] readPixels(int w, int h) {
        IntBuffer nativePixels = BufferUtils.createIntBuffer(w * h);
        int alignment = GL11.glGetInteger(GL11.GL_PACK_ALIGNMENT);
        try {
            GL11.glPixelStorei(GL11.GL_PACK_ALIGNMENT, 1);
            GL11.glReadPixels(0, 0, w, h, GL12.GL_BGRA, GL12.GL_UNSIGNED_INT_8_8_8_8_REV, nativePixels);
        } finally {
            GL11.glPixelStorei(GL11.GL_PACK_ALIGNMENT, alignment);
        }
        require(GL11.glGetError() == GL11.GL_NO_ERROR, "CLIENT_RENDER", "Framebuffer read failed");
        int[] pixels = new int[w * h];
        nativePixels.get(pixels);
        return pixels;
    }

    private void publish(int w, int h, int[] pixels) {
        final Path root = bridge;
        final String taskName = task, stepName = stepId;
        image = new FutureTask<>(() -> PngWriter.save(root, taskName, stepName, w, h, pixels));
        Thread worker = new Thread(image, "MTB-PNG");
        worker.setDaemon(true);
        worker.start();
    }

    @Override public void close() {
        if (capture != null) capture.close();
        if (image != null && !image.isDone()) image.cancel(true);
    }
}
