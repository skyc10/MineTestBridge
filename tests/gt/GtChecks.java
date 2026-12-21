package mtb.gt;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

import mtb.core.Contract;
import mtb.core.Json;
import mtb.core.Policy;
import mtb.core.Problem;
import mtb.forge.AdapterGuards;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;

/** Offline protocol and gate tests. No Minecraft bootstrap or world access. */
public final class GtChecks {
    private static int passed;
    private static Path root;

    private static void reject(String code, Runnable test) {
        try {
            test.run();
            throw new AssertionError("Expected " + code);
        } catch (Problem p) {
            if (!code.equals(p.code)) throw new AssertionError("Expected " + code + ", received " + p.code, p);
            passed++;
        }
    }

    private static JsonObject read(String path) throws IOException {
        return Json.parse(Files.readAllBytes(root.resolve(path)));
    }

    private static JsonObject scene(String name) throws IOException {
        return read("scenarios/gt/" + name + ".json");
    }

    public static void main(String[] args) throws IOException {
        root = Paths.get(args.length == 0 ? "." : args[0]);
        JsonObject gt = read("protocol/gt.json");
        Set<String> declared = new HashSet<>();
        for (Map.Entry<String,JsonElement> e : gt.entrySet()) declared.add(e.getKey());
        GtAdapter.register();
        AdapterGuards.verify(declared);
        if (Boolean.getBoolean("mtb.gt.fixture")) return;
        PortChecks.verify();
        JsonObject specs = read("protocol/base.json");
        for (Map.Entry<String,JsonElement> e : gt.entrySet()) specs.add(e.getKey(), e.getValue());
        for (Map.Entry<String,JsonElement> e : read("protocol/actors.json").entrySet())
            specs.add(e.getKey(), e.getValue());
        JsonObject config = obj("bounds", obj("min", arr(96, 100, 96), "max", arr(111, 130, 111)),
                "actors", arr(obj("id", "alice", "kinds", arr("server_actor"), "write", true)),
                "writable", arr(), "writes", true, "limits", Policy.CEILING);
        String session = "qa-session-01";
        Policy policy = new Policy(config, session, true);
        Set<String> all = new HashSet<>();
        for (Map.Entry<String,JsonElement> e : specs.entrySet()) all.add(e.getKey());
        Contract writable = new Contract(specs, all, policy);
        for (String name : Arrays.asList("discovery", "fixtures", "reload", "occupied", "forbidden",
                "ports", "ports-missing", "power", "power-occupied", "power-reload", "power-empty", "power-full", "power-full-reload",
                "power-trip", "power-logistics", "power-drain",
                "power-trip-reload", "power-logistics-reload", "power-drain-reload")) {
            writable.validate(scene(name), "gt-smoke." + name);
            passed++;
        }
        JsonObject install = scene("fixtures");
        String task = "gt-smoke.fixtures";
        Contract readOnly = new Contract(specs, all, new Policy(config, session, false));
        JsonObject batch = scene("power-logistics");
        batch.getAsJsonArray("steps").get(0).getAsJsonObject().addProperty("fullStack", true);
        reject("INVALID_SCENARIO", () -> writable.validate(batch, "gt-smoke.power-logistics"));
        for (String op : Arrays.asList("gt.powerCut", "gt.powerRestore")) {
            JsonObject fault = scene("power-trip");
            JsonObject action = obj("id","turn","op",op,"at",arr(104,116,104));
            fault.add("steps", arr(action));
            reject("PERMISSION_DENIED", () -> readOnly.validate(fault, "gt-smoke.power-trip"));
            action.addProperty("direction", "DOWN");
            reject("INVALID_SCENARIO", () -> writable.validate(fault, "gt-smoke.power-trip"));
        }
        JsonObject setup = scene("power-occupied");
        reject("PERMISSION_DENIED", () -> readOnly.validate(setup, "gt-smoke.power-occupied"));
        Set<String> noSetup = new HashSet<>(all);
        noSetup.remove("gt.powerSetup");
        Contract withoutSetup = new Contract(specs, noSetup, policy);
        reject("UNSUPPORTED", () -> withoutSetup.validate(setup, "gt-smoke.power-occupied"));
        withoutSetup.validate(scene("power-reload"), "gt-smoke.power-reload");
        JsonObject view = scene("power-reload");
        JsonObject probe = obj("id", "read", "op", "gt.powerRead", "at", arr(104, 112, 104));
        view.add("steps", arr(probe));
        readOnly.validate(view, "gt-smoke.power-reload");
        for (String key : Arrays.asList("energy", "charge", "machine", "slot", "nbt", "load", "actor")) {
            JsonObject setupStep = setup.getAsJsonArray("steps").get(0).getAsJsonObject();
            setupStep.addProperty(key, true);
            probe.addProperty(key, true);
            reject("INVALID_SCENARIO", () -> writable.validate(setup, "gt-smoke.power-occupied"));
            reject("INVALID_SCENARIO", () -> readOnly.validate(view, "gt-smoke.power-reload"));
            setupStep.remove(key);
            probe.remove(key);
        }
        reject("PERMISSION_DENIED", () -> readOnly.validate(install, task));
        readOnly.validate(scene("discovery"), "gt-smoke.discovery");
        passed++;
        JsonObject portScene = scene("ports");
        reject("PERMISSION_DENIED", () -> readOnly.validate(portScene, "gt-smoke.ports"));
        JsonObject port = obj("id", "sample", "op", "gt.ports", "at", arr(100, 120, 100));
        portScene.add("steps", arr(port));
        portScene.add("requires", arr("gt.ports"));
        readOnly.validate(portScene, "gt-smoke.ports");
        passed++;
        for (String key : Arrays.asList("side", "load", "machine", "slot", "energy", "nbt")) {
            port.addProperty(key, true);
            reject("INVALID_SCENARIO", () -> writable.validate(portScene, "gt-smoke.ports"));
            port.remove(key);
        }
        port.add("at", arr(95, 120, 100));
        reject("OUT_OF_BOUNDS", () -> writable.validate(portScene, "gt-smoke.ports"));
        port.add("at", arr(100, 120, 100));
        Set<String> noPorts = new HashSet<>(all);
        noPorts.remove("gt.ports");
        Contract oldGt = new Contract(specs, noPorts, policy);
        reject("UNSUPPORTED", () -> oldGt.validate(portScene, "gt-smoke.ports"));
        all.remove("gt.fixture");
        Contract disabled = new Contract(specs, all, policy);
        reject("UNSUPPORTED", () -> disabled.validate(install, task));
        JsonObject mutate = scene("fixtures");
        JsonObject first = mutate.getAsJsonArray("steps").get(0).getAsJsonObject();
        first.add("at", arr(112, 120, 100));
        reject("OUT_OF_BOUNDS", () -> writable.validate(mutate, task));
        first.add("at", arr(100, 120, 100));
        first.add("nbt", obj("mEU", 123));
        reject("INVALID_SCENARIO", () -> writable.validate(mutate, task));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "other")));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "machines", "namespace", "bad:prefix")));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "machines", "limit", 17)));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "maps", "offset", -1)));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "recipes")));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "recipes", "map", "any", "name", "any")));
        reject("INVALID_ARGUMENT", () -> new GtDiscovery(obj("kind", "maps", "map", "any")));
        reject("INVALID_ARGUMENT", () -> GtAdapter.number(obj("ticks", 201), "ticks", 0, 1, 200));
        System.out.println("GT offline contract and guards: " + passed + " checks, no game launched");
    }
}
