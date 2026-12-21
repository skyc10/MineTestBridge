package mtb.qz.client;

import club.heiqi.qz_architect.QzArchitect;
import club.heiqi.qz_architect.client.ClientRuntime;
import club.heiqi.qz_architect.client.SiteProjection;
import club.heiqi.qz_architect.core.construction.ConstructionIssue;
import club.heiqi.qz_architect.core.construction.ConstructionStatus;
import club.heiqi.qz_architect.core.construction.MaterialUsage;
import club.heiqi.qz_architect.core.construction.SiteReview;
import club.heiqi.qz_architect.core.instance.InstanceFacts;
import club.heiqi.qz_architect.core.instance.Materials;
import club.heiqi.qz_architect.core.library.BlueprintIdentity;
import club.heiqi.qz_architect.core.space.SpatialTransform;
import club.heiqi.qz_architect.core.tool.ToolSession;
import club.heiqi.qz_architect.proxy.ClientProxy;
import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.Arrays;
import java.util.UUID;
import mtb.client.api.ClientAction;
import mtb.client.api.ClientExtensions;
import mtb.client.api.ClientFailure;
import mtb.qz.SourceSlots;

/**
 * Runs only on the paired Minecraft client. Use the actual remote ToolSession, not
 * a model of its protocol. Advance each request once; wait for its own callbacks,
 * published server facts and (for construction) a terminal status.
 */
final class QzAction implements ClientAction {
    private static final Gson JSON = new Gson();
    private ClientRuntime runtime;
    private ToolSession session;
    private BlueprintIdentity card;
    private UUID instance, actor;
    private int[] size, basis;
    private long[] anchor;
    private SpatialTransform transform;
    private String op;
    private int phase, polls;
    private volatile ToolSession.Outcome<?> reply;
    private ToolSession.Query query;
    private ConstructionStatus previous;
    private final JsonArray timeline = new JsonArray();
    private int buildTicks, nextPercent;
    private boolean startedBuild;
    private long expectedRevision;
    private JsonArray expectedSlots, deposits;
    private Materials.Source[] sources;
    private boolean manual;
    private int pageSources;
    private long containerRevision, moved;
    private int depositIndex;

    static void register() {
        ClientExtensions.register("qz", QzAction::new, "qz.project", "qz.reopen",
                "qz.provision", "qz.prepare", "qz.construct", "qz.inspect", "qz.remove");
    }

    private static void require(boolean valid, String reason) {
        if (!valid) throw new ClientFailure("QZ_CLIENT_STATE", reason);
    }

    private static JsonObject object(Object... fields) {
        JsonObject out = new JsonObject();
        for (int i = 0; i < fields.length; i += 2)
            out.add((String) fields[i], JSON.toJsonTree(fields[i + 1]));
        return out;
    }

    private void begin(JsonObject command) {
        op = command.get("op").getAsString();
        String[] parts = command.get("identity").getAsString().split("/");
        require(parts.length == 2 && parts[1].matches("[a-f0-9]{64}"), "Invalid identity");
        byte[] hash = new byte[32];
        for (int i = 0; i < 32; ++i) hash[i] = (byte) Integer.parseInt(parts[1].substring(2*i, 2*i+2), 16);
        card = new BlueprintIdentity(UUID.fromString(parts[0]), hash);
        actor = UUID.fromString(command.get("actorUuid").getAsString());
        if (command.has("instance")) instance = UUID.fromString(command.get("instance").getAsString());
        size = JSON.fromJson(command.get("sizeXYZ"), int[].class);
        anchor = JSON.fromJson(command.get("worldAnchor"), long[].class);
        basis = JSON.fromJson(command.get("basis"), int[].class);
        transform = SpatialTransform.restore(size[0], size[1], size[2], anchor[0], anchor[1], anchor[2], basis);
        if (command.has("revision")) expectedRevision = command.get("revision").getAsLong();
        if ("qz.prepare".equals(op)) {
            manual = command.has("issuedSlots");
            require(manual != command.has("checkSlots"), "Expected exactly one supply method");
            expectedSlots = command.getAsJsonArray(manual ? "issuedSlots" : "checkSlots");
            require((!manual || expectedSlots.size() > 0) && expectedSlots.size() <= Materials.MAX_SOURCES,
                    "Invalid physical deposit batch");
        }
    }

    @Override public JsonObject execute(JsonObject command) {
        if (runtime == null) {
            runtime = ((ClientProxy) QzArchitect.proxy).clientRuntime();
            begin(command);
        }
        if (session == null) {
            ToolSession open = runtime.session();
            if (open == null || !open.ready() || runtime.remote() == null) return null;
            session = open;
        }
        require(runtime.session() == session && session.ready(), "Qz connection changed");
        if (reply != null && !reply.success()) {
            // Upstream errors can contain private paths. Preserve the operation, not a local path.
            String message = reply.error;
            if (message == null || message.length() > 160 || message.contains("/")
                    || message.contains("\\") || message.contains("\n") || message.contains("\r"))
                message = "Host reported an error. Inspect the isolated Qz log.";
            String stage = "";
            if ("qz.prepare".equals(op) || "qz.remove".equals(op)) {
                stage = phase == 1 ? " materials" : phase == 3 ? " fillMaterial"
                        : "qz.remove".equals(op) ? " remove" : " replenishMaterials";
            }
            throw new ClientFailure("QZ_HOST_REJECTED", op + stage + " " + message);
        }
        if ("qz.project".equals(op)) return project(command);
        if ("qz.reopen".equals(op)) {
            InstanceFacts facts = session.instances().find(instance);
            if (facts == null && ++polls < 120) return null;
            validate(facts, true);
            return preview(facts);
        }
        if ("qz.remove".equals(op) && phase == 2) {
            if (reply == null || session.instances().find(instance) != null) return null;
            return object("removed", true, "instance", instance.toString());
        }
        InstanceFacts facts = session.instances().find(instance);
        validate(facts, true);
        switch (op) {
            case "qz.provision": return object("authorized", !session.constructionBusy(instance));
            case "qz.prepare": return transfer(false);
            case "qz.remove": return transfer(true);
            case "qz.construct": return construct(facts);
            case "qz.inspect": return inspect(facts);
            default: throw new ClientFailure("UNSUPPORTED", "Unsupported Qz command");
        }
    }

    private void validate(InstanceFacts facts, boolean finalPosition) {
        require(facts != null && facts.id.equals(instance) && facts.owner.equals(actor) && facts.dimension == 0
                && facts.contentAvailable() && facts.content.equals(card) && facts.sizeX == size[0]
                && facts.sizeY == size[1] && facts.sizeZ == size[2], "Mismatch in Qz instance, card or owner");
        if (finalPosition) {
            require(expectedRevision == 0 || expectedRevision == facts.revision, "Qz revision changed");
            require(Arrays.equals(basis, facts.transform.basis()), "Qz orientation changed");
            for (SpatialTransform.Axis axis : SpatialTransform.Axis.values()) {
                require(facts.transform.anchor(axis) == anchor[axis.ordinal()], "Qz position changed");
            }
        }
        require(!facts.construction.force && !facts.construction.retainConnections
                && facts.construction.initialContents.key() == 0, "Unsafe Qz construction options");
    }

    private JsonObject project(JsonObject command) {
        if (phase == 0) {
            require(runtime.remote().source(card) != null, "Card missing from paired Qz library");
            int[] min = JSON.fromJson(command.get("min"), int[].class);
            // Upward selection aligns the lower central cell. Rotation is an explicit Qz transform.
            long[] target = {min[0] + size[0] / 2L, min[1], min[2] + size[2] / 2L};
            session.place(card, 0, target, new double[]{0, 1, 0}, result -> reply = result);
            phase = 1;
            return null;
        }
        if (reply == null) return null;
        if (phase == 1) {
            InstanceFacts placed = (InstanceFacts) reply.value;
            instance = placed.id;
            validate(placed, false);
            if (session.instances().find(instance) == null) return null;
            reply = null;
            session.transform(instance, placed.revision, transform, result -> reply = result);
            phase = 2;
            return null;
        }
        InstanceFacts facts = session.instances().find(instance);
        if (facts == null || !Arrays.equals(facts.transform.basis(), basis)) return null;
        for (SpatialTransform.Axis axis : SpatialTransform.Axis.values()) {
            if (facts.transform.anchor(axis) != anchor[axis.ordinal()]) return null;
        }
        validate(facts, true);
        return preview(facts);
    }

    private JsonObject preview(InstanceFacts facts) {
        // UILib requires an active domain for reads as well as writes.
        final JsonObject[] result = new JsonObject[1];
        runtime.uiDomain().execute(() -> {
            runtime.workspace().select(instance);
            runtime.projection().start(instance);
            result[0] = previewInDomain(facts, runtime.projection());
        });
        return result[0];
    }

    private JsonObject previewInDomain(InstanceFacts facts, SiteProjection projection) {
        SiteProjection.Summary snapshot = projection.summary();
        boolean active = projection.active(instance) && snapshot != null;
        boolean sampled = active && snapshot.finished > 0;
        boolean failed = runtime.previewFailed(instance);
        // An off-camera or unloaded projection may be placed without any visible-cell samples.
        if (!sampled && !failed && ++polls < 160) return null;
        JsonObject result = object("instance", instance.toString(), "revision", facts.revision,
                "identity", facts.content.toString(), "placed", true, "projectionActive", active,
                "sampled", sampled, "previewFailed", failed, "basis", facts.transform.basis(),
                "worldAnchor", anchor, "sizeXYZ", size);
        if (active) result.add("visibleWindow", object("total", snapshot.total, "finished", snapshot.finished,
                "available", snapshot.available, "matching", snapshot.matching, "missing", snapshot.missing,
                "different", snapshot.different, "occupied", snapshot.occupied, "unchecked", snapshot.unchecked,
                "unsupported", snapshot.unsupported, "limited", snapshot.limited,
                "error", !snapshot.problem.isEmpty()));
        return result;
    }

    private JsonObject transfer(boolean remove) {
        require(!session.constructionBusy(instance), "Instance busy");
        if (phase == 0) {
            session.materials(instance, "", result -> reply = result);
            phase = 1;
            return null;
        }
        if (reply == null) return null;
        if (phase == 1) {
            Materials.Page page = (Materials.Page) reply.value;
            require(instance.equals(page.instance) && !page.locked && page.factsRevision == expectedRevision,
                    "Material container changed or locked");
            if (!remove) {
                try {
                    sources = SourceSlots.match(page, expectedSlots);
                    pageSources = page.sources.size();
                } catch (IllegalArgumentException mismatch) {
                    throw new ClientFailure("QZ_SOURCE_MISMATCH", mismatch.getMessage());
                }
            }
            if (manual) {
                deposits = new JsonArray();
                containerRevision = page.containerRevision;
                phase = 3;
                depositNext();
                return null;
            }
            reply = null;
            if (remove) {
                require(!page.hasItems, "Remove requires an empty material store");
                session.remove(instance, result -> reply = result);
            } else {
                session.replenishMaterials(instance, page.containerRevision, result -> reply = result);
            }
            phase = 2;
            return null;
        }
        Materials.Result result = (Materials.Result) reply.value;
        require(instance.equals(result.instance), "Wrong material receipt");
        if (phase == 3) {
            Materials.Source source = source();
            require(result.code == Materials.Code.OK && result.total != null
                    && result.total.actualMoved == source.available && result.total.requested == source.available
                    && result.unresolved == 0 && !result.reconstructionUnavailable
                    && result.containerRevision > containerRevision, "Unsettled Qz slot deposit");
            moved += result.total.actualMoved;
            deposits.add(object("slot", source.slot, "item", source.identity, "meta", source.damage,
                    "count", result.total.actualMoved));
            containerRevision = result.containerRevision;
            if (++depositIndex < expectedSlots.size()) {
                depositNext();
                return null;
            }
            return object("method", "fillMaterial", "code", result.code.name(), "deposits", deposits,
                    "checkedSlots", expectedSlots.size(), "pageSources", pageSources,
                    "containerRevision", containerRevision, "actualMoved", moved, "requested", moved,
                    "unresolved", 0, "reconstructionUnavailable", false);
        }
        JsonObject out = object("code", result.code.name(), "containerRevision", result.containerRevision,
                "checkedSlots", expectedSlots.size(), "pageSources", pageSources,
                "unresolved", result.unresolved, "reconstructionUnavailable", result.reconstructionUnavailable);
        out.addProperty("method", "replenishMaterials");
        if (result.total != null) {
            out.addProperty("actualMoved", result.total.actualMoved);
            out.addProperty("requested", result.total.requested);
        }
        return out;
    }

    private Materials.Source source() {
        return sources[expectedSlots.get(depositIndex).getAsJsonObject().get("slot").getAsInt()];
    }

    private void depositNext() {
        Materials.Source source = source();
        reply = null;
        // Exactly one request in flight. Never retry a slot on timeout, disconnect or stale revision.
        session.fillMaterial(instance, source.slot, source.key, containerRevision, result -> reply = result);
    }

    private JsonObject inspect(InstanceFacts facts) {
        if (query == null) {
            query = session.reviewSite(instance, facts.revision, result -> reply = result);
            return null;
        }
        if (reply == null) return null;
        SiteReview result = (SiteReview) reply.value;
        if (result.processed < result.total) return null;
        JsonObject out = object("total", result.total, "processed", result.processed,
                "matching", result.matching, "missing", result.missing, "occupied", result.occupied,
                "different", result.different, "unchecked", result.unchecked, "unsupported", result.unsupported);
        if (result.example != null) out.add("example", object("state", result.example.status.name(),
                "xyz", new long[]{result.example.cell.x, result.example.cell.y, result.example.cell.z}));
        return out;
    }

    private JsonObject construct(InstanceFacts facts) {
        ++buildTicks;
        if (phase == 0) {
            require(!session.constructionBusy(instance), "Instance busy");
            previous = session.constructions().get(instance);
            startedBuild = true;
            session.build(instance, result -> reply = result);
            phase = 1;
            return null;
        }
        if (reply == null) return null;
        require(instance.equals(reply.value), "Wrong construction receipt");
        ConstructionStatus status = session.constructions().get(instance);
        if (status == null || status == previous) return null;
        require(status.mode == ConstructionStatus.Mode.SURVIVAL, "Unexpected construction mode");
        int percent = status.total == 0 ? 0 : (int)(100L * status.completed / status.total);
        // Keep the entire build represented even on cards requiring thousands of ticks.
        if (!status.busy() || (timeline.size() < 64
                && (previous == null || previous.stage != status.stage || percent >= nextPercent))) {
            timeline.add(object("tick", buildTicks, "stage", status.stage.name(),
                    "completed", status.completed, "total", status.total));
            nextPercent = percent + 2;
        }
        if (status.busy()) {
            previous = status;
            return null;
        }
        startedBuild = false;
        ConstructionStatus.Statistics s = status.statistics;
        JsonObject out = object("state", status.state.name(), "mode", status.mode.name(), "clientTicks", buildTicks,
                "attempted", status.completed, "total", status.total, "completedRows", s.completedRows,
                "placed", s.placedActions, "already", s.satisfiedOnCheck, "missing", s.missing,
                "conflicts", s.conflicts, "unsupported", s.unsupported, "errors", s.errors,
                "diagnostics", status.diagnostics.size(), "progress", timeline);
        MaterialUsage.Snapshot usage = s.materialUsage;
        JsonArray materials = new JsonArray();
        long used = 0, returned = 0, uncertain = 0;
        for (int i = 0; i < usage.rows && i < 32; i++) {
            MaterialUsage.Row row = usage.valueAt(i);
            materials.add(object("item", row.keyMaterial.identity, "meta", row.keyMaterial.damage,
                    "used", row.used, "returned", row.returned, "uncertain", row.uncertain));
            used += row.used;
            returned += row.returned;
            uncertain += row.uncertain;
        }
        out.add("materialUsage", materials);
        boolean complete = !(usage.limited || usage.overflow || usage.rows > 32);
        out.addProperty("usageComplete", complete);
        // Cards accepted by this adapter contain only physical vanilla items measured in pieces.
        if (complete) {
            out.addProperty("itemsUsed", used);
            out.addProperty("itemsReturned", returned);
            out.addProperty("itemsUncertain", uncertain);
        }
        if (status.report != null) {
            require(status.report.matches(facts), "Report for another projection");
            out.addProperty("round", status.report.round.toString());
            JsonArray issues = new JsonArray();
            for (ConstructionIssue issue : status.report.issues) {
                if (issues.size() >= 16) break;
                issues.add(object("item", issue.identity, "status", issue.status.name(), "count", issue.count,
                        "local", new long[]{issue.x, issue.y, issue.z}, "xyz", issue.worldCell()));
            }
            out.add("issues", issues);
            out.addProperty("otherBlocked", status.report.otherBlocked);
            out.addProperty("unlocated", status.report.unlocated);
        }
        return out;
    }

    @Override public void close() {
        if (query != null) query.close();
        // An acknowledged build belongs to Qz. Request stop through its normal path on cancellation.
        if (startedBuild && session != null && session.ready()
                && (reply == null || reply.success())) session.stopRestore(instance, ignored -> {});
    }
}
