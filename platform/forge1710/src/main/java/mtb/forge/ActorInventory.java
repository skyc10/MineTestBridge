package mtb.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import java.util.Arrays;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import mtb.core.Problem;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.IInventory;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.tileentity.TileEntityChest;

import static mtb.core.Json.arr;
import static mtb.core.Json.num;
import static mtb.core.Json.obj;
import static mtb.core.Json.pos;
import static mtb.core.Json.str;
import static mtb.forge.ActorWorld.at;
import static mtb.forge.ActorWorld.permitted;

/** Only box coordinates are retained. Never hold a tile reference across ticks or unloads. */
final class ActorInventory {
    private final Map<String, int[]> boxes = new LinkedHashMap<>();

    void bind(JsonObject step, int[] a) {
        boxes.put(step.get("id").getAsString() + ".box", a);
    }

    private int[] resolve(String target) {
        int[] a = boxes.get(target);
        if (a == null) throw new Problem("UNKNOWN_BOX", "Expected an earlier fixture box: " + target);
        return a;
    }

    static String key(ItemStack s) {
        return Item.itemRegistry.getNameForObject(s.getItem());
    }

    static JsonElement stack(ItemStack s) {
        if (s == null) return JsonNull.INSTANCE;
        return obj("item", key(s), "meta", s.getItemDamage(), "count", s.stackSize,
                "tagged", s.hasTagCompound());
    }

    static JsonArray slots(IInventory source) {
        JsonArray result = new JsonArray();
        for (int i = 0; i < source.getSizeInventory(); i++) {
            ItemStack s = source.getStackInSlot(i);
            if (s != null) {
                JsonObject item = stack(s).getAsJsonObject();
                item.addProperty("slot", i);
                result.add(item);
            }
        }
        return result;
    }

    static int count(IInventory source, ItemStack filter) {
        int total = 0;
        for (int i = 0; i < source.getSizeInventory(); i++) {
            ItemStack s = source.getStackInSlot(i);
            if (s != null && s.isItemEqual(filter)) total += s.stackSize;
        }
        return total;
    }

    private static ItemStack filter(JsonObject step) {
        String key = step.get("item").getAsString();
        Item item = (Item)Item.itemRegistry.getObject(key);
        if (item == null || !key.equals(Item.itemRegistry.getNameForObject(item))) {
            throw new Problem("UNKNOWN_ITEM", key);
        }
        int meta = num(step, "meta", 0);
        if (meta < 0 || meta > 32767) throw new Problem("INVALID_META", "Item damage 0..32767");
        ItemStack sample = new ItemStack(item, 1, meta);
        if (sample.getItemDamage() != meta) throw new Problem("INVALID_META", key);
        return sample;
    }

    static ItemStack supply(ForgeContext ctx, JsonObject step) {
        permitted(ctx, step.get("item").getAsString());
        ItemStack s = filter(step);
        int quantity = num(step, "count", 1);
        if (quantity < 1 || quantity > Math.min(64, s.getMaxStackSize())) {
            throw new Problem("INVALID_COUNT", "Requires one valid stack");
        }
        s.stackSize = quantity;
        return s;
    }

    static JsonObject give(ForgeContext ctx, JsonObject step, EntityPlayerMP p) {
        ItemStack s = supply(ctx, step);
        int slot = num(step, "slot", p.inventory.getFirstEmptyStack());
        if (slot < 0 || slot >= p.inventory.mainInventory.length) {
            throw new Problem("INVALID_SLOT", "Requires an empty main inventory slot");
        }
        if (p.inventory.getStackInSlot(slot) != null) throw new Problem("OCCUPIED", "Player slot " + slot);
        p.inventory.setInventorySlotContents(slot, s);
        return obj("slot", slot, "supplied", stack(p.inventory.getStackInSlot(slot)));
    }

    JsonObject execute(ForgeContext ctx, JsonObject step, JsonObject evidence) {
        String op = step.get("op").getAsString();
        switch (op) {
            case "fixture.attachBox":
                int[] a = pos(step, "at");
                ctx.charge(1);
                TileEntityChest box = ActorWorld.chest(ctx, a);
                ActorWorld.single(ctx, a);
                bind(step, a);
                return obj("xyz", a, "box", step.get("id").getAsString() + ".box", "slots", slots(box));
            case "inventory.read":
                return read(ctx, step);
            case "inventory.inspect":
                return inspect(ctx, step.get("target").getAsString(), null);
            case "player.transfer":
                return transfer(ctx, step, evidence);
            case "player.swap":
                return swap(ctx, step, evidence);
            case "player.race":
                return race(ctx, step, evidence);
            default:
                throw new Problem("UNSUPPORTED", op);
        }
    }

    private JsonObject inspect(ForgeContext ctx, String target, ItemStack filter) {
        IInventory source;
        JsonObject info = obj("target", target);
        ctx.charge(1);
        if (boxes.containsKey(target)) {
            int[] a = resolve(target);
            source = ActorWorld.chest(ctx, a);
            ActorWorld.single(ctx, a);
            info.add("xyz", arr(a[0], a[1], a[2]));
        } else {
            ActorOps.Member member = ctx.actors.member(ctx, target);
            source = member.online().inventory;
            if (member.positioned) info.add("xyz", ActorWorld.xyz(member.entity));
        }
        info.addProperty("size", source.getSizeInventory());
        info.add("slots", slots(source));
        if (filter != null) info.addProperty("count", count(source, filter));
        return info;
    }

    private JsonObject read(ForgeContext ctx, JsonObject step) {
        ItemStack item = filter(step);
        JsonArray targets = step.getAsJsonArray("targets");
        if (targets.size() < 1 || targets.size() > 32) throw new Problem("INVALID_ARGUMENT", "1..32 targets");
        JsonArray counts = new JsonArray(), inventories = new JsonArray();
        Set<String> seen = new HashSet<>();
        int total = 0;
        JsonObject result = obj("item", key(item), "meta", item.getItemDamage());
        for (JsonElement t : targets) {
            String id = t.getAsString();
            String unique = boxes.containsKey(id) ? Arrays.toString(resolve(id)) : id;
            if (!seen.add(unique)) throw new Problem("DUPLICATE_TARGET", "Repeated inventory " + id);
            JsonObject snapshot = inspect(ctx, id, item);
            counts.add(snapshot.get("count"));
            total += snapshot.get("count").getAsInt();
            inventories.add(snapshot);
        }
        result.add("counts", counts);
        result.add("inventories", inventories);
        result.addProperty("total", total);
        JsonElement point = readLocation(inventories);
        if (point != null) result.add("xyz",point);
        return result;
    }

    /** A total across different chests has no single failure position. Use the existing snapshots only. */
    JsonElement readLocation(JsonArray inventories) {
        JsonElement point = null;
        for (JsonElement entry : inventories) {
            JsonObject snapshot = entry.getAsJsonObject();
            if (boxes.containsKey(snapshot.get("target").getAsString())) {
                if (point != null) return null;
                point = snapshot.get("xyz");
            }
        }
        return point == null ? inventories.get(0).getAsJsonObject().get("xyz") : point;
    }

    private JsonObject transfer(ForgeContext ctx, JsonObject step, JsonObject evidence) {
        ActorOps.requireWrite(ctx, ctx.actorId);
        String from = step.get("from").getAsString(), to = step.get("to").getAsString();
        boolean withdrawing = boxes.containsKey(from);
        if (withdrawing == boxes.containsKey(to)) {
            throw new Problem("INVALID_TARGET", "Expected one actor and one earlier box");
        }
        String id = withdrawing ? to : from;
        int[] a = resolve(withdrawing ? from : to);
        evidence.add("xyz", arr(a[0],a[1],a[2]));
        ActorOps.requireWrite(ctx, id);
        ActorOps.Member member = ctx.actors.member(ctx, id);
        member.located();
        member.prepare(ctx);
        ctx.charge(1);
        TileEntityChest box = ActorWorld.chest(ctx, a);
        evidence.add("before", snapshot(ctx, member, box));
        try {
            ItemStack requested = supply(ctx, step);
            ActorWorld.single(ctx, a);
            ActorTrade trade = new ActorTrade(ctx, member, box, a, requested, withdrawing);
            evidence.add("transaction", trade.log);
            trade.prepare(num(step, "fromSlot", -1), num(step, "toSlot", -1));
            trade.click(false);
            member.closeWindow();
            trade.verify();
            trade.log.addProperty("from", from);
            trade.log.addProperty("to", to);
            return trade.log;
        } finally {
            try {
                member.closeWindow();
            } finally {
                evidence.add("after", snapshot(ctx, member, box));
            }
        }
    }

    private JsonObject swap(ForgeContext ctx, JsonObject step, JsonObject evidence) {
        String id = str(step,"actor",ctx.actorId);
        ActorOps.requireWrite(ctx,id);
        String reference = str(step,"box","");
        int[] a = resolve(reference);
        evidence.add("xyz",arr(a[0],a[1],a[2]));
        int slot = num(step,"slot",-1), hotbar = num(step,"hotbar",-1);
        ActorSwap.range(slot,hotbar,a);
        ActorOps.Member member = ctx.actors.member(ctx,id);
        EntityPlayerMP player = member.located();
        member.prepare(ctx);
        ctx.charge(1);
        TileEntityChest box = ActorWorld.chest(ctx,a);
        ActorWorld.single(ctx,a);
        ActorSwap swap = new ActorSwap(player.inventory,box,slot,hotbar,a);
        JsonArray receipts = new JsonArray();
        JsonObject log = obj("xyz",a, "actor",id, "kind",member.kind, "networked",false, "tick",ctx.tick,
                "uuid",player.getUniqueID().toString(), "profile",player.getGameProfile().getName(),
                "box",reference, "slot",slot, "hotbar",hotbar, "path","NetHandlerPlayServer.processClickWindow",
                "mode",2, "before",swap.snapshot(), "receipts",receipts, "clicks",swap.clicks,
                "accepted",false, "verifiedAfterClose",false);
        evidence.add("before",snapshot(ctx,member,box));
        evidence.add("transaction",log);
        if (player.openContainer != player.inventoryContainer) throw at("BUSY","Window already open",a);
        try {
            swap.authorize(ctx);
            ActorConnection handler = (ActorConnection)player.playerNetServerHandler;
            ContainerChest window = ActorTrade.open(ctx,player,box,a,log);
            swap.run(player,window,(hovered,button) -> {
                if (player.playerNetServerHandler != handler || ActorWorld.chest(ctx,a) != box) {
                    throw at("TRANSACTION_MISMATCH","Chest or player transport changed during exchange",a);
                }
                if (!handler.numberKey(hovered,button,receipts)) {
                    throw at("TRANSACTION_REJECTED","Server rejected hotbar number key",a);
                }
            });
            log.addProperty("accepted",true);
            member.closeWindow();
            if (ActorWorld.chest(ctx,a) != box) throw at("CONSERVATION","Original chest is no longer present",a);
            ActorWorld.single(ctx,a);
            swap.verifyAfterClose(player);
            log.addProperty("verifiedAfterClose",true);
            return log;
        } finally {
            try {
                member.closeWindow();
            } finally {
                log.add("after",swap.snapshot());
                evidence.add("after",snapshot(ctx,member,box));
            }
        }
    }

    private static JsonObject snapshot(ForgeContext ctx, ActorOps.Member member, TileEntityChest box) {
        return obj("player", member.state(ctx), "box", slots(box));
    }

    private static JsonObject snapshot(ForgeContext ctx, ActorOps.Member[] members, TileEntityChest box) {
        return obj("players", arr(members[0].state(ctx),members[1].state(ctx)), "box", slots(box));
    }

    private static int[] counts(ActorOps.Member[] members, TileEntityChest box, ItemStack item) {
        return new int[]{count(members[0].online().inventory, item), count(members[1].online().inventory, item),
                count(box, item)};
    }

    private JsonObject race(ForgeContext ctx, JsonObject step, JsonObject evidence) {
        ActorOps.requireWrite(ctx, ctx.actorId);
        JsonArray ids = step.getAsJsonArray("contenders");
        if (ids.size() != 2 || ids.get(0).equals(ids.get(1))) {
            throw new Problem("INVALID_ARGUMENT", "Two distinct contenders are required");
        }
        ActorOps.Member[] members = {ctx.actors.member(ctx, ids.get(0).getAsString()),
                ctx.actors.member(ctx, ids.get(1).getAsString())};
        String source = step.get("from").getAsString();
        int[] a = resolve(source);
        evidence.add("xyz", arr(a[0],a[1],a[2]));
        ctx.charge(2);
        TileEntityChest box = ActorWorld.chest(ctx, a);
        ActorWorld.single(ctx, a);
        ItemStack requested = supply(ctx, step);
        // A contest is an explicit write task. Prepare both real inventories so the denied actor's
        // balance is observed, never inferred as zero. Only authorized contenders may interact.
        JsonArray prepared = new JsonArray();
        evidence.add("preparedActors", prepared);
        for (ActorOps.Member member : members) {
            if (ctx.allowed(member.id)) member.located();
            if (member.declared()) prepared.add(new com.google.gson.JsonPrimitive(member.id));
            member.prepare(ctx);
        }
        int[] before = counts(members, box, requested);
        if (before[2] != 1) throw at("PRECONDITION", "Contest requires one item in chest", a);
        JsonArray attempts = new JsonArray();
        ActorTrade[] trades = new ActorTrade[2];
        ActorBalance[] deniedBags = new ActorBalance[2];
        JsonObject result = obj("xyz", a, "contenders", ids, "tick", ctx.tick, "from", source,
                "beforeCounts", before, "attempts", attempts, "networked", false, "preparedActors", prepared);
        evidence.add("race", result);
        result.add("before", snapshot(ctx, members, box));
        try {
            // Both actors see the same last stack before either actor can change the container.
            for (int i = 0; i < 2; i++) {
                ActorOps.Member member = members[i];
                if (!ctx.allowed(member.id)) {
                    deniedBags[i] = new ActorBalance(member.online().inventory);
                    attempts.add(obj("actor", member.id, "tick", ctx.tick, "code", "PERMISSION_DENIED",
                            "accepted", false, "kind", member.kind, "networked", false,
                            "uuid", member.online().getUniqueID().toString()));
                    continue;
                }
                ActorTrade trade = new ActorTrade(ctx, member, box, a, requested, true);
                trades[i] = trade;
                attempts.add(trade.log);
                trade.prepare(-1, -1);
            }
            int successes = 0;
            for (ActorTrade trade : trades) {
                if (trade != null && trade.click(true)) successes++;
            }
            for (int i = 0; i < members.length; i++) if (trades[i] != null) members[i].closeWindow();
            int[] after = counts(members, box, requested);
            result.add("counts", arr(after[0], after[1], after[2]));
            result.addProperty("successes", successes);
            for (int i = 0; i < 2; i++) {
                if (trades[i] != null) trades[i].verifyContest();
                else deniedBags[i].unchanged(a);
                int delta = trades[i] != null && trades[i].accepted ? 1 : 0;
                if (after[i] != before[i] + delta || members[i].online().inventory.getItemStack() != null) {
                    throw at("CONSERVATION", "Contest inventory changed unexpectedly", a);
                }
            }
            if (ActorWorld.chest(ctx, a) != box || successes > 1 || after[2] != before[2] - successes) {
                throw at("CONSERVATION", "Contest chest balance mismatch", a);
            }
            return result;
        } finally {
            try {
                for (int i = 0; i < members.length; i++) if (trades[i] != null) members[i].closeWindow();
            } finally {
                result.add("after", snapshot(ctx, members, box));
            }
        }
    }
}
