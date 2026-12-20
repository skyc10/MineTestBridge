package mtb.client.visual;

import com.google.gson.JsonObject;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;

/** Owns temporary camera settings for a single capture. No file or rendering API access. */
final class CaptureSession implements AutoCloseable {
    static final int SETTLE_FRAMES = 2;

    interface Settings {
        Camera read();
        void write(Camera state);
    }

    static final class Camera {
        final boolean hudHidden;
        final int perspective;
        final float fov;

        Camera(boolean hudHidden, int perspective, float fov) {
            this.hudHidden = hudHidden;
            this.perspective = perspective;
            this.fov = fov;
        }

        boolean matches(Camera other) {
            return hudHidden == other.hudHidden && perspective == other.perspective && fov == other.fov;
        }

        JsonObject describe() {
            JsonObject data = new JsonObject();
            data.addProperty("hudHidden", hudHidden);
            data.addProperty("thirdPerson", perspective);
            data.addProperty("fov", fov);
            return data;
        }
    }

    final boolean gui;
    final int window;
    private final int requestedView;
    private final int requestedFov;
    private final Settings settings;
    private Camera original;
    private Camera active;
    private boolean inFrame;
    private boolean closed;
    private int frames;

    CaptureSession(JsonObject step, boolean permitted, Settings settings) {
        if (!permitted) throw new ClientFailure("PERMISSION_DENIED", "Screenshots are disabled on this client");
        this.settings = settings;
        try {
            if (step.has("gui") && (!step.get("gui").isJsonPrimitive()
                    || !step.getAsJsonPrimitive("gui").isBoolean())) throw new IllegalArgumentException();
            gui = step.has("gui") && step.get("gui").getAsBoolean();
            if (gui && (step.has("thirdPerson") || step.has("fov"))) throw new IllegalArgumentException();
            requestedView = step.has("thirdPerson") ? (int) Wire.number(step.get("thirdPerson"), 0, 2) : -1;
            requestedFov = step.has("fov") ? (int) Wire.number(step.get("fov"), 30, 110) : -1;
            // The window ID is added by the paired server. It is not a public scenario argument.
            window = gui ? (int) Wire.number(step.get("windowId"), 1, 255) : 0;
        } catch (IllegalArgumentException | ArithmeticException ex) {
            throw new ClientFailure("INVALID_ARGUMENT", "Expected a paired GUI or world view 0..2 and FOV 30..110");
        }
    }

    void checkTarget(boolean localPlayer, boolean screenOpen, boolean controlled, int actualWindow, boolean privateHud) {
        if (!localPlayer || screenOpen != gui || window != actualWindow || (gui && (!controlled || !privateHud))) {
            throw new ClientFailure("CAPTURE_PRIVATE", "Use a private world or a synchronized server container");
        }
    }

    void begin() {
        if (closed || inFrame) throw new ClientFailure("CLIENT_RENDER", "Unexpected frame start");
        if (original == null) {
            Camera previous = settings.read();
            if (!gui && requestedView < 0 && previous.perspective != 0) {
                throw new ClientFailure("CAPTURE_PRIVATE", "Default capture requires first person");
            }
            original = previous;
            active = gui ? previous : new Camera(true, requestedView < 0 ? 0 : requestedView,
                    requestedFov < 0 ? previous.fov : requestedFov);
            if (!gui) settings.write(active);
        }
        checkActive();
        inFrame = true;
    }

    boolean end() {
        if (!inFrame || closed) throw new ClientFailure("CLIENT_RENDER", "Unexpected frame end");
        inFrame = false;
        checkActive();
        return ++frames > SETTLE_FRAMES;
    }

    private void checkActive() {
        if (!active.matches(settings.read())) throw new ClientFailure("CAMERA_MOVED", "Camera settings changed");
    }

    void annotate(JsonObject result) {
        if (!closed || original == null || frames <= SETTLE_FRAMES || !original.matches(settings.read())) {
            throw new ClientFailure("CAMERA_MOVED", "Camera settings could not be restored");
        }
        result.addProperty("gui", gui);
        result.addProperty("windowId", window);
        result.addProperty("settledFrames", frames - 1);
        result.add("before", original.describe());
        result.addProperty("restored", true);
    }

    @Override public void close() {
        if (closed) return;
        // GUI snapshots never change the user's camera or HUD.
        if (original != null && !gui) settings.write(original);
        closed = true;
    }
}
