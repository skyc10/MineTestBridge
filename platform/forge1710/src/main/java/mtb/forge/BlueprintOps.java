package mtb.forge;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;
import static mtb.forge.BlueprintPalette.AIR;
import static mtb.forge.BlueprintPalette.PRESERVE;
import static mtb.forge.BlueprintPalette.UNLOADED;

import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import net.minecraft.server.MinecraftServer;
import net.minecraft.util.AxisAlignedBB;
import mtb.blueprint.BlueprintContract;
import mtb.blueprint.DifferenceLog;
import mtb.blueprint.Placement;
import mtb.blueprint.VoxelPlan;
import mtb.core.Problem;

/** One instance per task. Handles native fixture writes and independent, tick-sliced world scans. */
public final class BlueprintOps {
    private final Map<String, Placement> inputs = new HashMap<>();
    private final Map<String, int[]> captures = new HashMap<>();
    private BlueprintPalette palette;
    private Job job;

    public JsonObject execute(ForgeContext ctx, JsonObject step) {
        long start = System.nanoTime();
        if (palette == null) palette = new BlueprintPalette();
        if (job == null) job = new Job(ctx, step, start);
        if (!job.id.equals(step.get("id").getAsString())) throw invalid("Pending blueprint action");
        try {
            job.work(ctx, start);
        } catch (Problem p) {
            p.details.add("progress", obj("phase", job.phase.name(), "processed", job.position,
                    "placed", job.placed, "firstTick", job.firstTick, "lastTick", ctx.tick,
                    "throughputRequested", job.timing.slice.enabled, "sliceTargetUs", job.timing.slice.limitNs / 1000));
            throw p;
        }
        job.timing.record(System.nanoTime() - start);
        if (job.phase != Phase.DONE) return null;
        JsonObject result = job.result(ctx);
        inputs.put(job.id, job.placement);
        if (job.capture) captures.put(job.id, job.snapshot);
        job = null;
        return result;
    }

    public void close(ForgeContext ctx) {
        inputs.clear();
        captures.clear();
        job = null;
        palette = null;
    }

    private static Problem invalid(String message) { return new Problem("INVALID_BLUEPRINT", message); }
    private static boolean flag(JsonObject step, String key) {
        return step.has(key) && step.get(key).getAsBoolean();
    }

    private enum Phase { DECODE, LOAD, PREFLIGHT, PLACE, SCAN, DONE }

    private final class Job {
        final JsonObject step;
        final String id;
        final boolean build, capture, load, unchanged, clearance;
        final long firstTick;
        final Timing timing;
        final Map<Integer, int[]> counts = new HashMap<>();
        int countOverflow;
        Phase phase;
        Placement placement;
        VoxelPlan.Decoder decoder;
        BlueprintPalette.Resolved resolved;
        VoxelPlan.Cursor cursor;
        int[] snapshot;
        DifferenceLog differences;
        int chunks, targetCells, position, placed, matched, ignored, nonAir;
        int lastProgress = -1;

        Job(ForgeContext ctx, JsonObject step, long start) {
            this.step = step;
            id = step.get("id").getAsString();
            firstTick = ctx.tick;
            timing = new Timing(start);
            String op = step.get("op").getAsString();
            build = "blueprint.build".equals(op);
            capture = "blueprint.capture".equals(op);
            if (!build && !capture && !"blueprint.verify".equals(op)) throw invalid("Unsupported blueprint action");
            if (build && !ctx.allowed(ctx.actorId)) throw new Problem("PERMISSION_DENIED", "Actor cannot prepare fixtures");
            load = step.has("load") ? flag(step, "load") : build;
            unchanged = flag(step, "unchanged");
            clearance = flag(step, "clearance");
            if (step.has("plan") == step.has("source")) throw invalid("Supply exactly one plan or source");
            if (step.has("plan")) {
                decoder = new VoxelPlan.Decoder(step.getAsJsonObject("plan"));
                phase = Phase.DECODE;
            } else {
                Placement source = inputs.get(step.get("source").getAsString());
                if (source == null) throw invalid("Unknown blueprint source");
                prepare(ctx, source.plan, source);
            }
        }

        void prepare(ForgeContext ctx, VoxelPlan plan, Placement source) {
            Placement p = placement = BlueprintContract.resolve(step, plan, source);
            if (step.has("baseline")) {
                String before = step.get("baseline").getAsString();
                snapshot = captures.get(before);
                if (snapshot == null || !p.sameCells(inputs.get(before))) {
                    throw invalid("Baseline must capture the same source, position and transform");
                }
            }

            // Validate the entire rectangular footprint and reserve all distinct chunks before any load or write.
            p.reserve(ctx::check);
            chunks = p.chunkCount();
            targetCells = build ? plan.specified() : plan.volume;
            ctx.charge(targetCells);
            resolved = palette.new Resolved(ctx, p, build);
            if (build && step.has("supply")) {
                JsonArray supply = VoxelPlan.array(step.get("supply"), plan.materials(), plan.materials(), "supply");
                for (int i = 0; i < plan.materials(); i++) {
                    int available = VoxelPlan.integer(supply.get(i), 0, Integer.MAX_VALUE, "supply");
                    if (resolved.states[i] != AIR && available < plan.count(i)) {
                        int offset = plan.occurrence(i, available);
                        int x = plan.x(offset), z = plan.z(offset);
                        Problem failure = new Problem("MATERIAL_SHORTAGE", "Insufficient fixture allowance",
                                p.x(x, z), p.y(plan.y(offset)), p.z(x, z));
                        failure.details.addProperty("material", palette.display(resolved.states[i]));
                        failure.details.addProperty("required", plan.count(i));
                        failure.details.addProperty("available", available);
                        throw failure;
                    }
                }
            }
            if (capture) snapshot = new int[plan.volume];
            if (!build && !capture) {
                int skip = step.has("offset") ? VoxelPlan.integer(step.get("offset"), 0, plan.volume, "offset") : 0;
                differences = new DifferenceLog(plan, palette::display, skip);
            }
            cursor = plan.new Cursor(build);
            begin(load ? Phase.LOAD : build ? Phase.PREFLIGHT : Phase.SCAN);
        }

        void begin(Phase next) {
            phase = next;
            position = 0;
            lastProgress = -1;
        }

        void work(ForgeContext ctx, long start) {
            BlueprintSlice slice = timing.slice;
            MinecraftServer server = MinecraftServer.getServer();
            long[] recent = server.tickTimeArray;
            int tick = server.getTickCounter();
            long previous = recent[Math.floorMod(tick - 1, recent.length)];
            long current = recent[Math.floorMod(tick, recent.length)];
            timing.previous(tick, previous, current, server.getCurrentPlayerCount());
            int work = 0, previousPlaced = placed;
            long segment = start;
            int visits = 0;
            long now;
            boolean more;
            do {
                Phase active = phase;
                switch (phase) {
                    case DECODE:
                        decoder.advance();
                        position++;
                        if (position == decoder.size()) {
                            prepare(ctx, decoder.result(), null);
                            decoder = null;
                        }
                        break;
                    case LOAD:
                        ctx.load(placement.chunkX(position), placement.minY, placement.chunkZ(position));
                        if (++position == chunks) begin(build ? Phase.PREFLIGHT : Phase.SCAN);
                        break;
                    case PREFLIGHT:
                    case PLACE:
                    case SCAN:
                        cell(ctx);
                        position++;
                        cursor.advance();
                        if (!cursor.hasCell()) {
                            if (phase == Phase.PREFLIGHT) {
                                cursor = placement.plan.new Cursor(true);
                                begin(Phase.PLACE);
                            } else {
                                phase = Phase.DONE;
                            }
                        }
                        break;
                    default: throw new IllegalStateException("Finished blueprint job");
                }
                work++;
                visits++;
                now = System.nanoTime();
                more = phase != Phase.DONE && slice.more(work, placed - previousPlaced, now - start);
                if (active != phase || !more) {
                    timing.segment(active, visits, now - segment);
                    visits = 0;
                    segment = now;
                }
            } while (more);
            timing.finish(work, placed - previousPlaced, now - start, phase == Phase.DONE);
            if (phase != Phase.DONE && (lastProgress < 0 || placed != previousPlaced || timing.slices % 10 == 0)) {
                int total = phase == Phase.DECODE ? decoder.size() : phase == Phase.LOAD ? chunks : targetCells;
                ctx.progress(obj("phase", phase.name(), "processed", position, "total", total, "placed", placed,
                        "throughputRequested", slice.enabled, "sliceTargetUs", slice.limitNs / 1000));
                lastProgress = position;
            }
        }

        void cell(ForgeContext ctx) {
            VoxelPlan plan = placement.plan;
            int offset = cursor.offset(), material = cursor.material();
            int lx = plan.x(offset), lz = plan.z(offset);
            int x = placement.x(lx, lz), y = placement.y(plan.y(offset)), z = placement.z(lx, lz);
            int actual = palette.read(ctx, x, y, z);
            if (actual == UNLOADED && (build || capture)) {
                throw new Problem("CHUNK_UNLOADED", "Incomplete blueprint region", x, y, z);
            }
            if (build) {
                prepareOrPlace(ctx, x, y, z, actual, material);
                return;
            }
            if (actual != UNLOADED) {
                addCount(actual);
                if (actual != AIR) nonAir++;
            }
            if (capture) {
                snapshot[offset] = actual;
                return;
            }
            int expected = material < 0 ? PRESERVE : resolved.states[material];
            if (unchanged) expected = snapshot[offset];
            else if (material < 0 && clearance) expected = AIR;
            else if (material < 0 && snapshot != null) expected = snapshot[offset];

            DifferenceLog.Kind kind;
            if (actual == UNLOADED) kind = DifferenceLog.Kind.UNLOADED;
            else if (expected == PRESERVE) { ignored++; return; }
            else if (expected == actual) { matched++; return; }
            else if (unchanged) kind = DifferenceLog.Kind.CHANGED;
            else if (material < 0 && !clearance) kind = DifferenceLog.Kind.PRESERVED;
            else if (expected == AIR) kind = DifferenceLog.Kind.EXTRA;
            else if (actual == AIR) kind = DifferenceLog.Kind.MISSING;
            else kind = DifferenceLog.Kind.WRONG;
            differences.add(kind, offset, x, y, z, expected, actual);
        }

        private void prepareOrPlace(ForgeContext ctx, int x, int y, int z, int actual, int material) {
            if (actual != AIR) {
                throw new Problem("OCCUPIED", "Native build will not overwrite " + palette.display(actual), x, y, z);
            }
            int expected = resolved.states[material];
            if (expected == AIR) return;
            if (!ctx.world.checkNoEntityCollision(AxisAlignedBB.getBoundingBox(x, y, z, x + 1, y + 1, z + 1))) {
                throw new Problem("COLLISION", "Entity intersects fixture", x, y, z);
            }
            if (phase == Phase.PREFLIGHT) return;
            // Recheck the target immediately before writing. Preconditions may change between ticks.
            if (!ctx.allowed(ctx.actorId)) throw new Problem("PERMISSION_DENIED", "Fixture permission revoked", x, y, z);
            if (!ctx.world.setBlock(x, y, z, resolved.blocks[material], resolved.metas[material], 2)) {
                throw new Problem("PLACEMENT_FAILED", "World rejected fixture write", x, y, z);
            }
            placed++;
            int after = palette.read(ctx, x, y, z);
            if (after != expected) {
                throw new Problem("PLACEMENT_FAILED", "Expected " + palette.display(expected)
                        + ", observed " + palette.display(after), x, y, z);
            }
            addCount(after);
        }

        private void addCount(int state) {
            int[] count = counts.get(state);
            if (count != null) count[0]++;
            else if (counts.size() < 512) counts.put(state, new int[] {1});
            else countOverflow++;
        }

        JsonObject result(ForgeContext ctx) {
            Placement p = placement;
            VoxelPlan plan = p.plan;
            JsonObject wanted = new JsonObject(), observed = new JsonObject();
            for (int i = 0; i < plan.materials(); i++) {
                if (resolved.states[i] != AIR) wanted.addProperty(palette.display(resolved.states[i]), plan.count(i));
            }
            for (Map.Entry<Integer, int[]> entry : counts.entrySet()) {
                observed.addProperty(palette.display(entry.getKey()), entry.getValue()[0]);
            }
            JsonObject result = obj("origin", arr(p.minX, p.minY, p.minZ), "size", p.size(),
                    "rotation", p.rotation, "mirror", p.mirror, "at", step.get("at"),
                    "coordinateSystem", "world_xyz", "volume", plan.volume, "chunkCount", chunks,
                    "solid", plan.specified() - resolved.air, "explicitAir", resolved.air,
                    "preserve", plan.volume - plan.specified(), "materials", wanted,
                    "observedMaterials", observed, "otherObserved", countOverflow,
                    "firstTick", firstTick, "lastTick", ctx.tick, "timing", timing.summary());
            if (p.anchor() != null) result.add("anchor", arr(p.anchor()[0], p.anchor()[1], p.anchor()[2]));
            if (plan.sourceSha256 != null) result.addProperty("sourceSha256", plan.sourceSha256);
            if (build) {
                result.addProperty("placed", placed);
                result.addProperty("path", "native_fixture");
                result.addProperty("beforeAir", targetCells);
            } else {
                result.addProperty("nonAir", nonAir);
                result.addProperty("scanned", targetCells);
                if (!capture) {
                    result.addProperty("comparison", unchanged ? "unchanged" : clearance ? "clearance"
                            : snapshot != null ? "plan_and_baseline" : "plan_only");
                    result.addProperty("matched", matched);
                    result.addProperty("ignoredPreserve", ignored);
                    differences.writeTo(result);
                }
            }
            return result;
        }
    }

    /** Timing covers this action's work, not whole server ticks or client frame times. */
    private static final class Timing {
        final long start;
        final BlueprintSlice slice = new BlueprintSlice(Boolean.getBoolean(BlueprintSlice.PROPERTY));
        final int[] visits = new int[Phase.values().length], segments = new int[Phase.values().length];
        final long[] nanos = new long[Phase.values().length];
        int limitedByTime, limitedByWrites, limitedByVisits, previousSamples, previousBusy;
        int priorCounter, loadSamples, busyLoad;
        long peakLoad;
        long previousPeak;
        int slices;
        long[] samples = new long[32];
        long peakUsed;
        Timing(long start) { this.start = start; }

        void previous(int counter, long ns, long current, int players) {
            long work = slices > 0 ? samples[slices - 1] : 0L;
            long load = BlueprintSlice.load(ns, work, current, slices > 0 && counter == priorCounter + 1, players);
            priorCounter = counter;
            slice.begin(load);
            if (load > 0) {
                loadSamples++;
                peakLoad = Math.max(peakLoad, load);
                if (load >= 35_000_000L) busyLoad++;
            }
            if (ns <= 0) return;
            previousSamples++;
            previousPeak = Math.max(previousPeak, ns);
            if (ns >= 50_000_000L) previousBusy++;
        }

        void segment(Phase phase, int count, long elapsed) {
            visits[phase.ordinal()] += count;
            segments[phase.ordinal()]++;
            nanos[phase.ordinal()] += elapsed;
        }

        void finish(int work, int writes, long elapsed, boolean done) {
            if (done) return;
            if (work >= slice.cells) limitedByVisits++;
            if (writes >= BlueprintSlice.WRITE_LIMIT) limitedByWrites++;
            if (elapsed >= slice.limitNs) limitedByTime++;
        }

        void record(long elapsed) {
            if (slices == samples.length) samples = Arrays.copyOf(samples, slices * 2);
            samples[slices++] = elapsed;
            Runtime runtime = Runtime.getRuntime();
            peakUsed = Math.max(peakUsed, runtime.totalMemory() - runtime.freeMemory());
        }

        JsonObject summary() {
            Arrays.sort(samples, 0, slices);
            JsonObject phases = new JsonObject();
            for (Phase phase : Phase.values()) {
                int i = phase.ordinal();
                if (segments[i] > 0) phases.add(phase.name(), obj("segments", segments[i],
                        "visits", visits[i], "workUs", nanos[i] / 1000));
            }
            JsonObject result = obj("slices", slices, "wallMs", (System.nanoTime() - start) / 1000000,
                    "throughputRequested", slice.enabled, "widerSlices", slice.widerTicks,
                    "defaultSlices", slices - slice.widerTicks, "reductions", slice.reductions,
                    "limitedByTime", limitedByTime, "limitedByWrites", limitedByWrites,
                    "limitedByVisits", limitedByVisits, "phases", phases,
                    "workP50us", samples[(slices - 1) / 2] / 1000,
                    "workP95us", samples[(slices * 95 - 1) / 100] / 1000,
                    "peakWorkUs", samples[slices - 1] / 1000, "peakUsedHeapMiB", peakUsed / (1024 * 1024));
            result.add("priorServerTicks", obj("samples", previousSamples,
                    "atLeast50ms", previousBusy, "peakUs", previousPeak / 1000));
            result.add("sliceLoad", obj("samples", loadSamples, "atLeast35ms", busyLoad,
                    "peakUs", peakLoad / 1000, "missingOrIneligible", slices - loadSamples));
            return result;
        }
    }
}
