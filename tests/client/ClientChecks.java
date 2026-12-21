package mtb.client.visual;

import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.concurrent.atomic.AtomicInteger;
import javax.imageio.ImageIO;
import mtb.client.HotbarPlan;
import mtb.client.TickHistory;
import mtb.client.Wire;
import mtb.client.api.ClientAction;
import mtb.client.api.ClientExtensions;
import mtb.client.api.ClientFailure;
import mtb.client.server.FrameBarrierChecks;
import mtb.client.server.ChestSlotPageChecks;
import mtb.client.server.WorldEndChecks;
import mtb.client.server.ParallelChecks;
import mtb.client.server.DisconnectPlan;

/** No Minecraft or GL classes are present. These tests do not imply a paired game passed. */
public final class ClientChecks {
    private static int checks;
    private interface Checked { void run() throws Exception; }

    private static void check(boolean value, String test) {
        if (!value) throw new AssertionError(test);
        checks++;
    }

    private static void reject(Checked attempt) throws Exception {
        try {
            attempt.run();
        } catch (IOException | RuntimeException expected) {
            checks++;
            return;
        }
        throw new AssertionError("Expected operation to be refused");
    }

    private static void packets() throws Exception {
        JsonObject obj = new JsonObject();
        obj.addProperty("name", "观察");
        obj.addProperty("seq", 1);
        obj.addProperty("negative", -2.75);
        JsonObject decoded = Wire.decode(Wire.encode(obj));
        check(Wire.string(decoded, "name").equals("观察"), "UTF-8");
        check(Wire.number(decoded.get("seq"), 1, 2) == 1, "integral sequence");
        reject(() -> Wire.number(decoded.get("negative"), -3, 0));
        reject(() -> Wire.number(new JsonPrimitive("3"), 1, 3));
        reject(() -> Wire.number(new JsonPrimitive(4), 1, 3));
        reject(() -> Wire.string(decoded, "seq"));
        reject(() -> Wire.decode(new byte[]{(byte)0x80}));
        reject(() -> Wire.decode(new byte[Wire.MAX_BYTES + 1]));
        StringBuilder nest = new StringBuilder("{\"a\":");
        for (int i = 0; i < 17; i++) nest.append('[');
        nest.append("null");
        for (int i = 0; i < 17; i++) nest.append(']');
        nest.append('}');
        for (String invalid : new String[]{"[]", "{\"a\":1,\"a\":2}", "{}{}", "{\"a\":NaN}", "{'bad':0}",
                "{\"x\":1e9999}", nest.toString()}) {
            reject(() -> Wire.decode(invalid.getBytes(StandardCharsets.UTF_8)));
        }
        for (String invalid : new String[]{"../path", "a.b", "Nul", "COM0", "lpT9", "D:\\a", "x/y", ""}) {
            reject(() -> Wire.id(invalid));
        }
        check(Wire.id("safe-A_1").equals("safe-A_1"), "safe ID");
        check(Wire.loopback(new InetSocketAddress("127.0.0.1", 25598), 25598), "local");
        check(!Wire.loopback(new InetSocketAddress("127.0.0.1", 25599), 25598), "port mismatch");
        check(!Wire.loopback(new InetSocketAddress("192.0.2.1", 25598), -1), "external address");
        check(!Wire.loopback(InetSocketAddress.createUnresolved("localhost", 25598), 25598), "unresolved");
    }

    private static void extensions() throws Exception {
        AtomicInteger created = new AtomicInteger();
        ClientExtensions.register("demo", () -> {
            created.incrementAndGet();
            return s -> s;
        }, "demo.inspect");
        JsonObject example = new JsonObject();
        ClientAction first = ClientExtensions.create("demo.inspect");
        check(first.execute(example) == example, "extension call");
        first.close();
        ClientExtensions.create("demo.inspect");
        check(created.get() == 2, "one instance per step");
        reject(() -> ClientExtensions.register("demo", () -> s -> s, "demo.inspect"));
        reject(() -> ClientExtensions.register("client", () -> s -> s, "client.capture"));
        reject(() -> ClientExtensions.register("demo", () -> s -> s, "other.inspect"));
        try {
            ClientExtensions.create("nothing.unavailable");
            throw new AssertionError("Unregistered operation");
        } catch (ClientFailure error) {
            check("UNSUPPORTED".equals(error.code), "absent extension");
        }
    }

    private static void frames() throws Exception {
        check("software".equals(RendererProbe.describe("Mesa", "llvmpipe (LLVM 17.0, 256 bits)", "4.5")
                .get("classification").getAsString()), "Mesa CPU");
        check("software".equals(RendererProbe.describe("Intel", "Softpipe", "3.3")
                .get("classification").getAsString()), "software overrides vendor name");
        check("hardware_candidate".equals(RendererProbe.describe("Intel", "Mesa Intel(R) Graphics", "4.6")
                .get("classification").getAsString()), "device still needs external verification");
        check("unverified".equals(RendererProbe.describe(null, null, null)
                .get("classification").getAsString()), "missing context");
        reject(() -> new FrameSeries(0));
        reject(() -> new FrameSeries(1801));
        FrameSeries sample = new FrameSeries(4);
        reject(sample::result);
        check(!sample.mark(1, 100), "baseline");
        check(!sample.mark(1000001, 100), "interval 1");
        check(!sample.mark(4000001, 130), "interval 2");
        check(!sample.mark(8000001, 125), "interval 3");
        check(sample.mark(10000001, 125), "interval 4");
        JsonObject stats = sample.result();
        check(stats.get("frames").getAsInt() == 4, "count");
        check(stats.get("medianMs").getAsDouble() == 2.5, "median");
        check(stats.get("p95Ms").getAsDouble() == 4, "nearest rank");
        check(stats.get("durationMs").getAsDouble() == 10, "duration");
        check(stats.get("meanFps").getAsDouble() == 400, "fps");
        check(stats.get("peakHeapBytes").getAsLong() == 130L, "heap");
        reject(() -> sample.mark(11000001, 130));
    }

    /** Feed synthetic END callbacks through the same gate as the live client. */
    public static JsonObject render(JsonObject command, long accepted, long start, long end, long tick) {
        FrameSeries sample = new FrameSeries(command, accepted);
        check(sample.paired() && !sample.eligible(start, false), "needs a ready game world");
        if (command.has("releaseMs")) {
            long release = command.get("releaseMs").getAsLong();
            check(!sample.eligible(release - 1, true) && sample.eligible(release, true), "release gate");
        }
        int frames = command.get("frames").getAsInt();
        boolean exact = true;
        for (int i = 0; i <= frames; i++) {
            long now = start + (end - start) * i / frames;
            exact &= sample.eligible(now, true) && sample.mark(now * 1000000, 100) == (i == frames);
        }
        check(exact, "baseline then exactly N eligible intervals");
        JsonObject receipt = sample.result();
        receipt.addProperty("startedMs", start);
        receipt.addProperty("endedMs", end);
        receipt.addProperty("clientTick", tick);
        return receipt;
    }

    private static void frameGate() throws Exception {
        JsonObject command = new JsonObject();
        command.addProperty("frames", 1);
        FrameSeries single = new FrameSeries(command, 10);
        check(!single.paired() && single.eligible(10, false), "single-client sampling unchanged");
        single.mark(1, 0);
        single.mark(2, 0);
        check(!single.result().has("framePhase") && !single.result().has("acceptedMs"), "legacy result");
        command.addProperty("releaseMs", 100);
        reject(() -> new FrameSeries(command, 10));
        command.addProperty("framePhase", "ready");
        reject(() -> new FrameSeries(command, 10));
        command.addProperty("framePhase", "frames");
        FrameSeries pair = new FrameSeries(command, 10);
        pair.mark(100000000, 0);
        refuse("CLIENT_RENDER", () -> pair.eligible(101, false));
        refuse("CLIENT_RENDER", () -> pair.eligible(99, true));
        command.remove("releaseMs");
        reject(() -> new FrameSeries(command, 10));
        command.addProperty("framePhase", "other");
        reject(() -> new FrameSeries(command, 10));
    }

    private static final class TestSettings implements CaptureSession.Settings {
        private CaptureSession.Camera current;
        int changes;
        TestSettings(boolean hud, int view, float fov) { current = new CaptureSession.Camera(hud, view, fov); }
        @Override public CaptureSession.Camera read() { return current; }
        @Override public void write(CaptureSession.Camera camera) { current = camera; changes++; }
    }

    private static void refuse(String code, Checked action) throws Exception {
        try {
            action.run();
        } catch (ClientFailure error) {
            check(error.code.equals(code), "Expected " + code + ", got " + error.code);
            return;
        }
        throw new AssertionError("Expected " + code);
    }

    private static void complete(CaptureSession session) {
        session.begin();
        check(!session.end(), "first settle frame");
        session.begin();
        check(!session.end(), "second settle frame");
        session.begin();
        check(session.end(), "third frame sampled");
    }

    private static void hotbar() throws Exception {
        int examined = 0;
        for (int current = 0; current < 9; current++) {
            for (int mask = 0; mask < 511; mask++) {
                int chosen = HotbarPlan.select(current, mask, false, false, false, false);
                int expected = (mask & 1 << current) == 0 ? current : Integer.numberOfTrailingZeros(~mask);
                if (chosen != expected || chosen < 0 || chosen > 8 || (mask & 1 << chosen) != 0) {
                    throw new AssertionError("Invalid hotbar selection");
                }
                examined++;
            }
        }
        check(examined == 9 * 511, "every non-full hotbar state");
        refuse("NO_EMPTY_HOTBAR", () -> HotbarPlan.select(0, 511, false, false, false, false));
        refuse("HOTBAR_CHANGED", () -> HotbarPlan.select(-1, 0, false, false, false, false));
        refuse("HOTBAR_CHANGED", () -> HotbarPlan.select(9, 0, false, false, false, false));
        refuse("HOTBAR_CHANGED", () -> HotbarPlan.select(0, 512, false, false, false, false));
        refuse("UNSAFE_WINDOW", () -> HotbarPlan.select(0, 1, true, false, false, false));
        refuse("UNSAFE_WINDOW", () -> HotbarPlan.select(0, 1, false, true, false, false));
        refuse("UNSAFE_WINDOW", () -> HotbarPlan.select(0, 1, false, false, true, false));
        refuse("UNSAFE_WINDOW", () -> HotbarPlan.select(0, 1, false, false, false, true));
    }

    private static void parallel() throws Exception {
        check(ParallelChecks.distinct("viewer", "viewer2"), "paired actors");
        check(ParallelChecks.distinct("viewer2", "viewer"), "reversed actors");
        check(!ParallelChecks.distinct("viewer", "viewer"), "repeated actor");
        check(!ParallelChecks.distinct("viewer", "alice"), "unsupported actor");
        check(ParallelChecks.overlap(100, 400, 105, 250, 150, 360) == 100, "partial overlap");
        check(ParallelChecks.overlap(100, 400, 130, 210, 110, 340) == 80, "enclosed overlap");
        refuse("NO_FRAME_OVERLAP", () -> ParallelChecks.overlap(100, 400, 120, 150, 150, 330));
        refuse("NO_FRAME_OVERLAP", () -> ParallelChecks.overlap(100, 400, 110, 320, 90, 330));
        refuse("NO_FRAME_OVERLAP", () -> ParallelChecks.overlap(100, 400, 110, 320, 120, 430));
        int[] baseline = {4, 7, 1};
        check(ParallelChecks.winner(baseline, new int[]{5, 7, 0}) == 0, "winner A");
        check(ParallelChecks.winner(baseline, new int[]{4, 8, 0}) == 1, "winner B");
        for (int[] invalid : new int[][]{{4,7,0}, {5,8,0}, {4,7,1}, {5,7,1}, {3,9,0}}) {
            refuse("TRANSFER_UNCONFIRMED", () -> ParallelChecks.winner(baseline, invalid));
        }
        ParallelChecks.Ticks times = new ParallelChecks.Ticks();
        refuse("TICK_TIMING", times::report);
        refuse("TICK_TIMING", () -> times.add(0));
        for (int i = 1; i <= 201; i++) times.add(i * 1000000L);
        JsonObject stats = times.report();
        check(stats.get("samples").getAsInt() == 201, "server tick count");
        check(stats.get("meanMspt").getAsDouble() == 101, "mean server cost");
        check(stats.get("p95Mspt").getAsDouble() == 191, "server P95");
        check(stats.get("maxMspt").getAsDouble() == 201, "largest server cost");
    }

    private static void disconnect() throws Exception {
        for (String op : new String[]{"assert.equal", "assert.range", "assert.total", "assert.delta"}) {
            check(DisconnectPlan.allowedAfter(op), "read-only check after logout");
        }
        for (String op : new String[]{"assert.unknown", "client.pose", "fault.disconnect", "world.set"}) {
            check(!DisconnectPlan.allowedAfter(op), "reject additional world or client work after logout");
        }
        Object first = new Object();
        String label = DisconnectPlan.label(first);
        check(label.equals(DisconnectPlan.label(first)) && !label.equals(DisconnectPlan.label(new Object())),
                "labels follow connections, not player names");
        check(java.util.UUID.fromString(label).version() == 4, "synthetic observation label");
        reject(() -> DisconnectPlan.label(null));
        String uuid = "5c600f7e-4923-3064-94cd-f39f84421167";
        String[] roster = {"viewer"};
        DisconnectPlan.owner("viewer", uuid, true, roster, 1);
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer2", uuid, true, roster, 1));
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer", label, true, roster, 1));
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer", uuid, false, roster, 1));
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer", uuid, true, new String[]{"viewer2"}, 1));
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer", uuid, true, new String[]{"viewer","viewer2"}, 1));
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer", uuid, true, roster, 0));
        refuse("PERMISSION_DENIED", () -> DisconnectPlan.owner("viewer", uuid, true, roster, 2));
        JsonObject consent = new JsonObject();
        consent.addProperty("authorized", true);
        consent.addProperty("clientTick", 33);
        consent.addProperty("worldTick", 97);
        DisconnectPlan plan = new DisconnectPlan(50);
        refuse("CLIENT_SEQUENCE", () -> plan.observe(51, false, false, 0, true));
        refuse("PERMISSION_DENIED", () -> plan.authorize(51, null));
        refuse("PERMISSION_DENIED", () -> plan.authorize(51, consent));
        consent.addProperty("idle", "true");
        refuse("PERMISSION_DENIED", () -> plan.authorize(51, consent));
        consent.addProperty("idle", true);
        consent.addProperty("authorized", 1);
        refuse("PERMISSION_DENIED", () -> plan.authorize(51, consent));
        consent.addProperty("authorized", true);
        consent.addProperty("worldTick", 3.5);
        refuse("CLIENT_PROTOCOL", () -> plan.authorize(51, consent));
        consent.addProperty("worldTick", 97);
        consent.addProperty("ignored", "do not retain");
        refuse("CLIENT_TIMEOUT", () -> new DisconnectPlan(50).authorize(150, consent));
        refuse("PERMISSION_DENIED", () -> plan.authorize(50, consent));
        check(plan.requestedTick() == -1, "refused authorizations leave no disconnect intent");
        check(!plan.authorize(51, consent).has("ignored") && plan.requestedTick() == 51,
                "bounded disconnect receipt");
        refuse("CLIENT_SEQUENCE", () -> plan.authorize(52, consent));
        refuse("CLIENT_SEQUENCE", () -> plan.observe(51, false, false, 0, true));
        check(!plan.observe(52, true, false, 1, true), "closed channel alone is insufficient");
        check(!plan.observe(53, false, false, 0, false), "absence alone is insufficient");
        check(plan.observe(54, false, false, 0, true), "confirmed leave");
        refuse("CLIENT_SEQUENCE", () -> plan.observe(55, false, false, 0, true));
        DisconnectPlan stale = new DisconnectPlan(50);
        stale.authorize(51, consent);
        refuse("CLIENT_RECONNECTED", () -> stale.observe(52, false, true, 1, true));
        refuse("CLIENT_RECONNECTED", () -> stale.observe(53, false, false, 1, true));
        refuse("DISCONNECT_UNCONFIRMED", () -> stale.observe(152, false, false, 0, true));
    }

    private static void timeline() throws Exception {
        reject(() -> new TickHistory(100000));
        TickHistory series = new TickHistory(TickHistory.SERVER_ROWS);
        JsonObject state = new JsonObject();
        state.addProperty("windowId", 1);
        check(series.latest() == null, "empty history");
        series.add(10, 52, state);
        JsonObject saved = series.latest();
        for (int tick = 11; tick <= 210; tick++) {
            JsonObject same = new JsonObject();
            same.addProperty("windowId", 1);
            series.add(tick, 50 + tick, same);
        }
        check(saved.get("last").getAsLong() == 10, "earlier progress snapshot stays detached");
        check(series.latest().get("last").getAsLong() == 210 && series.latest().get("worldLast").getAsLong() == 260
                && series.snapshot().getAsJsonArray("runs").size() == 1, "unchanged END ticks compress");
        reject(() -> series.add(210, 261, state));
        reject(() -> series.add(209, 262, state));
        for (int max : new int[]{TickHistory.CLIENT_ROWS, TickHistory.SERVER_ROWS}) {
            TickHistory history = new TickHistory(max);
            long first = Long.MAX_VALUE - 1000;
            for (int i = 0; i < 200; i++) {
                JsonObject observation = new JsonObject();
                observation.addProperty("windowId", 255);
                observation.addProperty("playerStone", 2304);
                observation.addProperty("slot0", i / 2 % 2);
                observation.addProperty("cachedSlot0", -1);
                observation.addProperty("cursorOccupied", false);
                observation.addProperty("chestGui", true);
                observation.addProperty("canClick", false);
                observation.addProperty("guiInits", 0);
                history.add(first + i, first - i, observation);
            }
            JsonObject snapshot = history.snapshot();
            check(snapshot.get("samples").getAsInt() == 200 && snapshot.get("omittedTicks").getAsInt() == 200 - max * 2
                    && snapshot.getAsJsonArray("runs").size() == max, "bounded alternating history");
            check(snapshot.getAsJsonArray("runs").get(max/2 - 1).getAsJsonObject().get("last").getAsLong() == first + max - 1
                    && snapshot.getAsJsonArray("runs").get(max/2).getAsJsonObject().get("first").getAsLong() == first + 200 - max
                    && history.latest().get("last").getAsLong() == first + 199, "retain head and tail");
            JsonObject trace = new JsonObject();
            trace.addProperty("acceptedTick", first);
            trace.addProperty("replyTick", first + 199);
            trace.add("observations", snapshot);
            JsonObject reply = new JsonObject();
            reply.add("trace", trace);
            if (max == TickHistory.CLIENT_ROWS) {
                check(Wire.encode(reply).length < Wire.MAX_BYTES / 3, "trace leaves room for result envelope");
                check(TickHistory.validTrace(Wire.decode(Wire.encode(reply)).get("trace")), "exact wire round trip");
                trace.addProperty("arbitrary", 100);
                check(!TickHistory.validTrace(trace), "reject unknown trace fields");
                trace.remove("arbitrary");
                trace.addProperty("replyTick", "untrusted output");
                check(!TickHistory.validTrace(trace), "reject arbitrary text");
                trace.addProperty("replyTick", 1.5);
                check(!TickHistory.validTrace(trace), "reject fractional ticks");
            } else check(!TickHistory.validTrace(trace), "refuse oversized client runs");
        }
    }

    private static void capture() throws Exception {
        TestSettings settings = new TestSettings(false, 0, 76.5F);
        JsonObject world = new JsonObject();
        refuse("PERMISSION_DENIED", () -> new CaptureSession(world, false, settings));
        CaptureSession first = new CaptureSession(world, true, settings);
        first.checkTarget(true, false, false, 0, false);
        refuse("CAPTURE_PRIVATE", () -> first.checkTarget(false, false, false, 0, true));
        refuse("CAPTURE_PRIVATE", () -> first.checkTarget(true, true, false, 0, true));
        complete(first);
        check(settings.read().matches(new CaptureSession.Camera(true, 0, 76.5F)), "legacy world settings");
        first.close();
        first.close();
        check(settings.changes == 2 && !settings.read().hudHidden, "single restore");
        JsonObject metadata = new JsonObject();
        first.annotate(metadata);
        check(!metadata.get("gui").getAsBoolean() && metadata.get("windowId").getAsInt() == 0
                && metadata.get("restored").getAsBoolean() && metadata.get("settledFrames").getAsInt() == 2,
                "legacy capture metadata");
        TestSettings original = new TestSettings(true, 2, 91.25F);
        refuse("CAPTURE_PRIVATE", () -> new CaptureSession(world, true, original).begin());
        for (int view : new int[]{0, 1, 2}) {
            for (int fov : new int[]{30, 40, 70, 110}) {
                world.addProperty("thirdPerson", view);
                world.addProperty("fov", fov);
                try (CaptureSession session = new CaptureSession(world, true, original)) {
                    complete(session);
                    check(original.read().matches(new CaptureSession.Camera(true, view, fov)), "explicit camera");
                }
                check(original.read().matches(new CaptureSession.Camera(true, 2, 91.25F)), "exact previous camera");
            }
        }
        try (CaptureSession cancelled = new CaptureSession(world, true, settings)) {
            cancelled.begin();
            check(settings.read().fov == 110 && settings.read().perspective == 2, "temporary settings");
        }
        check(settings.read().matches(new CaptureSession.Camera(false, 0, 76.5F)), "cancel restores settings");
        refuse("CAMERA_MOVED", () -> {
            try (CaptureSession session = new CaptureSession(world, true, settings)) {
                session.begin();
                settings.write(new CaptureSession.Camera(false, 1, 90F));
                session.end();
            }
        });
        check(settings.read().matches(new CaptureSession.Camera(false, 0, 76.5F)), "failure restores settings");
        refuse("CAPTURE_PRIVATE", () -> {
            try (CaptureSession session = new CaptureSession(world, true, settings)) {
                session.begin();
                session.checkTarget(true, true, false, 0, true);
            }
        });
        check(settings.read().matches(new CaptureSession.Camera(false, 0, 76.5F)), "screen change restores settings");

        JsonObject gui = new JsonObject();
        gui.addProperty("gui", true);
        gui.addProperty("windowId", 7);
        refuse("PERMISSION_DENIED", () -> new CaptureSession(gui, false, settings));
        int oldChanges = original.changes;
        CaptureSession window = new CaptureSession(gui, true, original);
        refuse("CAPTURE_PRIVATE", () -> window.checkTarget(true, false, false, 0, true));
        refuse("CAPTURE_PRIVATE", () -> window.checkTarget(true, true, false, 7, true));
        refuse("CAPTURE_PRIVATE", () -> window.checkTarget(true, true, true, 6, true));
        refuse("CAPTURE_PRIVATE", () -> window.checkTarget(true, true, true, 7, false));
        window.checkTarget(true, true, true, 7, true);
        complete(window);
        window.close();
        check(oldChanges == original.changes, "GUI without settings writes");
        JsonObject info = new JsonObject();
        window.annotate(info);
        check(info.get("gui").getAsBoolean() && info.get("windowId").getAsInt() == 7,
                "controlled window metadata");

        for (String invalid : new String[]{"{\"gui\":true}", "{\"gui\":true,\"windowId\":0}",
                "{\"gui\":true,\"windowId\":1,\"fov\":70}", "{\"gui\":true,\"windowId\":1,\"thirdPerson\":0}",
                "{\"gui\":\"true\"}", "{\"gui\":null}", "{\"fov\":29}", "{\"fov\":111}",
                "{\"fov\":40.5}", "{\"thirdPerson\":-1}", "{\"thirdPerson\":3}", "{\"thirdPerson\":true}"}) {
            JsonObject step = Wire.decode(invalid.getBytes(StandardCharsets.UTF_8));
            refuse("INVALID_ARGUMENT", () -> new CaptureSession(step, true, settings));
        }
    }

    private static void png(Path root) throws Exception {
        Files.createDirectories(root.resolve("runs/demo.task"));
        int[] pixels = {0x112233, 0x445566, 0xFFFFFF, 0xFF0000};
        JsonObject data = PngWriter.save(root, "demo.task", "capture", 2, 2, pixels);
        Path path = root.resolve("runs/demo.task/visual/capture.png");
        check("visual/capture.png".equals(data.get("path").getAsString()), "relative PNG path");
        check(data.get("sha256").getAsString().matches("[0-9a-f]{64}"), "digest");
        check(data.get("bytes").getAsLong() == Files.size(path), "size");
        BufferedImage image = ImageIO.read(path.toFile());
        check((image.getRGB(0, 0) & 0xFFFFFF) == 0xFFFFFF, "OpenGL top row");
        check((image.getRGB(1, 1) & 0xFFFFFF) == 0x445566, "OpenGL bottom row");
        reject(() -> PngWriter.save(root, "demo.task", "capture", 2, 2, new int[4]));
        reject(() -> PngWriter.save(root, "demo.task", "../escape", 2, 2, pixels));
        reject(() -> PngWriter.save(root, "demo/../bad", "x", 2, 2, pixels));
        reject(() -> PngWriter.save(root, "missing.task", "x", 2, 2, pixels));
        try (java.util.stream.Stream<Path> files = Files.list(path.getParent())) {
            check(files.count() == 1, "no partial exports");
        }
    }

    public static void main(String[] args) throws Exception {
        packets();
        extensions();
        frames();
        frameGate();
        FrameBarrierChecks.run();
        ChestSlotPageChecks.run();
        WorldEndChecks.run();
        parallel();
        disconnect();
        timeline();
        hotbar();
        capture();
        png(Paths.get(args[0]));
        System.out.println("MTB client offline checks passed: " + checks);
    }
}
