package mtb.qz;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import mtb.core.Contract;
import mtb.core.Json;
import mtb.core.Policy;

/** Independent server-side preflight of an exported SDK matrix. No Forge or game process. */
public final class CheckSuite {
    private CheckSuite() {}

    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("Expected a suite.py export directory");
        Path root = Paths.get(args[0]).toRealPath();
        byte[] raw = Files.readAllBytes(root.resolve("manifest.json"));
        JsonObject index = Json.parse(("{\"cards\":" + new String(raw, "UTF-8") + "}").getBytes("UTF-8"));
        JsonObject actions = Json.resource("mtb/actions.json");
        Set<String> all = new HashSet<>(), ids = new HashSet<>();
        for (Map.Entry<String,JsonElement> row : actions.entrySet()) all.add(row.getKey());
        JsonObject policy = Json.obj(
                "bounds", Json.obj("min", new int[]{-2048, 5, -2048}, "max", new int[]{2047,245,2047}),
                "limits", Policy.CEILING, "writable", Json.arr(), "writes", true,
                "actors", Json.arr(Json.obj("id", "viewer", "kinds", Json.arr("real_client"), "write", true),
                                   Json.obj("id", "alice", "kinds", Json.arr("server_actor"), "write", true)));
        int maxSteps = 0;
        for (JsonElement card : index.getAsJsonArray("cards")) {
            for (JsonElement task : card.getAsJsonObject().getAsJsonArray("tasks")) {
                JsonObject item = task.getAsJsonObject();
                String file = Json.str(item, "file", ""), id = Json.str(item, "taskId", "");
                if (!file.matches("[A-Za-z0-9_-]+[.]json") || !Contract.taskId(id) || !ids.add(id))
                    throw new AssertionError("Invalid manifest entry");
                Path path = root.resolve(file).toRealPath();
                if (!path.getParent().equals(root) || Files.size(path) > Json.MAX_BYTES)
                    throw new AssertionError("Invalid scenario file");
                byte[] body = Files.readAllBytes(path);
                if (!Json.sha256(body).equals(Json.str(item, "sha256", "")))
                    throw new AssertionError("Wrong digest " + id);
                JsonObject scenario = Json.parse(body);
                Policy test = new Policy(policy, "export-only", true);
                new Contract(actions, all, test).validate(scenario, id);
                maxSteps = Math.max(maxSteps, scenario.getAsJsonArray("steps").size());
            }
        }
        if (ids.isEmpty()) throw new AssertionError("No tasks");
        System.out.println("Packaged contract OK: " + ids.size() + " tasks; max steps " + maxSteps);
    }
}
