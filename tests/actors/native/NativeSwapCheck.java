package mtb.forge;

import com.mojang.authlib.GameProfile;
import java.util.Arrays;
import java.util.UUID;
import mtb.core.Problem;
import net.minecraft.entity.Entity;
import net.minecraft.entity.player.EntityPlayer;
import net.minecraft.inventory.ContainerChest;
import net.minecraft.inventory.InventoryBasic;
import net.minecraft.inventory.Slot;
import net.minecraft.item.Item;
import net.minecraft.item.ItemStack;
import net.minecraft.nbt.NBTTagCompound;
import net.minecraft.network.play.client.C0EPacketClickWindow;
import net.minecraft.profiler.Profiler;
import net.minecraft.util.ChunkCoordinates;
import net.minecraft.util.IChatComponent;
import net.minecraft.world.World;
import net.minecraft.world.WorldProviderSurface;
import net.minecraft.world.WorldSettings;
import net.minecraft.world.WorldType;
import net.minecraft.world.chunk.IChunkProvider;

/** Offline functional checks against the pinned vanilla/Forge classes. Never issue server acknowledgements. */
public final class NativeSwapCheck {
    private static final int[] AT = {760,80,520};
    private static int swaps, presses, refusals;

    // In-memory constructor only. No chunk provider, save handler, launcher, game loop or sockets.
    private static final class NoChunks extends World {
        NoChunks() {
            super(null,"test",new WorldProviderSurface(),
                    new WorldSettings(1L,WorldSettings.GameType.SURVIVAL,false,false,WorldType.FLAT),new Profiler());
        }

        protected IChunkProvider createChunkProvider() { throw new AssertionError("Unexpected chunk access"); }
        public Entity getEntityByID(int id) { throw new AssertionError("Unexpected world entity access"); }
        public ChunkCoordinates getSpawnPoint() { return new ChunkCoordinates(0,0,0); }
        protected int func_152379_p() { return 0; }
    }

    private static final class Player extends EntityPlayer {
        Player() { super(new NoChunks(),new GameProfile(new UUID(0,1),"test")); }
        public boolean canCommandSenderUseCommand(int level, String command) { return false; }
        public void addChatMessage(IChatComponent message) { throw new AssertionError("Unexpected chat"); }
        public ChunkCoordinates getPlayerCoordinates() { return new ChunkCoordinates(0,0,0); }
    }

    private static final class Session {
        final Player player = new Player();
        final InventoryBasic box = new InventoryBasic("test",false,27);
        final ContainerChest window = new ContainerChest(player.inventory,box);
        int clicks;

        Session() {
            window.windowId = 7;
            player.openContainer = window;
        }

        void press(Slot hovered, int button) {
            C0EPacketClickWindow request = ActorConnection.request(window.windowId,hovered.slotNumber,
                    button,(short)++clicks,2,null);
            check(request.func_149548_c() == window.windowId && request.func_149547_f() == clicks, "Wire identity");
            check(request.func_149542_h() == 2 && request.func_149546_g() == null, "Wire prediction");
            ItemStack actual = window.slotClick(request.func_149544_d(),request.func_149543_e(),
                    request.func_149542_h(),player);
            check(actual == null, "1.7.10 number-key return changed");
            presses++;
        }

        void close() {
            window.onContainerClosed(player);
            player.openContainer = player.inventoryContainer;
        }
    }

    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    private static void expect(String code, Runnable operation) {
        try {
            operation.run();
            throw new AssertionError("Expected " + code);
        } catch (Problem p) {
            check(code.equals(p.code) && Arrays.equals(p.xyz,AT),"Unexpected refusal " + p.code);
            refusals++;
        }
    }

    private static ItemStack tagged(Item item, int count, int tag) {
        ItemStack stack = new ItemStack(item,count,0);
        NBTTagCompound nbt = new NBTTagCompound();
        nbt.setInteger("test",tag);
        stack.setTagCompound(nbt);
        return stack;
    }

    private static void equal(ItemStack actual, ItemStack expected) {
        check(ItemStack.areItemStacksEqual(actual,expected), "Unexpected quantity, item, damage or NBT");
    }

    private static void baseline() {
        // The direct 1.7.10 mode-2 command merges the displaced hotbar stack into a third slot.
        Session s = new Session();
        Item item = new Item();
        s.box.setInventorySlotContents(26,new ItemStack(item,8,2));
        s.player.inventory.setInventorySlotContents(8,new ItemStack(item,5,3));
        s.player.inventory.setInventorySlotContents(0,new ItemStack(item,9,3));
        s.press(s.window.getSlot(26),8);
        equal(s.box.getStackInSlot(26),null);
        equal(s.player.inventory.getStackInSlot(0),new ItemStack(item,14,3));
        equal(s.player.inventory.getStackInSlot(8),new ItemStack(item,8,2));
        s.close();
    }

    private static void swap(ItemStack a, ItemStack b, int slot, int hotbar) {
        Session s = new Session();
        s.player.inventory.currentItem = hotbar;
        s.box.setInventorySlotContents(slot,ItemStack.copyItemStack(a));
        s.player.inventory.setInventorySlotContents(hotbar,ItemStack.copyItemStack(b));
        // A pre-existing compatible stack must never absorb the displaced stack.
        int other = (hotbar + 1) % 9;
        ItemStack extra = (b == null ? a : b).copy();
        extra.stackSize = 1;
        s.player.inventory.setInventorySlotContents(other,extra.copy());
        ActorSwap op = new ActorSwap(s.player.inventory,s.box,slot,hotbar,AT);
        op.run(s.player,s.window,s::press);
        check(s.clicks == (a == null || b == null ? 1 : 3) && op.clicks.size() == s.clicks, "Click count");
        for (int i = 0; i < s.clicks; i++) {
            check(op.clicks.get(i).getAsJsonObject().get("verified").getAsBoolean(),"Unverified click");
        }
        check(s.player.inventory.getItemStack() == null && s.player.inventory.currentItem == hotbar,"Cursor/selection");
        s.close();
        op.verifyAfterClose(s.player);
        equal(s.box.getStackInSlot(slot),b);
        equal(s.player.inventory.getStackInSlot(hotbar),a);
        equal(s.player.inventory.getStackInSlot(other),extra);
        swaps++;
    }

    private static void rejected() {
        Item item = new Item();
        Session empty = new Session();
        expect("NO_CHANGE",() -> new ActorSwap(empty.player.inventory,empty.box,0,0,AT).preflight());
        empty.box.setInventorySlotContents(0,tagged(item,8,1));
        empty.player.inventory.setInventorySlotContents(0,tagged(item,8,1));
        expect("NO_CHANGE",() -> new ActorSwap(empty.player.inventory,empty.box,0,0,AT).preflight());
        empty.player.inventory.setItemStack(tagged(item,1,1));
        expect("BUSY",() -> new ActorSwap(empty.player.inventory,empty.box,0,0,AT).preflight());
        Session full = new Session();
        full.box.setInventorySlotContents(0,new ItemStack(item,2,0));
        for (int i = 0; i < 9; i++) full.player.inventory.setInventorySlotContents(i,new ItemStack(item,1,0));
        expect("OCCUPIED",() -> new ActorSwap(full.player.inventory,full.box,0,0,AT).preflight());
        Session limited = new Session();
        limited.box.setInventorySlotContents(0,new ItemStack(new Item().setMaxStackSize(1),2,0));
        ActorSwap overLimit = new ActorSwap(limited.player.inventory,limited.box,0,0,AT);
        expect("NO_CAPACITY",() -> overLimit.run(limited.player,limited.window,limited::press));
        check(limited.clicks == 0,"Moved an invalid stack");
        Session locked = new Session();
        locked.box.setInventorySlotContents(0,new ItemStack(item,1,0));
        locked.player.inventory.setInventorySlotContents(0,new ItemStack(item,3,0));
        Slot blocked = new Slot(locked.player.inventory,1,0,0) {
            public boolean canTakeStack(EntityPlayer player) { return false; }
        };
        blocked.slotNumber = 55;
        locked.window.inventorySlots.set(55,blocked);
        ActorSwap denied = new ActorSwap(locked.player.inventory,locked.box,0,0,AT);
        expect("CONTAINER_REFUSED",() -> denied.run(locked.player,locked.window,locked::press));
        check(locked.clicks == 0,"Used a locked staging slot");
        Session stale = new Session();
        stale.box.setInventorySlotContents(0,tagged(item,8,1));
        ActorSwap view = new ActorSwap(stale.player.inventory,stale.box,0,0,AT);
        stale.box.getStackInSlot(0).getTagCompound().setInteger("test",2);
        expect("CONSERVATION",() -> view.run(stale.player,stale.window,stale::press));
        check(stale.clicks == 0,"Clicked on a stale stack");
        Session noop = new Session();
        noop.box.setInventorySlotContents(0,new ItemStack(item,2,0));
        ActorSwap attempted = new ActorSwap(noop.player.inventory,noop.box,0,0,AT);
        expect("CONSERVATION",() -> attempted.run(noop.player,noop.window,(slot,key) -> {}));
        check(attempted.clicks.size() == 1 && !attempted.clicks.get(0).getAsJsonObject().has("verified"),
                "No-op counted as verified");
        Session interrupted = new Session();
        interrupted.box.setInventorySlotContents(0,new ItemStack(item,5,0));
        interrupted.player.inventory.setInventorySlotContents(0,new ItemStack(item,3,0));
        ActorSwap op = new ActorSwap(interrupted.player.inventory,interrupted.box,0,0,AT);
        expect("TRANSACTION_REJECTED",() -> op.run(interrupted.player,interrupted.window,(slot,key) -> {
            if (interrupted.clicks == 1) throw new Problem("TRANSACTION_REJECTED","Injected interruption",AT);
            interrupted.press(slot,key);
        }));
        check(interrupted.clicks == 1 && op.clicks.size() == 2, "Incorrect partial evidence");
        equal(interrupted.box.getStackInSlot(0),null);
        equal(interrupted.player.inventory.getStackInSlot(0),new ItemStack(item,3,0));
        equal(interrupted.player.inventory.getStackInSlot(1),new ItemStack(item,5,0));
        Session changed = new Session();
        changed.box.setInventorySlotContents(0,tagged(item,8,1));
        changed.player.inventory.setInventorySlotContents(20,tagged(item,1,1));
        ActorSwap completed = new ActorSwap(changed.player.inventory,changed.box,0,0,AT);
        completed.run(changed.player,changed.window,changed::press);
        expect("CONSERVATION",() -> completed.verifyAfterClose(changed.player));
        changed.close();
        changed.player.inventory.getStackInSlot(20).getTagCompound().setInteger("test",2);
        expect("CONSERVATION",() -> completed.verifyAfterClose(changed.player));
        check(changed.player.inventory.getStackInSlot(20).getTagCompound().getInteger("test") == 2,
                "Verifier rewrote an unrelated slot");
    }

    public static void main(String[] args) {
        baseline();
        Item item = new Item(), other = new Item();
        for (int slot = 0; slot < 27; slot++) {
            for (int bar = 0; bar < 9; bar++) {
                swap(new ItemStack(item,8,2),new ItemStack(item,5,3),slot,bar);
            }
        }
        swap(new ItemStack(item,64,0),null,0,8);
        swap(null,new ItemStack(item,64,0),26,0);
        swap(new ItemStack(item,1,0),new ItemStack(other,1,0),7,3);
        swap(new ItemStack(item,4,0),new ItemStack(item,2,0),12,2);
        swap(tagged(item,4,1),tagged(item,4,2),2,8);
        rejected();
        System.out.println("Native swap checks OK: " + swaps + " exchanges, " + presses
                + " number keys, " + refusals + " expected refusals. Offline, no server or S32 source.");
    }
}
