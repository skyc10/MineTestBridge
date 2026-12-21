package mtb.core;

import com.google.gson.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

import static mtb.core.Json.*;
import static mtb.core.QueueFiles.*;

/** One writer, one immutable task directory. The terminal summary is the commit marker. */
final class RunLog {
    final Path dir;
    final String task, runId, requestId;
    final long receivedMs;
    final Map<String,JsonObject> results = new LinkedHashMap<>();
    private JsonObject scenario = new JsonObject();
    private String sha = "";
    private String session, actor = "", kind = "";
    private final Map<String,String> kinds = new HashMap<>();
    private int sequence;
    int assertions;
    JsonObject usage = new JsonObject();
    long startTick;

    RunLog(Path dir, String task, String session) {
        this.task = task;
        this.dir = dir;
        this.session = session;
        int split = task.indexOf('.');
        runId = task.substring(0,split);
        requestId = task.substring(split+1);
        receivedMs = System.currentTimeMillis();
    }

    void initialize(byte[] bytes, JsonObject environment, long tick) throws IOException {
        startTick = tick;
        sha = sha256(bytes);
        bytes(dir.resolve("scenario.json"),bytes);
        json(dir.resolve("environment.json"),environment);
        event(tick, "RECEIVED", null, obj("sha256",sha));
    }

    void bind(JsonObject input) {
        scenario = input;
        session = input.get("worldSession").getAsString();
        actor = str(input.getAsJsonObject("actor"),"id","");
        kind = str(input.getAsJsonObject("actor"),"kind","");
        kinds.put(actor,kind);
        if (input.has("actors")) for (JsonElement element : input.getAsJsonArray("actors")) {
            JsonObject other = element.getAsJsonObject();
            kinds.put(str(other,"id",""),str(other,"kind",""));
        }
    }

    void progress(long tick, String state, JsonObject step, JsonObject data) throws IOException {
        json(dir.resolve("progress.json"),obj("taskId",task,"tick",tick,"state",state,
                "step",step == null ? null : step.get("id"),"progress",data));
    }

    void event(long tick, String type, JsonObject step, JsonObject data) throws IOException {
        String identity = step == null ? actor : str(step,"actor",actor);
        if (step != null && "player.transfer".equals(str(step,"op",""))) {
            String from = str(step,"from","");
            identity = kinds.containsKey(from) ? from : str(step,"to",actor);
        }
        JsonObject e = obj("seq",++sequence,"tick",tick,"timeMs",System.currentTimeMillis(),
                "actor",identity,"actorKind",kinds.getOrDefault(identity,kind),
                "requestId",requestId,"runId",runId,"type",type,"data",data);
        if (step != null) {
            e.add("step",step.get("id"));
            e.add("op",step.get("op"));
            if (step.has("contenders")) e.add("contenders",step.get("contenders"));
        }
        append(dir.resolve("events.jsonl"),e);
    }

    void recover(long tick, String currentSession) throws IOException {
        // Do not touch the request, event stream or game after a crash. A new task may audit the saved state.
        if (Files.isRegularFile(dir.resolve("scenario.json"), LinkOption.NOFOLLOW_LINKS)) {
            try {
                byte[] original = read(dir.resolve("scenario.json"));
                sha = sha256(original);
                JsonObject input = parse(original);
                if (input.has("actor") && input.get("actor").isJsonObject() && input.has("worldSession")) bind(input);
            } catch (RuntimeException ignored) { /* truncated request still requires reconciliation */ }
        }
        JsonObject uncertain = obj("code","RECOVERY_REQUIRED","message","Inspect saved state. Do not retry the last write.",
                "recoverySession",currentSession);
        if (Files.isRegularFile(dir.resolve("progress.json"), LinkOption.NOFOLLOW_LINKS)) {
            try { uncertain.add("checkpoint",parse(read(dir.resolve("progress.json")))); }
            catch (RuntimeException ignored) {}
        }
        end(tick, "INDETERMINATE", "BLOCKED", uncertain, true);
    }

    void end(long tick, String state, String verdict, JsonObject error, boolean recovery) throws IOException {
        JsonObject diff = obj("coordinateSystem","world_xyz","total",0,"scans",new JsonObject());
        int count = 0;
        if (scenario.has("steps") && scenario.get("steps").isJsonArray()) {
            for (JsonElement e : scenario.getAsJsonArray("steps")) {
                if (!e.isJsonObject()) continue;
                JsonObject step = e.getAsJsonObject();
                if (!step.has("op") || !step.get("op").isJsonPrimitive() || !step.has("id")
                        || !step.get("id").isJsonPrimitive()) continue;
                String id = str(step,"id","");
                JsonObject result = results.get(id);
                if (result != null && ("blueprint.verify".equals(str(step,"op","")) ||
                        "world.clearance".equals(str(step,"op","")))) {
                    diff.getAsJsonObject("scans").add(id,result);
                    count += num(result,"total",0);
                    if (result.has("firstDifference") && !result.get("firstDifference").isJsonNull()
                            && !diff.has("firstDifference")) diff.add("firstDifference",result.get("firstDifference"));
                }
            }
        }
        diff.addProperty("total",count);
        if (error != null && error.has("xyz") && !diff.has("firstDifference")) diff.add("firstDifference",error);
        if (!recovery) {
            event(tick, state, null, obj("verdict",verdict,"firstDifference",error));
            progress(tick,state,null,null);
        }
        String mode = "real_ticks";
        if (scenario.has("steps") && scenario.get("steps").isJsonArray()) {
            for (JsonElement step : scenario.getAsJsonArray("steps"))
                if (step.isJsonObject() && step.getAsJsonObject().has("op")
                        && step.getAsJsonObject().get("op").isJsonPrimitive()
                        && "time.window".equals(str(step.getAsJsonObject(),"op","")))
                    mode = "controlled_ticks";
        }
        JsonObject summary = obj("protocol",Contract.VERSION,"runId",runId,"requestId",requestId,
                "taskId",task,"sha256",sha,"worldSession",session,"actorKind",kind,"actor",actor,
                "state",state,"verdict",verdict,"mode",mode,"results",results,
                "assertions",assertions,"firstDifference",error,"startedTick",startTick,
                "endedTick",tick,"elapsedMs",System.currentTimeMillis()-receivedMs,
                "usage",usage,"completed",results.size(),"startedMs",receivedMs);
        StringBuilder report = new StringBuilder("# MineTestBridge · ").append(task).append("\n\n**")
                .append(verdict).append("** · ").append(state).append(" · ").append(kind).append(" · ").append(mode)
                .append("\n\n").append("World session \u0060").append(session).append("\u0060  \n")
                .append("Request SHA-256 \u0060").append(sha).append("\u0060  \n")
                .append(assertions).append(" assertions · ticks ").append(startTick).append("–")
                .append(tick).append(" · ").append(summary.get("elapsedMs")).append(" ms\n\n");
        if (error != null) report.append("## First difference\n\n    ")
                .append(GSON.toJson(error).replace("\n"," ")).append("\n\n");
        report.append("## Confirmed steps\n\n");
        for (Map.Entry<String,JsonObject> e : results.entrySet()) {
            String detail = GSON.toJson(e.getValue());
            report.append("- \u0060").append(e.getKey()).append("\u0060\n\n      ")
                  .append(detail.length() > 900 ? detail.substring(0,900) + "…" : detail).append("\n\n");
        }
        report.append("[Scenario](scenario.json) · [Environment](environment.json) · [Events](events.jsonl) · ")
              .append("[World differences](world-diff.json) · [Full result](summary.json)\n");
        if (!recovery || !Files.exists(dir.resolve("world-diff.json"))) json(dir.resolve("world-diff.json"),diff);
        bytes(dir.resolve("report.md"),report.toString().getBytes(StandardCharsets.UTF_8));
        if ("FINISHED".equals(state) && error != null && error.has("step") && !error.get("step").isJsonNull()) {
            // A causal prefix for a fresh copy. Do not retry it, guess a smaller failure,
            // or drop a prerequisite simply because it has no direct reference.
            JsonObject repro = new JsonObject();
            scenario.entrySet().forEach(e -> repro.add(e.getKey(),e.getValue()));
            JsonArray prefix = new JsonArray();
            repro.add("steps",prefix);
            for (JsonElement step : scenario.getAsJsonArray("steps")) {
                prefix.add(step);
                if (step.getAsJsonObject().get("id").equals(error.get("step"))) {
                    byte[] data = GSON.toJson(repro).getBytes(StandardCharsets.UTF_8);
                    if (data.length <= MAX_BYTES) {
                        bytes(dir.resolve("repro.json"),data);
                        summary.addProperty("reproSha256",sha256(data));
                    }
                    break;
                }
            }
        }
        JsonArray evidence = new JsonArray();
        for (String file : Arrays.asList("environment.json","scenario.json","events.jsonl","world-diff.json","report.md","visual")) {
            if (Files.exists(dir.resolve(file),LinkOption.NOFOLLOW_LINKS)) evidence.add(value(file));
        }
        if (summary.has("reproSha256")) evidence.add(value("repro.json"));
        summary.add("evidence",evidence);
        json(dir.resolve("summary.json"),summary);
    }
}
