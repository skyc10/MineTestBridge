package mtb.biotech.server;

import com.cleanroommc.modularui.screen.ModularContainer;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import mtb.biotech.BioTechMod;
import mtb.biotech.Manual;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import mtb.client.server.ClientRelay;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import net.minecraft.command.ICommand;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.server.MinecraftServer;

import static mtb.biotech.Manual.require;
import static mtb.core.Json.obj;

/** Own one paired, server-authorized manual window in one task. */
final class ManualAdapter implements ForgeAdapter {
    private final ClientRelay relay = new ClientRelay();
    private EntityPlayerMP player;
    private ModularContainer window;
    private int windowId;
    private JsonObject command, page;
    private long observed;
    private String image;
    private int turns;

    @Override public JsonObject execute(ForgeContext ctx, JsonObject step) {
        try {
            require("real_client".equals(ctx.actorKind) && ctx.allowed(ctx.actorId)
                            && (!ctx.scenario.has("actors") || ctx.scenario.getAsJsonArray("actors").size() == 0),
                    "PERMISSION_DENIED", "Use a single writable paired actor");
            EntityPlayerMP live = relay.player(ctx);
            MinecraftServer server = MinecraftServer.getServer();
            require(server.getCurrentPlayerCount() == 1, "CAPTURE_PRIVATE", "Use a private single-client test");
            require(player == null || player == live, "CLIENT_RECONNECTED", "Manual owner changed");
            Manual.empty(live);
            String op = Json.str(step,"op","");
            if (command == null) begin(ctx, step, op, live, server);
            JsonObject response = relay.exchange(ctx, command);
            if (response == null) return null;
            require(live.func_147096_v() == EntityPlayer.EnumChatVisibility.HIDDEN,
                    "BIO_CHAT", "The private chat setting was not restored");
            JsonObject result = confirm(ctx, op, response);
            command = null;
            return result;
        } catch (ClientFailure error) {
            throw new Problem(error.code, error.getMessage());
        } catch (IllegalArgumentException | ArithmeticException | IllegalStateException error) {
            throw new Problem("CLIENT_PROTOCOL", "Malformed manual response");
        }
    }

    private void begin(ForgeContext ctx, JsonObject step, String op, EntityPlayerMP live, MinecraftServer server) {
        require(live.func_147096_v() == EntityPlayer.EnumChatVisibility.HIDDEN,
                "BIO_CHAT", "Start with private chat settings");
        image = null;
        command = obj("op",op,"id",step.get("id"));
        if (BioTechMod.OPEN.equals(op)) {
            require(player == null && live.openContainer == live.inventoryContainer,
                    "BIO_WINDOW", "Use a clear screen. Only one manual opening is allowed per task");
            Object handler = server.getCommandManager().getCommands().get("biobook");
            require(handler instanceof ICommand
                    && "biotech.platform.gtnh.story.StoryService".equals(handler.getClass().getName())
                    && ((ICommand) handler).canCommandSenderUseCommand(live),
                    "BIO_COMMAND", "The public manual command is unavailable for this player");
            player = live;
            return;
        }
        require(BioTechMod.INSPECT.equals(op) || BioTechMod.TURN.equals(op) || BioTechMod.CLOSE.equals(op),
                "UNSUPPORTED", "Unknown manual operation");
        require(window != null && page != null && live == player, "BIO_WINDOW", "Open the manual in this task first");
        checkWindow();
        require(page.equals(Manual.leaf(window)), "BIO_CHANGED", "The server leaf changed outside the task");
        command.addProperty("windowId", windowId);
        command.addProperty("frameSha256", Wire.string(page,"frameSha256"));
        if (BioTechMod.TURN.equals(op)) {
            require(++turns <= 32, "BIO_LIMIT", "At most 32 manual button presses per task");
            String button = Wire.string(step,"button");
            Manual.button(button, page);
            command.addProperty("button", button);
        }
        if (step.has("capture")) image = capture(ctx, Wire.string(step,"capture"));
    }

    private void checkWindow() {
        require(Manual.window(player,false) == window && window.windowId == windowId
                        && window.canInteractWith(player), "BIO_WINDOW", "The manual window or permissions changed");
    }

    private String capture(ForgeContext ctx, String id) {
        for (JsonElement element : ctx.scenario.getAsJsonArray("steps")) {
            JsonObject s = element.getAsJsonObject();
            if (!id.equals(Json.str(s,"id",""))) continue;
            if ("client.capture".equals(Json.str(s,"op","")) && Json.flag(s,"gui") && ctx.results.containsKey(id)) {
                JsonObject result = ctx.results.get(id);
                JsonObject c = result.getAsJsonObject("client"), server = result.getAsJsonObject("server");
                JsonObject info = c.getAsJsonObject("image");
                if ("network_client".equals(Json.str(result,"source",""))
                        && Json.flag(c,"gui") && Json.flag(c,"restored") && Json.num(c,"settledFrames",0) >= 2
                        && "GuiContainerWrapper".equals(Json.str(c,"screenClass",""))
                        && Json.num(c,"windowId",0) == windowId && Json.num(server,"windowId",0) == windowId
                        && Wire.number(server.get("tick"),observed,ctx.tick) >= observed && info != null
                        && Json.num(info,"bytes",0) > 0 && ("visual/" + id + ".png").equals(Json.str(info,"path",""))
                        && Json.str(info,"sha256","").matches("[a-f0-9]{64}")) return Wire.string(info,"sha256");
            }
            break;
        }
        throw new Problem("BIO_CAPTURE", "Expected a confirmed image of the current manual leaf");
    }

    private JsonObject confirm(ForgeContext ctx, String op, JsonObject response) {
        if (BioTechMod.OPEN.equals(op)) {
            window = Manual.window(player,false);
            windowId = window.windowId;
        }
        require(Wire.number(response.get("windowId"),1,255) == windowId,
                "BIO_WINDOW", "Client and server window mismatch");
        JsonObject server = obj("confirmed",true,"tick",ctx.tick,"windowId",windowId,
                "chatHidden",true,"targetVersion",BioTechMod.TARGET);
        if (BioTechMod.CLOSE.equals(op)) {
            require(player.openContainer == player.inventoryContainer && Json.flag(response,"closed"),
                    "WINDOW_STILL_OPEN", "The manual did not close on both ends");
            window = null;
            page = null;
            server.addProperty("closed",true);
        } else {
            checkWindow();
            JsonObject next = Manual.leaf(window);
            require(next != null && next.equals(response.get("leaf"))
                    && "biotech".equals(Json.str(response,"owner",""))
                    && Manual.PANEL.equals(Json.str(response,"panel",""))
                    && "GuiContainerWrapper".equals(Json.str(response,"screenClass",""))
                    && window.inventorySlots.size() == Json.num(response,"slotCount",-1),
                    "BIO_DESYNC", "The two endpoints disagree about the manual");
            if (page != null) {
                boolean changed = !Wire.string(next,"frameSha256").equals(Wire.string(page,"frameSha256"));
                require(BioTechMod.TURN.equals(op) == changed, "BIO_CHANGED", "Unexpected manual revision");
            }
            page = next;
            observed = ctx.tick;
            server.addProperty("frameSha256",Wire.string(page,"frameSha256"));
            server.add("page",page.get("page"));
            if (image != null) server.addProperty("captureSha256",image);
        }
        return obj("source","network_client","client",response,"server",server);
    }

    @Override public void close(ForgeContext ctx) {
        try {
            if (window != null && player.openContainer == window && window.windowId == windowId
                    && player.inventory.getItemStack() == null && !player.isDead && player.worldObj == ctx.world
                    && player.playerNetServerHandler != null && player.playerNetServerHandler.netManager.isChannelOpen()) {
                player.closeScreen();
            }
        } finally {
            relay.close();
        }
    }
}
