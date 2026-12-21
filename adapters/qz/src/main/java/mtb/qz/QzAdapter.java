package mtb.qz;

import club.heiqi.qz_architect.core.content.ContentSemantics;
import club.heiqi.qz_architect.core.instance.Materials;
import club.heiqi.qz_architect.platform.forge.content.ForgeVanillaStateCodec;
import club.heiqi.qz_architect.platform.forge.instance.ForgeStoredItems;
import club.heiqi.qz_architect.platform.forge.remote.ForgeLink;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import mtb.client.server.ClientRelay;
import mtb.core.Contract;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.Adapters;
import mtb.forge.ForgeAdapter;
import mtb.forge.ForgeContext;
import net.minecraft.block.Block;
import net.minecraft.entity.player.EntityPlayerMP;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;

import static mtb.core.Json.obj;

/** One authenticated projection per task. The only inventory write here is an explicit fixture. */
public final class QzAdapter implements ForgeAdapter {
    private final ClientRelay relay = new ClientRelay();
    private FutureTask<CardData> decode;
    private CardData card;
    private EntityPlayerMP owner;
    private ForgeLink hostLink;
    private Placement place;
    private String instance;
    private long revision;
    private boolean reopened, prepared, reconciled, built, removed;
    private JsonObject command;
    private int[] issued, before, outstanding;
    private JsonArray issuedSlots;
    private int batch, batchItems, totalIssued, totalMoved;
    private long started;

    static void register() {
        Adapters.register("qz", "0.4.0", QzAdapter::new, "qz.read", "qz.project", "qz.reopen",
                "qz.provision", "qz.prepare", "qz.construct", "qz.inspect", "qz.remove");
    }

    private static void require(boolean valid, String message) {
        if (!valid) throw new Problem("QZ_PRECONDITION", message);
    }

    private static Path file(String code) throws IOException {
        Path folder = Paths.get("").toRealPath();
        for (String part : new String[]{"mtb-qz", "cards"}) {
            folder = folder.resolve(part);
            BasicFileAttributes attrs = Files.readAttributes(folder, BasicFileAttributes.class,
                    LinkOption.NOFOLLOW_LINKS);
            if (!attrs.isDirectory() || attrs.isOther() || attrs.isSymbolicLink() || !folder.toRealPath().equals(folder))
                throw new IOException("Card directory must be local and unlinked");
        }
        Path path = folder.resolve(code + ".png");
        if (!path.getParent().equals(folder) || !path.toRealPath().equals(path))
            throw new IOException("Invalid card path");
        return path;
    }

    private JsonObject read(ForgeContext ctx, JsonObject step) {
        require(card == null, "Use a separate task for each card");
        if (decode == null) {
            String code = Json.str(step, "card", "");
            String sha = Json.str(step, "sha256", "");
            require(Contract.id(code) && sha.matches("[0-9a-f]{64}"), "Expected card ID and SHA-256");
            int limit = ctx.scenario.getAsJsonObject("limits").get("maxBlocks").getAsInt();
            ContentSemantics semantics = ContentSemantics.snapshot();
            // The worker never receives a Minecraft world, entity or inventory.
            decode = new FutureTask<>(() -> new CardData(file(code), sha, limit, semantics));
            Thread task = new Thread(decode, "MTB Qz card verification");
            task.setDaemon(true);
            task.start();
            return null;
        }
        if (!decode.isDone()) return null;
        try {
            card = decode.get();
            JsonObject result = card.summary();
            result.addProperty("card", step.get("card").getAsString());
            result.addProperty("source", "Qz PngCardReader + BodyReader");
            return result;
        } catch (ExecutionException ex) {
            Throwable failure = ex.getCause();
            String message = failure.getMessage();
            if (message == null || message.length() > 160 || message.contains("/") || message.contains("\\"))
                message = failure.getClass().getSimpleName();
            throw new Problem("QZ_CARD", "Cannot verify staged PNG. " + message);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new Problem("QZ_INTERRUPTED", "Card read interrupted");
        }
    }

    private void checkMaterials(ForgeContext ctx) {
        for (int i = 1; i < card.palette.size(); ++i) {
            CardData.Tile tile = card.palette.get(i);
            if (!ctx.writable(tile.key)) throw new Problem("PERMISSION_DENIED", "Material disabled " + tile.key);
            Block block = Block.getBlockFromName(tile.key);
            Item item = block == null ? null : Item.getItemFromBlock(block);
            require(item != null && tile.key.equals(Block.blockRegistry.getNameForObject(block))
                    && tile.key.equals(Item.itemRegistry.getNameForObject(item)) && !block.hasTileEntity(tile.meta),
                    "Unavailable or non-trivial block " + tile.key);
            require(ForgeVanillaStateCodec.transformSpatial(tile.key, tile.meta, place.transform) == tile.meta,
                    "This adapter accepts invariant building materials only");
        }
    }

    private void begin(ForgeContext ctx, JsonObject step, String op) {
        require(card != null && !removed, "Read one card before using a projection");
        boolean open = "qz.project".equals(op) || "qz.reopen".equals(op);
        if (open) {
            require(place == null, "One projection per task");
            try {
                place = new Placement(card, step);
            } catch (ArithmeticException overflow) {
                throw new Problem("OUT_OF_BOUNDS", "Qz transform overflow");
            }
            // A restricted task must fail before projection or stock transfer if Qz's lighting
            // neighbourhood would leave the authorized test area or exceed the chunk limit.
            boolean needsHalo = false;
            for (JsonElement element : ctx.scenario.getAsJsonArray("steps")) {
                String action = Json.str(element.getAsJsonObject(), "op", "");
                if ("qz.construct".equals(action) || "qz.inspect".equals(action)) needsHalo = true;
            }
            place.check(ctx, needsHalo);
            checkMaterials(ctx);
            reopened = "qz.reopen".equals(op);
            if (reopened) {
                String requested = Json.str(step, "instance", "");
                require(requested.matches("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"), "Invalid instance UUID");
                instance = requested;
            } else {
                // Initial unrotated ToolSession.place and final transformed box must both be in bounds.
                ctx.check(Math.addExact(place.min[0], card.width - 1), place.max[1],
                        Math.addExact(place.min[2], card.length - 1));
            }
        } else {
            require(instance != null, "Project the staged card first");
            require(!reopened || "qz.inspect".equals(op), "Reopened instances are read-only");
        }
        if ("qz.provision".equals(op)) {
            require(!built && batch < 200, "Cannot issue another batch after construction or the batch limit");
            int limit = Json.num(step, "batchItems", 0);
            require(limit >= 0 && limit <= Materials.MAX_SOURCES * 64, "Batch exceeds the Qz source limit");
            if (issued != null) {
                require(prepared && reconciled && remaining() > 0, "Previous batch unsettled or demand exhausted");
                require(limit == batchItems && limit > 0 && Json.num(step, "deficit", 0) == 0,
                        "Changing the batch size or applying a second deficit is not allowed");
            }
        }
        if ("qz.prepare".equals(op) || "qz.remove".equals(op)) checkPage(op);
        if ("qz.prepare".equals(op)) {
            require(issued != null && !prepared && !built, "Use a fresh qz.provision batch first");
            require(owner.openContainer == owner.inventoryContainer && owner.inventory.getItemStack() == null,
                    "Close the test player's window and empty the cursor");
            before = counts();
            require(Arrays.equals(issued, before), "Test inventory changed after qz.provision");
        }
        if ("qz.construct".equals(op) || "qz.inspect".equals(op)) {
            if ("qz.construct".equals(op)) {
                require(!built, "A second build is not replay-safe");
                require(issued == null || (prepared && reconciled && remaining() == 0 && totalIssued == totalMoved),
                        "Finish and reconcile all planned supply batches first");
            }
            place.check(ctx, true);
            ctx.charge(card.cells.length);
        }
        started = ctx.tick;
        command = obj("op", op, "id", step.get("id"), "actorUuid", owner.getUniqueID().toString(),
                "identity", card.identity.toString(), "sizeXYZ", new int[]{card.width, card.height, card.length},
                "at", place.min, "min", place.min, "basis", place.transform.basis(), "worldAnchor", place.anchor());
        if (instance != null) command.addProperty("instance", instance);
        if (revision > 0) command.addProperty("revision", revision);
        if ("qz.prepare".equals(op)) {
            boolean manual = Json.flag(step, "bySlot");
            require(issuedSlots != null && (!manual || issuedSlots.size() > 0), "Expected a physical issue receipt");
            // Only issuedSlots authorizes fillMaterial. checkSlots never selects the manual path.
            command.add(manual ? "issuedSlots" : "checkSlots", issuedSlots);
        }
    }

    private Problem sourceProblem(String code, String message, String op, int slot) {
        Problem problem = new Problem(code, message, place.min);
        problem.details.addProperty("operation", op);
        problem.details.addProperty("inventorySlots", owner.inventory.mainInventory.length);
        problem.details.addProperty("sourceLimit", Materials.MAX_SOURCES);
        problem.details.addProperty("freeSlots", SourceSlots.free(owner.inventory.mainInventory).size());
        if (slot >= 0) problem.details.addProperty("sourceSlot", slot);
        problem.details.addProperty("issued", totalIssued);
        problem.details.addProperty("lastConfirmedMoved", totalMoved);
        problem.details.addProperty("automaticRetry", false);
        return problem;
    }

    /** Match the host's read-only material page, without exporting or moving unrelated player items. */
    private void checkPage(String op) {
        ItemStack[] inventory = owner.inventory.mainInventory;
        int outside = SourceSlots.outside(inventory, slot -> {
            try {
                return ForgeStoredItems.key(inventory[slot]) != null;
            } catch (IOException | RuntimeException unreadable) {
                throw sourceProblem("QZ_SOURCE_UNREADABLE", "Qz cannot identify an extended source", op, slot);
            }
        });
        if (outside >= 0) {
            throw sourceProblem("QZ_SOURCE_OUT_OF_RANGE",
                    "An existing source is outside the Qz material page. Preserve this inventory.", op, outside);
        }
    }

    private int[] counts() {
        int[] counts = new int[card.palette.size() - 1];
        for (ItemStack stack : owner.inventory.mainInventory) {
            if (stack == null) continue;
            String name = Item.itemRegistry.getNameForObject(stack.getItem());
            for (int i = 0; i < counts.length; i++) {
                CardData.Tile tile = card.palette.get(i + 1);
                if (tile.key.equals(name) && tile.meta == stack.getItemDamage()) {
                    require(!stack.hasTagCompound(), "Ambiguous material with NBT in test player's inventory");
                    counts[i] += stack.stackSize;
                }
            }
        }
        return counts;
    }

    /**
     * The game's connection can remain open after DedicatedHost retires an individual Qz session.
     * Observe the public host link on the server tick, even when the paired client is unresponsive.
     * Never drive the link, acknowledge packets, reopen an instance or retransmit a command here.
     */
    private void checkHost(String op) {
        ForgeLink live = ForgeLink.open(owner.playerNetServerHandler.netManager, owner);
        if (hostLink == null) hostLink = live;
        if (live == hostLink && live.ready()) return;
        boolean pending = command != null;
        Problem problem = new Problem(pending ? "QZ_CHANNEL_CLOSED" : "QZ_CHANNEL_UNAVAILABLE",
                "Qz link unavailable. Preserve this instance and inspect inventory and world before any retry.",
                place == null ? null : place.min);
        problem.details.addProperty("operation", op);
        problem.details.addProperty("unconfirmedReceipt", pending);
        problem.details.addProperty("automaticRetry", false);
        problem.details.addProperty("issued", totalIssued);
        problem.details.addProperty("lastConfirmedMoved", totalMoved);
        if (instance != null) problem.details.addProperty("instance", instance);
        if (issued != null) problem.details.add("observedBackpack", Json.value(counts()));
        throw problem;
    }

    private int remaining() {
        int total = 0;
        for (int count : outstanding) total += count;
        return total;
    }

    private JsonObject provision(ForgeContext ctx, JsonObject step) {
        require(owner.openContainer == owner.inventoryContainer && owner.inventory.getItemStack() == null,
                "Close the test player's window and empty the cursor");
        checkPage("qz.provision");
        ItemStack[] inventory = owner.inventory.mainInventory;
        List<Integer> free = SourceSlots.free(inventory);
        int[] original = counts();
        for (int existing : original) require(existing == 0, "Test player already carries building materials");
        if (outstanding == null) {
            int deficit = Json.num(step, "deficit", 0);
            require(deficit <= card.cells.length - card.preserve, "Deficit exceeds total material needs");
            batchItems = Json.num(step, "batchItems", 0);
            outstanding = new int[original.length];
            for (int i = 0; i < outstanding.length; ++i) {
                int wanted = card.palette.get(i + 1).count;
                int missing = Math.min(deficit, wanted);
                outstanding[i] = wanted - missing;
                deficit -= missing;
            }
        }
        int limit = batchItems > 0 ? batchItems : remaining();
        int[] planned = new int[outstanding.length];
        List<ItemStack> stacks = new ArrayList<>();
        int total = 0;
        for (int i = 1; i < card.palette.size() && total < limit; ++i) {
            CardData.Tile tile = card.palette.get(i);
            int left = Math.min(limit - total, outstanding[i - 1]);
            planned[i - 1] = left;
            Block block = Block.getBlockFromName(tile.key);
            while (left > 0) {
                if (stacks.size() >= free.size())
                    throw sourceProblem("QZ_SOURCE_CAPACITY", "Insufficient empty Qz source slots for this batch",
                            "qz.provision", -1);
                ItemStack stack = new ItemStack(block, 1, tile.meta);
                stack.stackSize = Math.min(Math.min(left, 64),
                        Math.min(stack.getMaxStackSize(), owner.inventory.getInventoryStackLimit()));
                require(stack.stackSize > 0, "Invalid item stack size");
                stacks.add(stack);
                total += stack.stackSize;
                left -= stack.stackSize;
            }
        }
        ctx.charge(total);
        issuedSlots = new JsonArray();
        for (int i = 0; i < stacks.size(); ++i) {
            ItemStack stack = stacks.get(i);
            int slot = free.get(i);
            issuedSlots.add(obj("slot", slot, "item", Item.itemRegistry.getNameForObject(stack.getItem()),
                    "meta", stack.getItemDamage(), "count", stack.stackSize));
            owner.inventory.setInventorySlotContents(slot, stack);
        }
        owner.inventory.markDirty();
        owner.inventoryContainer.detectAndSendChanges();
        issued = counts();
        require(Arrays.equals(issued, planned), "Issued inventory differs from the planned batch");
        for (int i = 0; i < planned.length; ++i) outstanding[i] -= planned[i];
        prepared = false;
        reconciled = false;
        totalIssued += total;
        batch++;
        return obj("mode", "fixture", "before", original, "counts", issued, "issued", total, "slots", stacks.size(),
                "batch", batch, "totalIssued", totalIssued, "remaining", remaining(), "issuedSlots", issuedSlots,
                "inventorySlots", inventory.length, "sourceLimit", Materials.MAX_SOURCES, "freeSlots", free.size());
    }

    @Override public JsonObject execute(ForgeContext ctx, JsonObject step) {
        String op = Json.str(step, "op", "");
        if ("qz.read".equals(op)) return read(ctx, step);
        if (!"real_client".equals(ctx.actorKind)) throw new Problem("UNSUPPORTED",
                "Qz dedicated ToolSession requires a paired, logged-in client");
        if (!ctx.allowed(ctx.actorId)) throw new Problem("PERMISSION_DENIED", "Client actor is read-only");
        EntityPlayerMP player = relay.player(ctx);
        if (owner == null) owner = player;
        require(owner == player && !owner.capabilities.isCreativeMode, "Use one connected survival player");
        checkHost(op);
        if (command == null) begin(ctx, step, op);
        JsonObject receipt;
        try {
            receipt = relay.exchange(ctx, command);
        } catch (Problem failure) {
            if ("qz.prepare".equals(op)) {
                failure.details.addProperty("operation", op);
                failure.details.addProperty("supplyMethod", Json.flag(step, "bySlot") ? "fillMaterial" : "replenishMaterials");
                failure.details.addProperty("inventorySlots", owner.inventory.mainInventory.length);
                failure.details.addProperty("sourceLimit", Materials.MAX_SOURCES);
                failure.details.addProperty("automaticRetry", false);
                failure.details.addProperty("issued", totalIssued);
                failure.details.addProperty("lastConfirmedMoved", totalMoved);
                try {
                    failure.details.add("observedBackpack", Json.value(counts()));
                } catch (Problem ambiguous) {
                    failure.details.addProperty("backpackIssue", ambiguous.code);
                }
            }
            throw failure;
        }
        if (receipt == null) {
            if ((ctx.tick - started) % 40 == 0) ctx.progress(obj("awaiting", op, "elapsedTicks", ctx.tick - started));
            return null;
        }
        command = null;
        JsonObject server = obj("tick", ctx.tick, "elapsedTicks", ctx.tick - started);
        if ("qz.project".equals(op) || "qz.reopen".equals(op)) {
            String id = receipt.get("instance").getAsString();
            require(UUID.fromString(id).toString().equals(id) && (instance == null || instance.equals(id))
                    && card.identity.toString().equals(receipt.get("identity").getAsString())
                    && Json.value(place.transform.basis()).equals(receipt.get("basis"))
                    && Json.value(place.anchor()).equals(receipt.get("worldAnchor")),
                    "Mismatched Qz placement receipt");
            instance = id;
            revision = receipt.get("revision").getAsLong();
            require(revision > 0, "Invalid Qz revision");
            server.add("min", Json.value(place.min));
            server.add("max", Json.value(place.max));
            server.add("sizeXYZ", Json.value(place.size));
        } else if ("qz.provision".equals(op)) {
            require(Json.flag(receipt, "authorized"), "Client did not authorize inventory preparation");
            server.add("fixture", provision(ctx, step));
        } else if ("qz.prepare".equals(op)) {
            int[] after = counts();
            int moved = 0;
            boolean empty = true;
            for (int i = 0; i < before.length; i++) {
                moved += before[i] - after[i];
                empty &= after[i] == 0;
            }
            String code = Json.str(receipt, "code", "");
            boolean manual = Json.flag(step, "bySlot");
            int sources = Json.num(receipt, "pageSources", -1);
            reconciled = empty && ("OK".equals(code) || "PARTIAL".equals(code))
                    && (manual ? "fillMaterial" : "replenishMaterials").equals(Json.str(receipt, "method", ""))
                    && Json.num(receipt, "checkedSlots", -1) == issuedSlots.size()
                    && sources >= issuedSlots.size() && sources <= Materials.MAX_SOURCES
                    && receipt.has("actualMoved") && receipt.get("actualMoved").getAsLong() == moved
                    && receipt.has("unresolved") && receipt.get("unresolved").getAsLong() == 0
                    && receipt.has("reconstructionUnavailable") && !Json.flag(receipt, "reconstructionUnavailable");
            if (manual) {
                reconciled &= "OK".equals(code) && receipt.has("deposits")
                        && issuedSlots.equals(receipt.get("deposits"));
            } else reconciled &= !receipt.has("deposits");
            if (!reconciled) {
                Problem failure = sourceProblem("QZ_TRANSFER_UNSETTLED",
                        "Material receipt differs from the issued batch or observed backpack", op, -1);
                failure.details.addProperty("supplyMethod", manual ? "fillMaterial" : "replenishMaterials");
                failure.details.addProperty("inventoryDelta", moved);
                failure.details.add("observedBackpack", Json.value(after));
                throw failure;
            }
            totalMoved += moved;
            server.add("before", Json.value(before));
            server.add("after", Json.value(after));
            server.addProperty("moved", moved);
            server.addProperty("batch", batch);
            server.addProperty("reconciled", reconciled);
            server.addProperty("totalMoved", totalMoved);
            server.addProperty("remaining", remaining());
            prepared = true;
        } else if ("qz.construct".equals(op)) {
            built = true;
        } else if ("qz.remove".equals(op)) {
            removed = true;
        }
        return obj("source", "Qz ToolSession", "client", receipt, "server", server,
                "instance", instance, "xyz", place.min);
    }

    @Override public void close(ForgeContext ctx) {
        if (decode != null) decode.cancel(true);
        relay.close();
    }
}
