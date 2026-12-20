package mtb.gtclient.server;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.Arrays;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.gtclient.Furnace;

/** Bind independent server observations and client capture receipts to a single task. */
final class FurnaceProof {
    private FurnaceProof() {}

    static void baseline(JsonObject read, int[] at) {
        try {
            if (read == null || !"gregtech.tile".equals(Json.str(read, "source", ""))
                    || !Furnace.NAME.equals(Json.str(read, "name", ""))
                    || !Furnace.BLOCK.equals(Json.str(read, "block", ""))
                    || !Arrays.equals(at, Json.pos(read, "xyz"))
                    || Json.num(read.getAsJsonObject("energy"), "stored", -1) != 0
                    || read.getAsJsonObject("progress").get("active").getAsBoolean()) {
                throw new IllegalArgumentException();
            }
            JsonObject inventory = read.getAsJsonObject("inventory");
            int size = Json.num(inventory, "size", -1);
            if (size < 1 || size > 64 || Json.num(inventory, "offset", -1) != 0
                    || inventory.get("hasMore").getAsBoolean() || inventory.getAsJsonArray("slots").size() != size) {
                throw new IllegalArgumentException();
            }
            int index = 0;
            for (JsonElement slot : inventory.getAsJsonArray("slots")) {
                if (Json.num(slot.getAsJsonObject(), "slot", -1) != index++
                        || !Json.flag(slot.getAsJsonObject(), "empty")) throw new IllegalArgumentException();
            }
        } catch (RuntimeException ex) {
            throw new Problem("GT_BASELINE", "Expected a prior complete gt.read of this empty idle LV furnace", at);
        }
    }

    static String capture(JsonObject receipt, String id, int windowId, long opened, long tick, int[] at) {
        try {
            JsonObject client = receipt.getAsJsonObject("client"), server = receipt.getAsJsonObject("server");
            JsonObject image = client.getAsJsonObject("image");
            String sha = Json.str(image, "sha256", "");
            long time = server.get("tick").getAsLong();
            if ("network_client".equals(Json.str(receipt, "source", "")) && Json.flag(client, "gui")
                    && Json.flag(client, "restored") && Json.num(client, "settledFrames", -1) >= 2
                    && Json.num(image, "bytes", -1) > 0
                    && Furnace.SCREEN.equals(Json.str(client, "screenClass", ""))
                    && Json.num(server, "windowId", -1) == windowId && Json.num(client, "windowId", -1) == windowId
                    && time >= opened && time <= tick && ("visual/" + id + ".png").equals(Json.str(image, "path", ""))
                    && sha.matches("[0-9a-f]{64}")) return sha;
        } catch (RuntimeException ignored) {
            // Missing or malformed optional evidence must fail the step, never trigger another capture.
        }
        throw new Problem("GT_CAPTURE_MISMATCH", "Missing GUI capture for this task and window", at);
    }
}
