package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;
import mtb.core.Problem;

import static mtb.core.Json.*;

/** Cardinal BFS over full-block columns. Input is sampled on the game thread, never from a saved plan. */
final class WalkSearch {
    interface Reader {
        /** Return a classified cell or raise a Problem. Missing data must never be treated as air. */
        Cell read(int x, int y, int z);
    }

    static final class Cell {
        final String key;
        final int meta;
        final boolean solid;

        Cell(String key, int meta, boolean solid) {
            this.key = key;
            this.meta = meta;
            this.solid = solid;
        }
    }

    private static final class Point {
        final int x, y, z;

        Point(int[] xyz) { this(xyz[0], xyz[1], xyz[2]); }
        Point(int x, int y, int z) { this.x = x; this.y = y; this.z = z; }
        Point height(int dy) { return new Point(x, y + dy, z); }
        int[] xyz() { return new int[] {x, y, z}; }

        @Override public int hashCode() { return (x * 1009 + z) * 257 + y; }
        @Override public boolean equals(Object other) {
            if (!(other instanceof Point)) return false;
            Point p = (Point) other;
            return p.x == x && p.y == y && p.z == z;
        }
    }

    private static final class Sample {
        long tick;
        final Cell cell;

        Sample(long tick, Cell cell) { this.tick = tick; this.cell = cell; }
    }

    private static final int[][] DIRECTIONS = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}};
    private final Reader reader;
    private final Point start, end;
    private final int maxNodes, maxStep, maxDrop;
    private final ArrayDeque<Point> frontier = new ArrayDeque<>();
    private final Map<Point, Point> parents = new HashMap<>();
    private final Map<Point, Sample> samples = new HashMap<>();
    private final ArrayDeque<Point> trace = new ArrayDeque<>();
    private final JsonArray path = new JsonArray();
    private Point cursor, previous;
    private Problem unknown;
    private JsonObject firstBlocked, firstForward;
    private long tick, firstTick;
    private int blocked, expanded, reads, unknownBranches, ascent, descent;
    private enum Phase { START, SEARCH, TRACE, CHECK }
    private Phase phase = Phase.START;

    WalkSearch(Reader reader, JsonObject request) {
        this.reader = reader;
        start = new Point(pos(request, "at"));
        end = new Point(pos(request, "end"));
        maxNodes = num(request, "maxNodes", 1024);
        maxStep = num(request, "maxStep", 0);
        maxDrop = num(request, "maxDrop", 0);
        if (maxStep < 0 || maxStep > 1 || maxDrop < 0 || maxDrop > 3 || maxNodes < 1 || maxNodes > 8192) {
            throw new Problem("INVALID_SCENARIO", "Expected maxStep 0..1, maxDrop 0..3, maxNodes 1..8192");
        }
        if (maxStep == 0 && maxDrop == 0 && start.y != end.y) {
            throw new Problem("UNSUPPORTED", "Different heights require maxStep or maxDrop", end.xyz());
        }
    }

    /** Cache within one tick only. Do not mix two different observations of the same block. */
    private Cell read(Point p) {
        Sample seen = samples.get(p);
        if (seen != null && seen.tick == tick) return seen.cell;
        Cell cell = reader.read(p.x, p.y, p.z);
        reads++;
        if (seen == null) samples.put(p, new Sample(tick, cell));
        else {
            if (seen.cell.solid != cell.solid || seen.cell.meta != cell.meta || !seen.cell.key.equals(cell.key)) {
                throw new Problem("TERRAIN_CHANGED", "Observed different block states during path search", p.xyz());
            }
            seen.tick = tick;
        }
        return cell;
    }

    private int distance(Point p) { return Math.abs(end.x - p.x) + Math.abs(end.z - p.z); }

    /** Preserve both the first rejected side branch and the first obstruction toward the goal. */
    private Point block(Point from, Point p, Cell actual, String kind, String reason) {
        return block(from, p, p, actual, kind, reason);
    }

    private Point block(Point from, Point toward, Point p, Cell actual, String kind, String reason) {
        blocked++;
        boolean forward = distance(toward) < distance(from);
        if (firstBlocked == null || (firstForward == null && forward)) {
            JsonObject detail = obj("kind", kind, "reason", reason, "xyz", p.xyz(), "from", from.xyz(),
                    "block", actual.key, "meta", actual.meta,
                    "expected", "support".equals(kind) ? "full_block" : "clear",
                    "actual", actual.solid ? "full_block" : "clear", "tick", tick);
            if (firstBlocked == null) firstBlocked = detail;
            if (forward) firstForward = detail;
        }
        return null;
    }

    /** A standing position uses one full supporting block, with feet and head unobstructed. */
    private Point standing(Point p) {
        Cell feet = read(p), head = read(p.height(1)), floor = read(p.height(-1));
        if (feet.solid) return block(p, p, feet, "collision", "FEET_COLLISION");
        if (head.solid) return block(p, p.height(1), head, "clearance", "HEAD_CLEARANCE");
        if (!floor.solid) return block(p, p.height(-1), floor, "support", "NO_SUPPORT");
        return p;
    }

    /** Examine one horizontal edge, including the swept volume above takeoff and through a drop. */
    private Point move(Point from, int x, int z) {
        Point next = new Point(x, from.y, z);
        Cell feet = read(next);
        if (feet.solid) {
            if (maxStep == 0) return block(from, next, feet, "collision", "STEP_LIMIT");
            Point above = from.height(2);
            Cell takeoff = read(above);
            if (takeoff.solid) return block(from, next, above, takeoff, "clearance", "RISE_CLEARANCE");
            Point upper = next.height(1);
            Cell upperFeet = read(upper);
            if (upperFeet.solid) return block(from, upper, upperFeet, "collision", "STEP_LIMIT");
            Cell head = read(upper.height(1));
            if (head.solid) return block(from, upper.height(1), head, "clearance", "HEAD_CLEARANCE");
            return upper;
        }

        Cell head = read(next.height(1));
        if (head.solid) return block(from, next.height(1), head, "clearance", "HEAD_CLEARANCE");
        // The first solid surface catches the player. Never skip a floor to reach a lower level.
        for (int drop = 0; ; drop++) {
            Point below = next.height(-1);
            Cell floor = read(below);
            if (floor.solid) return next;
            if (drop == maxDrop) {
                return block(from, below, floor, "support", maxDrop == 0 ? "NO_SUPPORT" : "DROP_LIMIT");
            }
            next = below;
        }
    }

    private void expand(Point from) {
        expanded++;
        // Check a directly adjacent goal before consuming a small node budget on side branches.
        int first = 0;
        if (distance(from) == 1) {
            if (end.x < from.x) first = 1;
            else if (end.z > from.z) first = 2;
            else if (end.z < from.z) first = 3;
        }
        for (int i = 0; i < DIRECTIONS.length; i++) {
            int[] dir = DIRECTIONS[(first + i) % DIRECTIONS.length];
            Point next;
            try {
                next = move(from, from.x + dir[0], from.z + dir[1]);
            } catch (Problem p) {
                // A proven alternate route is sufficient. An unexplored branch precludes a negative verdict.
                if (!"CHUNK_UNLOADED".equals(p.code) && !"OUT_OF_BOUNDS".equals(p.code)
                        && !"UNSUPPORTED_TERRAIN".equals(p.code)) throw p;
                if (unknown == null) unknown = p;
                unknownBranches++;
                continue;
            }
            if (next == null || parents.containsKey(next)) continue;
            if (parents.size() >= maxNodes) {
                throw new Problem("SEARCH_LIMIT", "Cannot determine reachability within maxNodes", next.xyz());
            }
            parents.put(next, from);
            if (next.equals(end)) {
                cursor = next;
                phase = Phase.TRACE;
                return;
            }
            frontier.addLast(next);
        }
    }

    private JsonObject result(boolean reachable) {
        JsonObject out = obj("reachable", reachable, "model", maxStep == 0 && maxDrop == 0 ? "level_grid" : "step_grid",
                "maxStep", maxStep, "maxDrop", maxDrop, "firstTick", firstTick, "lastTick", tick,
                "visited", parents.size(), "expanded", expanded, "reads", reads,
                "blocked", blocked, "unknownBranches", unknownBranches);
        if (reachable) {
            if (unknown != null) {
                out.add("firstUnknown", obj("code", unknown.code, "xyz", unknown.xyz));
            }
            out.add("path", path);
            out.addProperty("length", path.size() - 1);
            out.addProperty("ascent", ascent);
            out.addProperty("descent", descent);
        } else {
            JsonObject detail = firstForward != null ? firstForward : firstBlocked;
            if (detail == null) throw new Problem("INCOMPLETE_SEARCH", "No conclusive obstruction");
            out.add("xyz", detail.get("xyz"));
            out.add("firstDifference", detail);
            out.add("firstBlocked", firstBlocked);
        }
        return out;
    }

    private JsonObject work() {
        switch (phase) {
            case START:
                firstTick = tick;
                Point a = standing(start), b = standing(end);
                if (a == null || b == null) return result(false);
                parents.put(start, null);
                if (start.equals(end)) {
                    cursor = start;
                    phase = Phase.TRACE;
                } else {
                    frontier.addLast(start);
                    phase = Phase.SEARCH;
                }
                break;
            case SEARCH:
                if (frontier.isEmpty()) {
                    if (unknown != null) throw unknown;
                    return result(false);
                }
                expand(frontier.removeFirst());
                break;
            case TRACE:
                trace.addFirst(cursor);
                cursor = parents.get(cursor);
                if (cursor == null) phase = Phase.CHECK;
                break;
            case CHECK:
                Point p = trace.removeFirst();
                // Recheck the selected route. Trace reconstruction and JSON output are also tick-sliced.
                Point observed = previous == null ? standing(p) : move(previous, p.x, p.z);
                if (!p.equals(observed)) throw new Problem("TERRAIN_CHANGED", "Route changed while checking", p.xyz());
                if (previous != null) {
                    ascent += Math.max(0, p.y - previous.y);
                    descent += Math.max(0, previous.y - p.y);
                }
                previous = p;
                path.add(arr(p.x, p.y, p.z));
                if (trace.isEmpty()) return result(true);
                break;
            default: throw new AssertionError(phase);
        }
        return null;
    }

    JsonObject progress() {
        return obj("phase", phase.name(), "visited", parents.size(), "expanded", expanded,
                "reads", reads, "unknownBranches", unknownBranches, "checked", path.size());
    }

    JsonObject advance(long tick, int limit, long until) {
        this.tick = tick;
        try {
            do {
                JsonObject answer = work();
                if (answer != null) return answer;
            } while (--limit > 0 && System.nanoTime() - until < 0);
            return null;
        } catch (Problem failure) {
            failure.details.add("search", progress());
            throw failure;
        }
    }
}
