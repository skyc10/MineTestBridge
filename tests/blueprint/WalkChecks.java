package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.HashMap;
import java.util.Map;
import mtb.core.Json;
import mtb.core.Problem;

import static mtb.core.Json.*;

/** Offline observation vectors only. An in-memory grid exercises the production search, not Forge. */
public final class WalkChecks {
    private static final WalkSearch.Cell OPEN = new WalkSearch.Cell("minecraft:air", 0, false);
    private static final WalkSearch.Cell STONE = new WalkSearch.Cell("minecraft:stone", 0, true);

    private static final class Grid implements WalkSearch.Reader {
        final Map<String, WalkSearch.Cell> blocks = new HashMap<>();
        final Map<String, String> errors = new HashMap<>();
        int reads;

        private static String key(int x, int y, int z) { return x + "/" + y + "/" + z; }

        Grid set(int x, int y, int z, WalkSearch.Cell cell) {
            blocks.put(key(x, y, z), cell);
            return this;
        }

        Grid floor(int x, int y, int z) { return set(x, y, z, STONE); }

        Grid error(int x, int y, int z, String code) {
            errors.put(key(x, y, z), code);
            return this;
        }

        @Override public WalkSearch.Cell read(int x, int y, int z) {
            reads++;
            String address = key(x, y, z), error = errors.get(address);
            if (error != null) throw new Problem(error, "synthetic unavailable cell", x, y, z);
            return blocks.getOrDefault(address, OPEN);
        }

        void runs(JsonArray rows, int[] base) {
            for (JsonElement row : rows) {
                JsonArray r = row.getAsJsonArray();
                for (int i = 0; i < r.get(3).getAsInt(); i++) {
                    floor(base[0] + r.get(2).getAsInt() + i, base[1] + r.get(0).getAsInt(),
                            base[2] + r.get(1).getAsInt());
                }
            }
        }
    }

    private static void check(boolean ok, String detail) {
        if (!ok) throw new AssertionError(detail);
    }

    private static void fails(String code, Runnable callback) {
        try {
            callback.run();
        } catch (Problem p) {
            check(code.equals(p.code), "expected " + code + ", got " + p.code);
            check(!p.details.has("reachable"), "false negative on incomplete data");
            return;
        }
        throw new AssertionError("Expected incomplete search with " + code);
    }

    private static JsonObject fromTo(int x, int y, int z, int a, int b, int c, int step, int drop) {
        return obj("at", arr(x, y, z), "end", arr(a, b, c), "maxStep", step, "maxDrop", drop);
    }

    private static JsonObject run(Grid grid, JsonObject request) {
        WalkSearch search = new WalkSearch(grid, request);
        for (long tick = 1; tick <= 65536; tick++) {
            JsonObject result = search.advance(tick, 16, System.nanoTime() + 2_000_000);
            if (result != null) return result;
        }
        throw new AssertionError("search failed to terminate");
    }

    private static void blocked(JsonObject result, String reason, int x, int y, int z) {
        check(!result.get("reachable").getAsBoolean(), "unexpected path " + result);
        JsonObject detail = result.getAsJsonObject("firstDifference");
        check(reason.equals(detail.get("reason").getAsString()), "unexpected blocker " + result);
        check(result.get("xyz").equals(arr(x, y, z)), "wrong coordinate " + result);
        check(detail.get("xyz").equals(result.get("xyz")), "mismatched detail");
    }

    private static void level() {
        Grid grid = new Grid();
        for (int i = -3; i <= 1; i++) grid.floor(i, 3, 5);
        JsonObject request = obj("at", arr(-3, 4, 5), "end", arr(1, 4, 5));
        JsonObject path = run(grid, request);
        check(path.get("reachable").getAsBoolean() && path.get("model").getAsString().equals("level_grid"), "level");
        check(path.get("length").getAsInt() == 4 && path.getAsJsonArray("path").get(4).equals(arr(1, 4, 5)), "end");
        grid.floor(-1, 4, 5);
        blocked(run(grid, request), "STEP_LIMIT", -1, 4, 5);
        grid.set(-1, 4, 5, OPEN).floor(-1, 5, 5);
        blocked(run(grid, request), "HEAD_CLEARANCE", -1, 5, 5);
        grid.set(-1, 5, 5, OPEN).set(-1, 3, 5, OPEN);
        blocked(run(grid, request), "NO_SUPPORT", -1, 3, 5);
        grid.floor(-1, 3, 5).floor(-3, 4, 5);
        blocked(run(grid, request), "FEET_COLLISION", -3, 4, 5);
        grid.set(-3, 4, 5, OPEN).floor(1, 5, 5);
        blocked(run(grid, request), "HEAD_CLEARANCE", 1, 5, 5);
        grid.set(1, 5, 5, OPEN).set(1, 3, 5, OPEN);
        blocked(run(grid, request), "NO_SUPPORT", 1, 3, 5);
        grid = new Grid().floor(0, 0, 0);
        JsonObject same = run(grid, fromTo(0, 1, 0, 0, 1, 0, 0, 0));
        check(same.getAsJsonArray("path").size() == 1 && same.get("length").getAsInt() == 0, "identity path");
    }

    private static void sweptVolume() {
        Grid grid = new Grid().floor(0, 1, 0).floor(1, 2, 0);
        JsonObject ascent = fromTo(0, 2, 0, 1, 3, 0, 1, 0);
        check(run(grid, ascent).get("ascent").getAsInt() == 1, "one full step");
        grid.floor(0, 4, 0);
        blocked(run(grid, ascent), "RISE_CLEARANCE", 0, 4, 0);
        grid.set(0, 4, 0, OPEN).floor(1, 4, 0);
        blocked(run(grid, ascent), "HEAD_CLEARANCE", 1, 4, 0);
        grid = new Grid().floor(0, 1, 0).floor(1, 2, 0).floor(1, 3, 0).floor(2, 1, 0);
        blocked(run(grid, fromTo(0, 2, 0, 2, 2, 0, 1, 2)), "STEP_LIMIT", 1, 3, 0);
        grid = new Grid().floor(0, 3, 0).floor(1, 0, 0);
        JsonObject fall = fromTo(0, 4, 0, 1, 1, 0, 0, 3);
        check(run(grid, fall).get("descent").getAsInt() == 3, "three block drop");
        blocked(run(grid, fromTo(0, 4, 0, 1, 1, 0, 0, 2)), "DROP_LIMIT", 1, 1, 0);
        grid.floor(1, 5, 0);
        blocked(run(grid, fall), "HEAD_CLEARANCE", 1, 5, 0);
        grid.set(1, 5, 0, OPEN).floor(1, 3, 0);
        check(!run(grid, fall).get("reachable").getAsBoolean(), "cannot fall through an intermediate floor");
        // Stacked walkable surfaces over the same X/Z must remain distinct vertices.
        grid = new Grid().floor(0, 0, 0).floor(1, 0, 0).floor(1, 1, 1).floor(0, 2, 1).floor(0, 3, 0);
        JsonObject stairs = run(grid, fromTo(0, 1, 0, 0, 4, 0, 1, 0));
        check(stairs.get("reachable").getAsBoolean() && stairs.get("length").getAsInt() == 4, "stacked surfaces");
        check(stairs.getAsJsonArray("path").get(4).equals(arr(0, 4, 0)), "upper landing");
        // The only way around a level wall is up and down along the side.
        grid = new Grid().floor(0, 0, 0).floor(1, 1, 0).floor(1, 2, 0).floor(2, 0, 0)
                .floor(0, 1, 1).floor(1, 1, 1).floor(2, 1, 1);
        JsonObject detour = run(grid, fromTo(0, 1, 0, 2, 1, 0, 1, 1));
        check(detour.get("length").getAsInt() == 4 && detour.get("ascent").getAsInt() == 1, "detour");
    }

    private static void boundaries() {
        JsonObject request = fromTo(0, 3, 0, 2, 3, 0, 1, 1);
        for (String code : new String[] {"CHUNK_UNLOADED", "OUT_OF_BOUNDS", "UNSUPPORTED_TERRAIN"}) {
            Grid gap = new Grid().floor(0, 2, 0).floor(2, 2, 0).error(1, 3, 0, code);
            fails(code, () -> run(gap, request));
            Grid endpoint = new Grid().floor(0, 2, 0).error(2, 2, 0, code);
            fails(code, () -> run(endpoint, request));
            Grid alternate = new Grid().floor(0, 2, 0).floor(1, 2, 0).floor(2, 2, 0).error(0, 3, 1, code);
            JsonObject known = run(alternate, request);
            check(known.get("reachable").getAsBoolean() && known.get("unknownBranches").getAsInt() == 1,
                    "an unknown side branch does not disprove a verified path");
            JsonObject first = known.getAsJsonObject("firstUnknown");
            check(code.equals(first.get("code").getAsString()) && first.get("xyz").equals(arr(0, 3, 1)),
                    "unknown branch detail");
        }
        Grid near = new Grid().floor(0, 2, 0).floor(1, 2, 0).floor(0, 2, -1);
        JsonObject tight = fromTo(0, 3, 0, 0, 3, -1, 0, 0);
        tight.addProperty("maxNodes", 2);
        check(run(near, tight).get("reachable").getAsBoolean(), "adjacent goal within budget");
        Grid limited = new Grid().floor(0, 2, 0).floor(1, 2, 0).floor(2, 2, 0);
        limited.error(1, 3, 0, "BUDGET_EXCEEDED");
        fails("BUDGET_EXCEEDED", () -> run(limited, request));
        limited.errors.clear();
        request.addProperty("maxNodes", 2);
        fails("SEARCH_LIMIT", () -> run(limited, request));
        request.addProperty("maxNodes", 3);
        check(run(limited, request).get("length").getAsInt() == 2, "exact search budget");
        request.addProperty("maxNodes", 8193);
        fails("INVALID_SCENARIO", () -> run(limited, request));
        fails("INVALID_SCENARIO", () -> run(limited, fromTo(0, 3, 0, 2, 3, 0, 2, 0)));
        fails("INVALID_SCENARIO", () -> run(limited, fromTo(0, 3, 0, 2, 3, 0, 1, 4)));
        fails("INVALID_SCENARIO", () -> run(limited, fromTo(0, 3, 0, 2, 3, 0, -1, 1)));
        fails("UNSUPPORTED", () -> run(limited, fromTo(0, 3, 0, 2, 4, 0, 0, 0)));
    }

    private static void yields() {
        Grid grid = new Grid().floor(0, 2, 0).floor(1, 2, 0);
        WalkSearch s = new WalkSearch(grid, fromTo(0, 3, 0, 1, 3, 0, 0, 0));
        check(s.advance(1, 128, System.nanoTime() - 1) == null, "time slice");
        check(s.progress().get("phase").getAsString().equals("SEARCH"), "reported phase");
        check(s.advance(2, 1, System.nanoTime() + 1_000_000) == null, "slice by node count");
        check(s.progress().get("phase").getAsString().equals("TRACE"), "trace yields");
        grid.floor(0, 3, 0);
        fails("TERRAIN_CHANGED", () -> {
            for (int i = 3; i < 10; i++) s.advance(i, 1, System.nanoTime() + 1_000_000);
        });
        Grid longLine = new Grid();
        for (int i = 0; i < 1024; i++) longLine.floor(i, 10, 4);
        JsonObject route = run(longLine, fromTo(0, 11, 4, 1023, 11, 4, 0, 0));
        check(route.get("length").getAsInt() == 1023 && route.get("lastTick").getAsLong() > 128, "long route");
    }

    private static void scene(String file) throws Exception {
        JsonObject scene = Json.parse(Files.readAllBytes(Paths.get(file)));
        Map<String, JsonObject> results = new HashMap<>();
        Grid grid = new Grid();
        int n = 0;
        for (JsonElement row : scene.getAsJsonArray("steps")) {
            JsonObject s = row.getAsJsonObject();
            String op = s.get("op").getAsString();
            if ("blueprint.build".equals(op)) {
                grid.runs(s.getAsJsonObject("plan").getAsJsonArray("runs"), pos(s, "at"));
            } else if ("fault.obstruct".equals(op) || "world.break".equals(op)) {
                int[] p = pos(s, "at");
                grid.set(p[0], p[1], p[2], op.equals("world.break") ? OPEN :
                        new WalkSearch.Cell(s.get("block").getAsString(), 0, true));
            } else if ("world.reachable".equals(op)) {
                results.put(s.get("id").getAsString(), run(grid, s));
            } else if ("assert.equal".equals(op)) {
                String[] parts = s.get("field").getAsString().split("\\.");
                JsonElement actual = results.get(parts[0]);
                if (actual == null) continue;
                for (int i = 1; i < parts.length; i++) {
                    actual = actual.isJsonArray() ? actual.getAsJsonArray().get(Integer.parseInt(parts[i]))
                            : actual.getAsJsonObject().get(parts[i]);
                }
                check(s.get("expected").equals(actual), "mismatch " + s + " actual " + actual);
                n++;
            }
        }
        check(n > 0 && grid.reads < scene.getAsJsonObject("limits").get("maxBlocks").getAsInt(),
                "scenario search budget");
        System.out.println("Walk observations checked: " + n);
    }

    private static void privateGrid(String data) throws Exception {
        JsonObject vector = Json.parse(Files.readAllBytes(Paths.get(data)));
        Grid grid = new Grid();
        grid.runs(vector.getAsJsonArray("runs"), new int[3]);
        JsonObject path = run(grid, vector.getAsJsonObject("request"));
        check(path.get("length").equals(vector.get("distance")), "unexpected bridge distance");
        check(path.get("ascent").equals(vector.get("rise")), "unexpected bridge rise");
        grid.floor(-5, 0, 0);
        JsonObject unreachable = run(grid, vector.getAsJsonObject("all"));
        check(!unreachable.get("reachable").getAsBoolean(), "floating destination");
        check(unreachable.get("visited").equals(vector.get("reachable")), "private cell count " + unreachable);
        System.out.println("Private standing positions: " + unreachable.get("visited"));
    }

    public static void main(String[] args) throws Exception {
        level();
        sweptVolume();
        boundaries();
        yields();
        for (String file : args) {
            if (file.endsWith("vector.json")) privateGrid(file);
            else scene(file);
        }
        System.out.println("Walk checks OK");
    }
}
