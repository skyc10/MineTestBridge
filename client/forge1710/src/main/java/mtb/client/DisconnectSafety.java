package mtb.client;

import net.minecraft.entity.player.EntityPlayer;

/** Both physical sides must independently observe an idle, unobstructed player before disconnect. */
public final class DisconnectSafety {
    private DisconnectSafety() {}

    public static boolean idle(EntityPlayer player) {
        return !player.isDead && player.inventoryContainer != null && player.openContainer == player.inventoryContainer
                && player.openContainer.windowId == 0 && player.inventory.getItemStack() == null
                && !player.isPlayerSleeping() && !player.isRiding() && !player.isUsingItem()
                && !player.isSneaking() && !player.isSwingInProgress;
    }
}
