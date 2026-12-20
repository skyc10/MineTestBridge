package mtb.gtclient.server;

import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import mtb.core.Contract;
import mtb.core.Json;
import mtb.core.Policy;
import mtb.core.Problem;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;

/** Protocol and authorization evidence tests. No game, renderer or launcher required. */
public final class FurnaceChecks {
    private static final int[] AT = {100, 120, 100};
    private static final String SHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    private static int passed;

    private static void reject(String code, Runnable test) {
        try {
            test.run();
            throw new AssertionError("Expected " + code);
        } catch (Problem p) {
            if (!code.equals(p.code)) throw new AssertionError("Expected " + code + ", received " + p.code, p);
            if (code.startsWith("GT_") && !Arrays.equals(AT, p.xyz)) throw new AssertionError("Missing position");
            passed++;
        }
    }

    private static JsonObject baseline() {
        return obj("source", "gregtech.tile", "xyz", AT, "name", "basicmachine.e_furnace.tier.01",
                "block", "gregtech:gt.blockmachines", "energy", obj("stored", 0), "progress", obj("active", false),
                "inventory", obj("offset", 0, "hasMore", false, "size", 1,
                        "slots", arr(obj("slot", 0, "empty", true))));
    }

    private static JsonObject capture() {
        return obj("source", "network_client", "client", obj("gui", true, "screenClass", "GuiContainerWrapper",
                "windowId", 6, "restored", true, "settledFrames", 2,
                "image", obj("sha256", SHA, "path", "visual/gui.png", "bytes", 1024)),
                "server", obj("tick", 102, "windowId", 6));
    }

    private static void proofs() {
        JsonObject read = baseline();
        FurnaceProof.baseline(read, AT);
        passed++;
        reject("GT_BASELINE", () -> FurnaceProof.baseline(null, AT));
        reject("GT_BASELINE", () -> FurnaceProof.baseline(new JsonObject(), AT));
        for (String key : Arrays.asList("name", "block", "source", "xyz")) {
            JsonObject wrong = baseline();
            wrong.addProperty(key, "other");
            reject("GT_BASELINE", () -> FurnaceProof.baseline(wrong, AT));
        }
        read.add("xyz", arr(101, 120, 100));
        reject("GT_BASELINE", () -> FurnaceProof.baseline(read, AT));
        JsonObject power = baseline();
        power.getAsJsonObject("energy").addProperty("stored", 10);
        reject("GT_BASELINE", () -> FurnaceProof.baseline(power, AT));
        JsonObject active = baseline();
        active.getAsJsonObject("progress").addProperty("active", true);
        reject("GT_BASELINE", () -> FurnaceProof.baseline(active, AT));
        for (String key : Arrays.asList("size", "offset", "hasMore", "slots")) {
            JsonObject wrong = baseline();
            JsonObject inventory = wrong.getAsJsonObject("inventory");
            if ("hasMore".equals(key)) inventory.addProperty(key, true);
            else inventory.addProperty(key, 2);
            reject("GT_BASELINE", () -> FurnaceProof.baseline(wrong, AT));
        }
        JsonObject nonempty = baseline();
        nonempty.getAsJsonObject("inventory").add("slots", arr(obj("slot", 0, "empty", false)));
        reject("GT_BASELINE", () -> FurnaceProof.baseline(nonempty, AT));
        nonempty.getAsJsonObject("inventory").add("slots", arr(obj("slot", 1, "empty", true)));
        reject("GT_BASELINE", () -> FurnaceProof.baseline(nonempty, AT));
        nonempty.getAsJsonObject("inventory").add("slots", arr());
        nonempty.getAsJsonObject("inventory").addProperty("size", 0);
        reject("GT_BASELINE", () -> FurnaceProof.baseline(nonempty, AT));

        JsonObject image = capture();
        if (!SHA.equals(FurnaceProof.capture(image, "gui", 6, 100, 110, AT))) throw new AssertionError("Bad digest");
        passed++;
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(null, "gui", 6, 100, 110, AT));
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(image, "other", 6, 100, 110, AT));
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(image, "gui", 7, 100, 110, AT));
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(image, "gui", 6, 103, 110, AT));
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(image, "gui", 6, 100, 101, AT));
        for (String end : Arrays.asList("client", "server")) {
            JsonObject wrong = capture();
            wrong.getAsJsonObject(end).addProperty("windowId", 5);
            reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(wrong, "gui", 6, 100, 110, AT));
        }
        for (String key : Arrays.asList("screenClass", "gui", "image", "restored", "settledFrames")) {
            JsonObject wrong = capture();
            wrong.getAsJsonObject("client").addProperty(key, false);
            reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(wrong, "gui", 6, 100, 110, AT));
        }
        image.getAsJsonObject("client").getAsJsonObject("image").addProperty("sha256", "incomplete");
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(image, "gui", 6, 100, 110, AT));
        JsonObject missingBytes = capture();
        missingBytes.getAsJsonObject("client").getAsJsonObject("image").addProperty("bytes", 0);
        reject("GT_CAPTURE_MISMATCH", () -> FurnaceProof.capture(missingBytes, "gui", 6, 100, 110, AT));
    }

    public static void main(String[] args) throws IOException {
        proofs();
        Path root = Paths.get(args[0]);
        JsonObject specs = Json.parse(Files.readAllBytes(root.resolve("protocol/actions.json")));
        Set<String> all = new HashSet<>();
        specs.entrySet().forEach(e -> all.add(e.getKey()));
        String session = "qa-session-01";
        JsonObject config = obj("bounds", obj("min", arr(96, 100, 96), "max", arr(111, 130, 111)),
                "actors", arr(obj("id", "alice", "kinds", arr("server_actor"), "write", true),
                        obj("id", "viewer", "kinds", arr("real_client"), "write", true)),
                "writable", arr("minecraft:stone", "minecraft:glowstone"), "writes", true, "limits", Policy.CEILING);
        Policy policy = new Policy(config, session, true);
        Contract contract = new Contract(specs, all, policy);
        Path scenes = root.resolve("scenarios/gt-client");
        for (String name : Arrays.asList("setup", "stage", "furnace", "missing", "unowned")) {
            JsonObject scene = Json.parse(Files.readAllBytes(scenes.resolve(name + ".json")));
            contract.validate(scene, "gtview." + name);
            passed++;
        }
        JsonObject scene = Json.parse(Files.readAllBytes(scenes.resolve("missing.json")));
        String id = "gtview.missing";
        Contract readOnly = new Contract(specs, all, new Policy(config, session, false));
        reject("PERMISSION_DENIED", () -> readOnly.validate(scene, id));
        all.remove("gtclient.open");
        Contract disabled = new Contract(specs, all, policy);
        reject("UNSUPPORTED", () -> disabled.validate(scene, id));
        JsonObject open = scene.getAsJsonArray("steps").get(1).getAsJsonObject();
        open.add("at", arr(128, 120, 100));
        reject("OUT_OF_BOUNDS", () -> contract.validate(scene, id));
        open.add("at", arr(100, 120, 100));
        open.addProperty("reading", "../other");
        reject("INVALID_SCENARIO", () -> contract.validate(scene, id));
        open.addProperty("reading", "load");
        for (String forbidden : Arrays.asList("windowId", "path", "button", "slot", "nbt")) {
            open.addProperty(forbidden, 1);
            reject("INVALID_SCENARIO", () -> contract.validate(scene, id));
            open.remove(forbidden);
        }
        System.out.println("GT client offline evidence and protocol checks: " + passed + ", no game launched");
    }
}
