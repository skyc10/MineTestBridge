package mtb.sample;

import com.google.gson.JsonPrimitive;
import cpw.mods.fml.common.*;
import cpw.mods.fml.common.event.FMLInitializationEvent;
import mtb.forge.MachineFields;
import net.minecraft.inventory.IInventory;
import net.minecraft.tileentity.TileEntityFurnace;

/** A third party can publish new fields using only this optional JAR and an ordinary scene. */
@Mod(modid = "mtb_sample", name = "MTB observer example", version = "0.2.1",
     acceptableRemoteVersions = "*", dependencies = "after:minetestbridge")
public final class SampleMod {
    @Mod.EventHandler public void init(FMLInitializationEvent event) {
        if (event.getSide().isServer() && Loader.isModLoaded("minetestbridge")) Fields.install();
    }

    private static final class Fields {
        static void install() {
            MachineFields.register("sample:slots","0.2.1","number","slots",te ->
                    te instanceof IInventory ? new JsonPrimitive(((IInventory)te).getSizeInventory()) : null);
            MachineFields.register("sample:burn_remaining","0.2.1","number","ticks",te ->
                    te instanceof TileEntityFurnace ? new JsonPrimitive(((TileEntityFurnace)te).furnaceBurnTime) : null);
            MachineFields.register("sample:cooking","0.2.1","boolean","bool",te ->
                    te instanceof TileEntityFurnace ? new JsonPrimitive(((TileEntityFurnace)te).isBurning()) : null);
        }
    }
}
