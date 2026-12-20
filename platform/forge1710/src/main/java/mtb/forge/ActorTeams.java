package mtb.forge;

import com.google.gson.JsonObject;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;
import mtb.core.Json;
import mtb.core.Problem;
import net.minecraft.scoreboard.ScorePlayerTeam;
import net.minecraft.scoreboard.Scoreboard;

import static mtb.core.Json.obj;

/** Task-owned vanilla teams. Never adopt an existing scoreboard name or evict another principal. */
final class ActorTeams {
    private final Map<String, ScorePlayerTeam> owned = new LinkedHashMap<>();
    private final Set<String> assigned = new LinkedHashSet<>();

    JsonObject assign(ForgeContext ctx, ActorOps.Member member, String label) {
        Scoreboard board = ctx.world.getScoreboard();
        String name = member.online().getCommandSenderName();
        ScorePlayerTeam previous = board.getPlayersTeam(name);
        if (previous != null && (!assigned.contains(name) || !owned.containsValue(previous))) {
            throw new Problem("TEAM_IN_USE", "Test profile already has an external team");
        }
        ScorePlayerTeam next = owned.get(label);
        if (next == null) {
            if (owned.size() >= 16) throw new Problem("TEAM_LIMIT", "At most 16 teams per task");
            String scope = ctx.scenario.get("runId").getAsString() + "."
                    + ctx.scenario.get("requestId").getAsString() + "/" + label;
            String registered = "mtb_" + Json.sha256(scope.getBytes(StandardCharsets.UTF_8)).substring(0, 12);
            if (board.getTeam(registered) != null) {
                throw new Problem("TEAM_IN_USE", "Refusing to adopt an existing team");
            }
            next = board.createTeam(registered);
            owned.put(label, next);
        }
        if (board.getTeam(next.getRegisteredName()) != next) {
            throw new Problem("TEAM_CHANGED", "Fixture team replaced outside the task");
        }
        assigned.add(name);
        if (previous != next && !board.func_151392_a(name, next.getRegisteredName())) {
            throw new Problem("TEAM_REFUSED", label);
        }
        if (member.entity.getTeam() != next || !next.getMembershipCollection().contains(name)) {
            throw new Problem("TEAM_MISMATCH", "Player and scoreboard disagree");
        }
        return observe(ctx, member);
    }

    JsonObject observe(ForgeContext ctx, ActorOps.Member member) {
        ScorePlayerTeam team = ctx.world.getScoreboard().getPlayersTeam(member.profile.getName());
        String label = null;
        for (Map.Entry<String, ScorePlayerTeam> entry : owned.entrySet()) {
            if (entry.getValue() == team) label = entry.getKey();
        }
        JsonObject out = obj("source", "vanilla_scoreboard", "teamed", team != null,
                "owned", label != null, "team", label);
        if (label != null) {
            out.addProperty("registered", team.getRegisteredName());
            out.addProperty("size", team.getMembershipCollection().size());
        }
        return out;
    }

    void close(ForgeContext ctx) {
        if (owned.isEmpty()) return;
        Scoreboard board = ctx.world.getScoreboard();
        for (String name : assigned) {
            ScorePlayerTeam team = board.getPlayersTeam(name);
            if (team != null && owned.containsValue(team) && board.getTeam(team.getRegisteredName()) == team) {
                board.removePlayerFromTeam(name, team);
            }
        }
        for (ScorePlayerTeam team : owned.values()) {
            if (board.getTeam(team.getRegisteredName()) == team && team.getMembershipCollection().isEmpty()) {
                board.removeTeam(team);
            }
        }
        assigned.clear();
        owned.clear();
    }
}
