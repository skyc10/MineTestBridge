package mtb.forge;

import com.google.gson.JsonObject;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;

import mtb.core.Policy;
import mtb.core.Problem;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;

/** Guard-only probes. A null WorldServer makes any accidental game access fail immediately. */
public final class AdapterGuards {
    private static ForgeContext context(boolean writable, String kind) {
        JsonObject config = obj("bounds", obj("min", arr(96, 100, 96), "max", arr(111, 130, 111)),
                "actors", arr(obj("id", "alice", "kinds", arr(kind), "write", writable)),
                "writable", arr(), "writes", true, "limits", Policy.CEILING);
        Policy policy = new Policy(config, "qa-session-01", true);
        JsonObject input = obj("actor", obj("id", "alice", "kind", kind), "limits", Policy.CEILING);
        return new ForgeContext(null, null, policy, input, Collections.emptyMap(), ignored -> {});
    }

    private static void deny(ForgeAdapter adapter, ForgeContext ctx, String machine, String code) {
        try {
            adapter.execute(ctx, obj("op", "gt.fixture", "at", arr(100, 120, 100), "machine", machine));
            throw new AssertionError("Unexpected GT fixture permission");
        } catch (Problem p) {
            if (!code.equals(p.code)) throw new AssertionError(p.code, p);
        }
    }

    public static void verify(Set<String> declared) {
        Set<String> expected = new HashSet<>(declared);
        boolean write = Boolean.getBoolean("mtb.gt.fixture");
        if (!write) expected.remove("gt.fixture");
        if (!expected.equals(Adapters.FACTORIES.keySet()) || !"0.1.0".equals(Adapters.VERSIONS.get("gt"))) {
            throw new AssertionError("GT advertised unexpected capabilities: " + Adapters.FACTORIES.keySet());
        }
        ForgeAdapter adapter = Adapters.FACTORIES.get("gt.read").get();
        try {
            adapter.execute(context(false, "server_actor"), obj("op", "gt.ports", "at", arr(95, 120, 100)));
            throw new AssertionError("Expected out-of-bounds rejection before world access");
        } catch (Problem p) {
            if (!"OUT_OF_BOUNDS".equals(p.code) || p.xyz == null || p.xyz[0] != 95) throw new AssertionError(p);
        }
        if (write) {
            deny(adapter, context(false, "server_actor"), "electric_furnace_lv", "PERMISSION_DENIED");
            deny(adapter, context(true, "fake_player"), "electric_furnace_lv", "PERMISSION_DENIED");
            deny(adapter, context(true, "real_client"), "electric_furnace_lv", "PERMISSION_DENIED");
            deny(adapter, context(true, "server_actor"), "unlisted", "INVALID_ARGUMENT");
        } else {
            deny(adapter, context(true, "server_actor"), "electric_furnace_lv", "PERMISSION_DENIED");
        }
        System.out.println("GT opt-in, authorization and machine whitelist OK (fixture=" + write + ")");
    }
}
