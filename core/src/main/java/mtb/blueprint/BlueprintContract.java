package mtb.blueprint;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import mtb.core.Budget;
import mtb.core.Json;

/**
 * Per-scenario preflight on immutable data. Check every rotated footprint before a preceding
 * fixture can mutate the world. The server still rechecks the world state at execution time.
 */
public final class BlueprintContract {
    private final Map<String, Placement> inputs = new HashMap<>();
    private final Set<String> captures = new HashSet<>();

    public void check(JsonObject step, Budget budget) {
        String id = step.get("id").getAsString();
        String op = step.get("op").getAsString();
        if (step.has("plan") == step.has("source")) throw VoxelPlan.invalid("Supply exactly one plan or source");
        Placement inherited = null;
        VoxelPlan plan;
        if (step.has("source")) {
            inherited = inputs.get(step.get("source").getAsString());
            if (inherited == null) throw VoxelPlan.invalid("Unknown blueprint source");
            plan = inherited.plan;
        } else {
            VoxelPlan.Decoder decoder = new VoxelPlan.Decoder(step.getAsJsonObject("plan"));
            while (decoder.position() < decoder.size()) decoder.advance();
            plan = decoder.result();
        }
        Placement placement = resolve(step, plan, inherited);
        if (step.has("baseline")) {
            String baseline = step.get("baseline").getAsString();
            if (!captures.contains(baseline) || !placement.sameCells(inputs.get(baseline))) {
                throw VoxelPlan.invalid("Baseline must capture the same source, position and transform");
            }
        }
        placement.reserve(budget::check);
        budget.charge("blueprint.build".equals(op) ? plan.specified() : plan.volume);
        inputs.put(id, placement);
        if ("blueprint.capture".equals(op)) captures.add(id);
    }

    /** Also used by the platform after resolving its per-task source reference. */
    public static Placement resolve(JsonObject step, VoxelPlan plan, Placement inherited) {
        int[] anchor = inherited == null ? null : inherited.anchor();
        if (step.has("anchor")) {
            JsonArray a = VoxelPlan.array(step.get("anchor"), 3, 3, "anchor");
            anchor = new int[3];
            for (int i = 0; i < 3; i++) anchor[i] = VoxelPlan.integer(a.get(i), 0, 4095, "anchor");
        }
        int rotation = Json.num(step, "rotation", inherited == null ? 0 : inherited.rotation);
        String mirror = Json.str(step, "mirror", inherited == null ? "none" : inherited.mirror);
        if (step.has("supply")) {
            JsonArray a = VoxelPlan.array(step.get("supply"), plan.materials(), plan.materials(), "supply");
            for (int i = 0; i < a.size(); i++) VoxelPlan.integer(a.get(i), 0, Integer.MAX_VALUE, "supply");
        }
        if (step.has("offset")) VoxelPlan.integer(step.get("offset"), 0, plan.volume, "offset");
        if (Json.flag(step, "unchanged") && (!step.has("baseline") || Json.flag(step, "clearance"))) {
            throw VoxelPlan.invalid("unchanged requires baseline and excludes clearance");
        }
        return new Placement(plan, Json.pos(step, "at"), anchor, rotation, mirror);
    }
}
