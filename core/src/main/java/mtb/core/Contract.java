package mtb.core;

import com.google.gson.*;
import java.util.*;
import java.util.regex.Pattern;

import static mtb.core.Json.*;

/** Fail closed before any execution, including when a client bypasses the SDK. */
public final class Contract {
    public static final String VERSION = "1.0";
    private static final Pattern ID = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_-]{0,63}");
    private static final Pattern DEVICE = Pattern.compile("(?i)CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]");
    private static final Pattern KEY = Pattern.compile("[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+");
    private static final Set<String> TOP = new HashSet<>(Arrays.asList("protocol","runId","requestId",
            "worldSession","actor","actors","limits","requires","steps"));
    public final JsonObject actions;
    private final Set<String> capabilities;
    public final Policy policy;

    public Contract(JsonObject actions, Set<String> active, Policy policy) {
        this.actions = actions;
        this.capabilities = Collections.unmodifiableSet(new TreeSet<>(active));
        this.policy = policy;
    }

    public Set<String> capabilities() { return capabilities; }

    public static boolean id(String s) {
        return s != null && ID.matcher(s).matches() && !DEVICE.matcher(s).matches();
    }

    public static boolean taskId(String s) {
        int split = s.indexOf('.');
        return split > 0 && id(s.substring(0, split)) && id(s.substring(split + 1));
    }

    private static void must(boolean condition, String reason) {
        if (!condition) throw new Problem("INVALID_SCENARIO", reason);
    }

    private static String string(JsonElement e) {
        must(e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isString(), "Expected string");
        return e.getAsString();
    }

    private static JsonObject object(JsonElement e) {
        must(e != null && e.isJsonObject(), "Expected object");
        return e.getAsJsonObject();
    }

    private static JsonArray array(JsonElement e) {
        must(e != null && e.isJsonArray(), "Expected array");
        return e.getAsJsonArray();
    }

    private static String name(JsonObject o, String k) {
        String s = string(o.get(k));
        must(id(s), "Invalid " + k);
        return s;
    }

    private void actor(JsonElement e, Set<String> declared) {
        JsonObject a = object(e);
        String id = name(a, "id"), kind = string(a.get("kind"));
        must(a.entrySet().size() == 2 && declared.add(id) && declared.size() <= 16, "Invalid or duplicate actor");
        if (!policy.recognized(id, kind)) throw new Problem("PERMISSION_DENIED", "Unknown actor or kind " + id);
    }

    private static void field(JsonObject step, String key, String type) {
        JsonElement v = step.get(key);
        boolean valid;
        switch (type) {
            case "pos": array(v); pos(step,key); return;
            case "key": valid = KEY.matcher(string(v)).matches(); break;
            case "id": valid = id(string(v)); break;
            case "str": valid = !string(v).isEmpty(); break;
            case "bool": valid = v.isJsonPrimitive() && v.getAsJsonPrimitive().isBoolean(); break;
            case "int": integer(v); return;
            case "number": valid = v.isJsonPrimitive() && v.getAsJsonPrimitive().isNumber(); break;
            case "nat": valid = integer(v) >= 0; break;
            case "positive": valid = integer(v) > 0; break;
            case "meta": valid = integer(v) >= 0 && integer(v) <= 15; break;
            case "strings":
                for (JsonElement item : array(v)) must(!string(item).isEmpty(), "Empty string");
                return;
            case "object": object(v); return;
            case "array": array(v); return;
            case "any": return;
            default: throw new IllegalStateException("Unknown contract type " + type);
        }
        must(valid, "Invalid " + key + " (" + type + ")");
    }

    private static void reference(String s, Map<String,String> prior, Set<String> actors) {
        if (s.endsWith(".box")) {
            String op = prior.get(s.substring(0,s.length()-4));
            must("fixture.box".equals(op) || "fixture.attachBox".equals(op), "Invalid box reference");
        } else must(actors.contains(s), "Undeclared actor reference");
    }

    public String mode(String op) { return actions.getAsJsonObject(op).get("mode").getAsString(); }

    static boolean isAssertion(String op) {
        return "assert.equal".equals(op) || "assert.range".equals(op)
                || "assert.delta".equals(op) || "assert.total".equals(op);
    }

    private static void assertion(JsonObject step, Map<String,String> prior) {
        String op = str(step,"op","");
        List<String> fields = new ArrayList<>();
        if ("assert.delta".equals(op)) {
            fields.add(string(step.get("before")));
            fields.add(string(step.get("after")));
        } else if ("assert.total".equals(op)) {
            JsonArray input = array(step.get("fields"));
            must(input.size() >= 2 && input.size() <= 32, "Expected 2..32 numeric observations");
            for (JsonElement path : input) fields.add(string(path));
        } else {
            fields.add(string(step.get("field")));
            if ("assert.range".equals(op)) must(step.get("min").getAsBigDecimal()
                    .compareTo(step.get("max").getAsBigDecimal()) <= 0, "Inverted range");
        }
        must(new HashSet<>(fields).size()==fields.size(), "Repeated assertion operand");
        for (String field : fields) {
            String[] path = field.split("\\.",-1);
            must(path.length >= 2 && prior.containsKey(path[0]), "Not a prior output");
            for (String part : path) must(!part.isEmpty(), "Invalid field");
        }
    }

    private static void waitCondition(JsonObject step, String op) {
        must(num(step,"stable",1) <= 1L + integer(step.get("ticks")), "Stability window exceeds deadline");
        if (!"wait.machine".equals(op)) return;
        JsonElement expected = step.get("expected");
        String comparison = str(step,"compare","eq");
        must(expected.isJsonPrimitive(), "Expected a scalar machine field");
        if (!"eq".equals(comparison) && !"ne".equals(comparison))
            must(expected.getAsJsonPrimitive().isNumber() && Arrays.asList("gt","gte","lt","lte").contains(comparison),
                    "Expected a numeric threshold and a valid comparator");
    }

    public void validate(JsonObject scene, String task) {
        for (Map.Entry<String,JsonElement> e : scene.entrySet()) must(TOP.contains(e.getKey()), "Unknown scenario field");
        if (!VERSION.equals(string(scene.get("protocol")))) throw new Problem("PROTOCOL_MISMATCH", "Expected " + VERSION);
        must((name(scene,"runId") + "." + name(scene,"requestId")).equals(task), "Task identity mismatch");
        if (!policy.session.equals(name(scene,"worldSession"))) throw new Problem("STALE_SESSION", "Session changed");
        policy.budgets(object(scene.get("limits")));
        Set<String> actors = new HashSet<>();
        actor(scene.get("actor"), actors);
        if (scene.has("actors")) for (JsonElement a : array(scene.get("actors"))) actor(a, actors);
        String owner = name(scene.getAsJsonObject("actor"), "id");
        Set<String> clients = new HashSet<>();
        if ("real_client".equals(str(scene.getAsJsonObject("actor"),"kind",""))) clients.add(owner);
        if (scene.has("actors")) for (JsonElement entry : scene.getAsJsonArray("actors")) {
            JsonObject other = entry.getAsJsonObject();
            if ("real_client".equals(str(other,"kind",""))) clients.add(str(other,"id",""));
        }
        Set<String> missing = new TreeSet<>();
        if (scene.has("requires")) {
            Set<String> seen = new HashSet<>();
            for (JsonElement e : array(scene.get("requires"))) {
                String op = string(e);
                must(op.matches("[A-Za-z][A-Za-z0-9_.:-]{0,127}") && seen.add(op), "Invalid requires");
                if (!capabilities.contains(op)) missing.add(op);
            }
        }
        Map<String,String> prior = new HashMap<>();
        JsonArray steps = array(scene.get("steps"));
        must(steps.size() > 0 && steps.size() <= 512, "Expected 1..512 steps");
        Budget preflight = new Budget(policy, scene.getAsJsonObject("limits"));
        mtb.blueprint.BlueprintContract blueprints = new mtb.blueprint.BlueprintContract();
        boolean disconnected = false;
        int clockSamples = 0, controlled = 0, holds = 0;
        for (JsonElement raw : steps) {
            JsonObject step = object(raw);
            String stepId = name(step,"id");
            try {
                String op = string(step.get("op"));
                must(!prior.containsKey(stepId), "Duplicate step");
                if (!actions.has(op)) throw new Problem("UNSUPPORTED", "Unknown action");
                must(!disconnected || isAssertion(op), "Only assertions may follow a disconnect");
                if ("fault.disconnect".equals(op)) {
                    must(clients.contains(owner) && actors.size() == 1, "Expected one real client");
                    disconnected = true;
                }
                if (!capabilities.contains(op)) missing.add(op);
                JsonObject spec = actions.getAsJsonObject(op);
                JsonObject req = spec.getAsJsonObject("required"), opt = spec.getAsJsonObject("optional");
                for (Map.Entry<String,JsonElement> f : req.entrySet()) must(step.has(f.getKey()), "Missing " + f.getKey());
                for (Map.Entry<String,JsonElement> f : step.entrySet()) {
                    String k = f.getKey();
                    if (k.equals("op") || k.equals("id")) continue;
                    must(req.has(k) || opt.has(k), "Unknown step property");
                    field(step, k, (req.has(k) ? req : opt).get(k).getAsString());
                }
                if (step.has("actor")) must(actors.contains(string(step.get("actor"))), "Undeclared actor");
                if (step.has("peer")) {
                    String peer = string(step.get("peer"));
                    must(clients.contains(owner) && clients.contains(peer) && !peer.equals(owner),
                            "Owner and peer must be distinct declared network clients");
                    if (!"observe".equals(mode(op)) && !policy.allowed(peer))
                        throw new Problem("PERMISSION_DENIED","The second participant is read-only");
                }
                if ("client.parallel".equals(op)) must(integer(step.get("frames")) <= 1800, "Too many frames");
                if (op.equals("observe.machine") || op.equals("wait.machine")) {
                    String field = string(step.get("field"));
                    if (!capabilities.contains(field)) missing.add(field);
                }
                if (spec.has("exclusiveTrue")) {
                    int enabled = 0;
                    for (JsonElement name : spec.getAsJsonArray("exclusiveTrue"))
                        if (flag(step, name.getAsString())) enabled++;
                    must(enabled <= 1, "Mutually exclusive options");
                }
                if (spec.has("sampling")) {
                    JsonObject bounds = spec.getAsJsonObject("sampling");
                    int limit = integer(step.get("ticks"));
                    must(limit <= integer(bounds.get("maxTicks"))
                            && limit < integer(scene.getAsJsonObject("limits").get("ticks")),
                            "Invalid sampling window");
                    preflight.charge(Math.multiplyExact(integer(bounds.get("positionsPerSample")),limit+1));
                }
                if ("time.window".equals(op)) {
                    int count = integer(step.get("ticks")), hold = num(step,"holdMs",0);
                    must("server_actor".equals(str(scene.getAsJsonObject("actor"),"kind","")) && actors.size()==1
                            && count <= 1200 && integer(step.get("rate")) <= 10 && hold <= 1000,
                            "Expected one server actor and bounded tick control");
                    must(step.has("at")==step.has("untilBlock"), "Expected both untilBlock and at");
                    if (step.has("at")) preflight.charge(count);
                    controlled += count;
                    holds += hold;
                    JsonObject caps = scene.getAsJsonObject("limits");
                    must(controlled < integer(caps.get("ticks")) && controlled <= 4096
                            && holds <= 3000 && holds < integer(caps.get("seconds")) * 1000,
                            "Time windows exceed the task limit");
                }
                if (op.equals("observe.clock")) {
                    int count = integer(step.get("ticks"));
                    must(count >= 2 && count <= TickTrace.MAX_SAMPLES && num(step,"stopAtGapMs",0) <= 60000,
                            "Expected 2..1201 samples and optional gap threshold 1..60000 ms");
                    clockSamples += count;
                    must(clockSamples <= Math.min(4096,integer(scene.getAsJsonObject("limits").get("ticks"))),
                            "Clock samples exceed the task limit");
                }
                if (op.equals("observe.series")) {
                    JsonArray fields = array(step.get("fields"));
                    int count = integer(step.get("ticks"));
                    must(fields.size() >= 1 && fields.size() <= 8 && count <= 200 && count*fields.size() <= 1024,
                            "Expected 1..8 fields, 1..200 ticks and at most 1024 values");
                    Set<String> seen = new HashSet<>();
                    for (JsonElement name : fields) {
                        String field = string(name);
                        must(KEY.matcher(field).matches() && seen.add(field), "Invalid or duplicate field");
                        if (!capabilities.contains(field)) missing.add(field);
                    }
                    preflight.charge(count*fields.size());
                }
                if (op.equals("wait.machine") || op.equals("wait.block")) waitCondition(step,op);
                if (op.equals("client.capture")) {
                    int view = num(step,"thirdPerson",0), fov = num(step,"fov",70);
                    must(view >= 0 && view <= 2 && fov >= 30 && fov <= 110,
                            "Expected thirdPerson 0..2 and fov 30..110");
                    must(!flag(step,"gui") || (!step.has("thirdPerson") && !step.has("fov")),
                            "Camera settings are only valid in world captures");
                }
                if (step.has("at")) {
                    int[] p = pos(step,"at");
                    preflight.check(p[0],p[1],p[2]);
                    if (step.has("size") && op.startsWith("world.")) {
                        int[] n = pos(step,"size");
                        int[] high = new int[3];
                        for (int i = 0; i < 3; i++) {
                            long end = (long)p[i]+n[i]-1;
                            must(n[i] > 0 && end <= Integer.MAX_VALUE, "Invalid volume");
                            high[i] = (int)end;
                        }
                        policy.check(high[0], high[1], high[2]);
                        for (int x = p[0] >> 4; x <= high[0] >> 4; x++)
                            for (int z = p[2] >> 4; z <= high[2] >> 4; z++)
                                preflight.check(Math.max(x<<4,p[0]),p[1],Math.max(z<<4,p[2]));
                    }
                }
                if (op.equals("world.reachable")) {
                    int[] p = pos(step,"end");
                    preflight.check(p[0],p[1],p[2]);
                    must(num(step,"maxStep",0)<=1 && num(step,"maxDrop",0)<=3 && num(step,"maxNodes",1024)<=8192,
                            "Expected maxStep 0..1, maxDrop 0..3, maxNodes 1..8192");
                }
                if (isAssertion(op)) assertion(step,prior);
                if (op.equals("player.swap")) {
                    String box = string(step.get("box"));
                    must(box.endsWith(".box"), "Expected a prior box reference");
                    reference(box,prior,actors);
                    must(integer(step.get("slot")) <= 26 && integer(step.get("hotbar")) <= 8,
                            "Expected chest slot 0..26 and hotbar index 0..8");
                }
                if (op.startsWith("blueprint.")) {
                    blueprints.check(step,preflight);
                    for (String k : Arrays.asList("source","baseline")) if (step.has(k))
                        must(prior.getOrDefault(string(step.get(k)), "").startsWith("blueprint."), "Invalid " + k);
                }
                if (op.startsWith("inventory.") || op.equals("player.transfer") || op.equals("player.race")) {
                    for (String k : Arrays.asList("from","to","target"))
                        if (step.has(k)) reference(string(step.get(k)), prior, actors);
                    for (String k : Arrays.asList("targets","contenders")) if (step.has(k))
                        for (JsonElement v : array(step.get(k))) reference(string(v), prior, actors);
                    if (op.equals("player.transfer"))
                        must(string(step.get("from")).endsWith(".box") != string(step.get("to")).endsWith(".box"),
                                "Expected a player and a box");
                    if (op.equals("player.race")) {
                        JsonArray contenders = array(step.get("contenders"));
                        must(string(step.get("from")).endsWith(".box") && contenders.size() == 2 &&
                            actors.contains(string(contenders.get(0))) && actors.contains(string(contenders.get(1))) &&
                            !contenders.get(0).equals(contenders.get(1)), "Expected a box and two distinct actors");
                    }
                    if (op.equals("inventory.read"))
                        must(array(step.get("targets")).size() >= 1 && array(step.get("targets")).size() <= 32,
                                "Expected 1..32 inventories");
                }
                String mode = mode(op);
                if (flag(step,"load") || !("observe".equals(mode) || isAssertion(op) || "wait.ticks".equals(op))) {
                    String participant = str(step,"actor",owner);
                    if ("player.transfer".equals(op)) participant = actors.contains(str(step,"from",""))
                            ? str(step,"from","") : str(step,"to","");
                    if (!policy.allowed(owner) || !policy.allowed(participant))
                        throw new Problem("PERMISSION_DENIED", "Owner and acting participant must have write permission");
                    // A race includes attempted, denied clicks as observations. Each contender
                    // must be checked independently on the game thread before an actual click.
                }
                prior.put(stepId,op);
            } catch (Problem p) {
                p.details.addProperty("step", stepId);
                throw p;
            }
        }
        if (!missing.isEmpty()) {
            Problem p = new Problem("UNSUPPORTED", "Missing capabilities");
            p.details.add("missingCapabilities", value(missing));
            throw p;
        }
    }
}
