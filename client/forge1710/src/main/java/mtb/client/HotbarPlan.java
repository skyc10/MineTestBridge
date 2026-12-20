package mtb.client;

import mtb.client.api.ClientFailure;

/** Selection only. Slot contents and item metadata are never part of a command. */
public final class HotbarPlan {
    private HotbarPlan() {}

    public static int select(int current, int occupied, boolean screenOpen, boolean cursor, boolean sneaking,
                             boolean usingItem) {
        if (screenOpen || cursor || sneaking || usingItem) {
            throw new ClientFailure("UNSAFE_WINDOW", "Close the GUI, empty the cursor, stop sneaking and using items");
        }
        if (current < 0 || current >= 9 || occupied < 0 || occupied >= 512) {
            throw new ClientFailure("HOTBAR_CHANGED", "Expected a nine-slot hotbar and valid selection");
        }
        if ((occupied & (1 << current)) == 0) return current;
        for (int i = 0; i < 9; i++) {
            if ((occupied & (1 << i)) == 0) return i;
        }
        throw new ClientFailure("NO_EMPTY_HOTBAR", "No empty hotbar slot. Inventory was not rearranged");
    }
}
