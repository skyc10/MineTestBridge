package mtb.core;

import com.google.gson.JsonObject;
import java.util.*;

import static mtb.core.Json.*;

/** Distinct chunks are charged for the entire job, even after an explicit release. */
public final class Budget {
    private final Set<Long> chunks = new HashSet<>();
    private final int blocks, maxChunks;
    private final Policy policy;
    private int used;

    public Budget(Policy policy, JsonObject limits) {
        this.policy = policy;
        policy.budgets(limits);
        blocks = integer(limits.get("maxBlocks"));
        maxChunks = integer(limits.get("maxChunks"));
    }

    public void check(int x, int y, int z) {
        policy.check(x, y, z);
        long packed = ((long)(x >> 4) << 32) ^ ((z >> 4) & 0xffffffffL);
        if (chunks.add(packed) && chunks.size() > maxChunks)
            throw new Problem("BUDGET_EXCEEDED", "Distinct chunk limit", x, y, z);
    }

    public void charge(int count) {
        if (count < 0 || count > blocks - used)
            throw new Problem("BUDGET_EXCEEDED", "Position budget exhausted");
        used += count;
    }

    public JsonObject usage() { return obj("blocks", used, "chunks", chunks.size()); }
}
