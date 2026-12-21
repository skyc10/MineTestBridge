package mtb.forge;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import mtb.core.Contract;
import mtb.core.Policy;
import mtb.core.Problem;
import net.minecraft.inventory.InventoryBasic;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.nbt.NBTTagCompound;
import net.minecraft.network.play.client.C0EPacketClickWindow;
import net.minecraft.network.play.server.S32PacketConfirmTransaction;

import static mtb.core.Json.arr;
import static mtb.core.Json.obj;
import static mtb.core.Json.parse;

/** Offline guards and packet codecs. This entry point does not start a world or open a socket. */
public final class ActorChecks {
    private static final String SESSION = "qa-session-01";
    private static final int[] POINT = {520,80,520};
    private static int refusals;

    private static void check(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    private static Problem expect(String code, Runnable operation) {
        try {
            operation.run();
            throw new AssertionError("Expected " + code);
        } catch (Problem p) {
            if (!code.equals(p.code)) throw new AssertionError("Expected " + code + ", got " + p.code, p);
            refusals++;
            return p;
        }
    }

    private static Policy policy(boolean writes) {
        return new Policy(obj("writes",true,"bounds",obj("min",arr(256,64,256),"max",arr(1023,127,1023)),
                "limits",Policy.CEILING,"actors",arr(
                        obj("id","alice","write",true,"kinds",arr("server_actor","fake_player")),
                        obj("id","bob","write",true,"kinds",arr("server_actor")),
                        obj("id","observer","write",false,"kinds",arr("server_actor")),
                        obj("id","viewer","write",true,"kinds",arr("real_client"))),
                "writable",arr("minecraft:stone","minecraft:chest","minecraft:iron_pickaxe","minecraft:furnace",
                        "minecraft:iron_ingot")),
                SESSION,writes);
    }

    // Intentionally no world. Authorization and declaration checks must finish before any game access.
    private static ForgeContext context(boolean writes, String owner) {
        String other = owner.equals("alice") ? "observer" : "alice";
        JsonObject scene = obj("actor",obj("id",owner,"kind","server_actor"),"actors",arr(
                obj("id",other,"kind","server_actor"),obj("id","viewer","kind","real_client")),
                "limits",Policy.CEILING);
        return new ForgeContext(null,null,policy(writes),scene,Collections.emptyMap(),ignored -> {});
    }

    private static void guards() {
        ForgeContext ctx = context(true,"alice");
        ForgeContext denied = context(true,"observer");
        ForgeContext locked = context(false,"alice");
        ActorOps.Member alice = ctx.actors.member(ctx,"alice");
        check(alice.declared() && alice == ctx.actors.member(ctx,"alice"), "Declaration has side effects");
        check(alice.profile.getId().equals(denied.actors.member(denied,"alice").profile.getId()), "Unstable UUID");
        check(!alice.profile.getId().equals(new ActorOps.Member("alice","fake_player").profile.getId()),
                "Server and fake UUIDs overlap");
        expect("UNSUPPORTED", () -> ctx.actors.player(ctx,"viewer"));
        expect("UNKNOWN_ACTOR", () -> ctx.actors.member(ctx,"unknown"));
        expect("PERMISSION_DENIED", () -> ctx.actors.player(ctx,"observer"));
        expect("PERMISSION_DENIED", () -> denied.actors.player(denied,"alice"));
        expect("PERMISSION_DENIED", () -> locked.actors.player(locked,"alice"));
        expect("PERMISSION_DENIED", () -> ActorInventory.supply(ctx,obj("item","minecraft:tnt")));
        for (String op : Arrays.asList("player.disconnect","player.reconnect","fixture.give","player.interact",
                "player.swap")) {
            expect("PERMISSION_DENIED", () -> ctx.actors.execute(ctx,obj("op",op,"actor","observer")));
            expect("PERMISSION_DENIED", () -> denied.actors.execute(denied,obj("op",op,"actor","alice")));
        }
        expect("ACTOR_NOT_CREATED", () -> ctx.actors.execute(ctx,obj("op","inventory.inspect","target","alice")));
        expect("ACTOR_NOT_CREATED", () -> ctx.actors.execute(ctx,obj("op","player.disconnect")));
        expect("ACTOR_NOT_CREATED", alice::located);
        expect("PERMISSION_DENIED", () -> denied.actors.execute(denied,obj("op","player.race")));
        ActorInventory inventories = new ActorInventory();
        inventories.bind(obj("id","source"),POINT);
        inventories.bind(obj("id","other"),new int[]{525,80,520});
        JsonObject first = obj("target","source.box","xyz",POINT);
        JsonObject other = obj("target","other.box","xyz",arr(525,80,520));
        JsonObject player = obj("target","alice","xyz",arr(520,80,522));
        check(inventories.readLocation(arr(player)).equals(player.get("xyz")), "Missing player position");
        check(inventories.readLocation(arr(player,first)).equals(first.get("xyz")), "Missing single box position");
        check(inventories.readLocation(arr(first,player,other)) == null, "Ambiguous multi-box position");
        check(inventories.readLocation(arr(other,first)) == null, "Multi-box position depends on target order");
        check(inventories.readLocation(arr(obj("target","alice"))) == null, "Invented actor location");
        JsonObject transfer = obj("op","player.transfer","from","source.box","to","alice");
        expect("ACTOR_NOT_CREATED", () -> inventories.execute(ctx,transfer,obj()));
        expect("PERMISSION_DENIED", () -> inventories.execute(denied,transfer,obj()));
        transfer.addProperty("to","observer");
        expect("PERMISSION_DENIED", () -> inventories.execute(ctx,transfer,obj()));
        JsonObject swap = obj("op","player.swap","box","source.box","slot",26,"hotbar",8);
        expect("PERMISSION_DENIED", () -> inventories.execute(locked,swap,obj()));
        expect("UNKNOWN_BOX", () -> ctx.actors.execute(ctx,swap));
        expect("ACTOR_NOT_CREATED", () -> inventories.execute(ctx,swap,obj()));
        swap.addProperty("actor","viewer");
        expect("UNSUPPORTED", () -> inventories.execute(ctx,swap,obj()));
        swap.addProperty("actor","alice");
        for (int[] invalid : new int[][]{{27,0},{-1,8},{0,-1},{0,9}}) {
            swap.addProperty("slot",invalid[0]);
            swap.addProperty("hotbar",invalid[1]);
            Problem refusal = expect("INVALID_SLOT", () -> inventories.execute(ctx,swap,obj()));
            check(Arrays.equals(POINT,refusal.xyz),"Missing box position");
        }
        check(alice.declared(), "Rejected operation initialized an entity");
        int[] bad = {520,128,520};
        Problem outside = expect("OUT_OF_BOUNDS", () -> ActorWorld.chest(ctx,bad));
        check(Arrays.equals(bad,outside.xyz), "Missing actual coordinates");
        expect("OUT_OF_BOUNDS", () -> ActorWorld.single(ctx,new int[]{520,127,520}));
        expect("OUT_OF_BOUNDS", () -> ctx.actors.execute(ctx,obj("op","fixture.attachBox","at",bad)));
        check(ctx.usage().get("chunks").getAsInt() == 0, "Invalid requests touched world chunks");
        ctx.release();
        denied.release();
        locked.release();
    }

    private static void inventory() {
        InventoryBasic inv = new InventoryBasic("test",false,4);
        ItemStack original = new ItemStack(new Item(),5,3);
        original.setTagCompound(new NBTTagCompound());
        original.getTagCompound().setInteger("probe",1);
        inv.setInventorySlotContents(1,original.copy());
        inv.setInventorySlotContents(3,original.copy());
        ActorBalance before = new ActorBalance(inv);
        before.unchanged(POINT);
        ItemStack moved = inv.decrStackSize(1,2);
        before.verify(1,moved,-2,POINT);
        expect("CONSERVATION", () -> before.verify(1,moved,-1,POINT));
        expect("CONSERVATION", () -> before.verify(1,moved,-6,POINT));
        expect("CONSERVATION", () -> before.verify(4,moved,-2,POINT));
        inv.getStackInSlot(3).getTagCompound().setInteger("probe",2);
        expect("CONSERVATION", () -> before.verify(1,moved,-2,POINT));
        check(inv.getStackInSlot(3).getTagCompound().getInteger("probe") == 2, "Audit modified a stack");
        inv.setInventorySlotContents(3,original.copy());
        inv.getStackInSlot(1).getTagCompound().setInteger("probe",3);
        expect("CONSERVATION", () -> before.verify(1,moved,-2,POINT));
        ActorBalance empty = new ActorBalance(inv);
        inv.setInventorySlotContents(0,moved.copy());
        empty.verify(0,original,2,POINT);
        expect("CONSERVATION", () -> empty.unchanged(POINT));
        ActorBalance full = new ActorBalance(inv);
        inv.decrStackSize(0,2);
        full.verify(0,moved,-2,POINT);
        check(original.stackSize == 5 && moved.stackSize == 2, "Verifier wrote to identity argument");
    }

    private static void packets() {
        for (boolean accepted : new boolean[]{true,false}) {
            short sequence = accepted ? (short)2700 : (short)-32000;
            JsonObject receipt = ActorConnection.confirm(new S32PacketConfirmTransaction(11,sequence,accepted));
            check(receipt.get("window").getAsInt() == 11 && receipt.get("transaction").getAsShort() == sequence
                    && receipt.get("accepted").getAsBoolean() == accepted, "S32 confirmation mismatch");
            int button = accepted ? 0 : 1;
            C0EPacketClickWindow request = ActorConnection.request(11,61,button,sequence,null);
            check(request.func_149548_c() == 11 && request.func_149544_d() == 61
                    && request.func_149543_e() == button && request.func_149547_f() == sequence
                    && request.func_149542_h() == 0 && request.func_149546_g() == null, "C0E click mismatch");
        }
        short seq = 19;
        expect("INVALID_ARGUMENT", () -> ActorConnection.request(7,26,9,seq,2,null));
        expect("INVALID_ARGUMENT", () -> ActorConnection.request(7,26,-1,seq,2,null));
        expect("INVALID_ARGUMENT", () -> ActorConnection.request(7,26,1,seq,4,null));
        expect("INVALID_ARGUMENT", () -> ActorConnection.request(7,26,8,seq,2,new ItemStack(new Item())));
    }

    private static int contracts(Path root) throws Exception {
        JsonObject actions = parse(Files.readAllBytes(root.resolve("protocol/actions.json")));
        Set<String> capabilities = new HashSet<>();
        for (Map.Entry<String,JsonElement> en : actions.entrySet()) capabilities.add(en.getKey());
        Collections.addAll(capabilities,"sample:slots","sample:burn_remaining","sample:cooking");
        Contract contract = new Contract(actions,capabilities,policy(true));
        Set<String> covered = new HashSet<>();
        int count = 0;
        try (DirectoryStream<Path> paths = Files.newDirectoryStream(root.resolve("scenarios/actors"),"*.json")) {
            for (Path path : paths) {
                JsonObject scene = parse(Files.readAllBytes(path));
                String id = scene.get("runId").getAsString() + "." + scene.get("requestId").getAsString();
                contract.validate(scene,id);
                for (JsonElement s : scene.getAsJsonArray("steps")) {
                    covered.add(s.getAsJsonObject().get("op").getAsString());
                }
                count++;
            }
        }
        JsonObject expected = parse(Files.readAllBytes(root.resolve("protocol/actors.json")));
        for (Map.Entry<String,JsonElement> en : expected.entrySet()) {
            check(covered.contains(en.getKey()),"Missing scenario for " + en.getKey());
            check(en.getValue().equals(actions.get(en.getKey())), "Stale action definition " + en.getKey());
        }
        for (String file : Arrays.asList("sample/furnace","client/chest")) {
            JsonObject scene = parse(Files.readAllBytes(root.resolve("scenarios/" + file + ".json")));
            contract.validate(scene,scene.get("runId").getAsString() + "." + scene.get("requestId").getAsString());
        }
        return count;
    }

    public static void main(String[] args) throws Exception {
        guards();
        inventory();
        packets();
        int count = contracts(Paths.get(args.length == 0 ? "." : args[0]));
        System.out.println("Actor checks OK: " + refusals + " expected refusals, inventory/NBT, C0E/S32, "
                + count + " actor contracts, furnace and client chest. No game launched.");
    }
}
