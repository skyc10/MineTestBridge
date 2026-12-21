package mtb.biotech;

import com.cleanroommc.modularui.screen.ModularContainer;
import com.cleanroommc.modularui.value.sync.PanelSyncManager;
import com.cleanroommc.modularui.value.sync.StringSyncValue;
import com.cleanroommc.modularui.value.sync.SyncHandler;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.UUID;
import mtb.client.Wire;
import mtb.client.api.ClientFailure;
import net.minecraft.entity.player.EntityPlayer;

/** Public manual leaves only. No book manuscript, player records, raw revisions or arbitrary MUI handlers. */
public final class Manual {
    public static final String PANEL = "biotech.archive";
    public static final String WRAPPER = "com.cleanroommc.modularui.screen.GuiContainerWrapper";
    private static final String[] TIERS = {"ULV","LV","MV","HV","EV","IV","LuV","ZPM","UV","UHV","UEV",
            "UIV","UMV","UXV","MAX"};

    private Manual() {}

    public static void require(boolean valid, String code, String message) {
        if (!valid) throw new ClientFailure(code, message);
    }

    public static void empty(EntityPlayer p) {
        require(p.getHeldItem() == null && p.inventory.getItemStack() == null && !p.isRiding()
                && !p.isSneaking() && !p.isPlayerSleeping() && !p.isDead && !p.isUsingItem(),
                "BIO_UNSAFE_ACTOR", "Stand with empty hand and cursor");
    }

    public static ModularContainer window(EntityPlayer p, boolean client) {
        require(p.openContainer != p.inventoryContainer && p.openContainer instanceof ModularContainer,
                "BIO_WINDOW", "Use the synchronized equipment manual");
        ModularContainer c = (ModularContainer) p.openContainer;
        require(c.windowId >= 1 && c.windowId <= 255 && !c.isClientOnly() && c.isClient() == client
                && c.getPlayer() == p && c.getGuiData() != null && c.getGuiData().getPlayer() == p
                && (client || "biotech.platform.gtnh.ui.ArchivePanel$Request".equals(c.getGuiData().getClass().getName()))
                && c.getSyncManager() != null && c.getSyncManager().isOpen(),
                "BIO_WINDOW", "Unexpected equipment window or actor");
        PanelSyncManager panel = c.getSyncManager().getMainPSM();
        require(panel != null && PANEL.equals(panel.getPanelName()) && panel.getContainer() == c,
                "BIO_WINDOW", "Unexpected panel or container");
        return c;
    }

    public static JsonObject leaf(ModularContainer c) {
        SyncHandler<?> handler = c.getSyncManager().getMainPSM().findSyncHandlerNullable("leaf", 0);
        require(handler instanceof StringSyncValue, "BIO_LEAF", "No synchronized manual leaf");
        String raw = ((StringSyncValue) handler).getStringValue();
        return raw == null || raw.isEmpty() ? null : parse(raw);
    }

    private static String text(JsonObject p, String key, int limit) {
        String value = Wire.string(p,key);
        if (value.length() > limit || value.indexOf('\0') >= 0) throw new IllegalArgumentException();
        return value;
    }

    /** The digest binds both reads to one exact revision without exposing a usable navigation token. */
    static JsonObject parse(String raw) {
        try {
            byte[] bytes = raw.getBytes(StandardCharsets.UTF_8);
            JsonObject frame = Wire.decode(bytes);
            String nonce = Wire.string(frame, "revision");
            if (!UUID.fromString(nonce).toString().equals(nonce)) throw new IllegalArgumentException();
            JsonObject p = frame.getAsJsonObject("page");
            String section = text(p, "section", 64);
            int number = 0;
            for (int i = 0; i < TIERS.length; i++) {
                if (section.equals("设备手册 · " + TIERS[i] + "　" + (i + 1) + " / 15")) number = i + 1;
            }
            JsonArray options = p.getAsJsonArray("options");
            if (number == 0 || !p.get("album").isJsonPrimitive() || !p.getAsJsonPrimitive("album").isBoolean()
                    || p.get("album").getAsBoolean() || !p.getAsJsonPrimitive("diagram").isBoolean()
                    || Wire.number(p.get("illustration"),0,0) != 0
                    || !"当前进度".equals(text(p,"index",12))
                    || !(number == 1 ? "" : "上一级").equals(text(p,"previous",12))
                    || !(number == 15 ? "" : "下一级").equals(text(p,"next",12))
                    || options.size() != (number == 5 ? 1 : 0)) throw new IllegalArgumentException();
            boolean diagram = p.get("diagram").getAsBoolean();
            if (number != 5 && diagram || number == 5
                    && !(diagram ? "返回操作说明" : "查看五层装配图").equals(options.get(0).getAsString())) {
                throw new IllegalArgumentException();
            }
            JsonObject leaf = new JsonObject();
            leaf.addProperty("page", number);
            leaf.addProperty("section", section);
            leaf.addProperty("tier", TIERS[number-1]);
            leaf.addProperty("title", text(p,"title",80));
            String body = text(p,"text",512);
            if (body.trim().isEmpty() || body.split("\n",-1).length > 7) throw new IllegalArgumentException();
            leaf.addProperty("text", body);
            leaf.addProperty("lines", body.split("\n",-1).length);
            leaf.addProperty("diagram", diagram);
            leaf.addProperty("previous", text(p,"previous",12));
            leaf.addProperty("next", text(p,"next",12));
            leaf.addProperty("current", text(p,"index",12));
            if (number == 5) leaf.addProperty("toggle", options.get(0).getAsString());
            StringBuilder hex = new StringBuilder(64);
            for (byte b : MessageDigest.getInstance("SHA-256").digest(bytes)) {
                hex.append(Character.forDigit((b & 255) >>> 4,16)).append(Character.forDigit(b & 15,16));
            }
            leaf.addProperty("frameSha256", hex.toString());
            return leaf;
        } catch (IOException | RuntimeException | NoSuchAlgorithmException ex) {
            throw new ClientFailure("BIO_PRIVATE", "Not the supported public equipment manual");
        }
    }

    public static int button(String name, JsonObject page) {
        int n = (int) Wire.number(page.get("page"),1,15);
        if ("next".equals(name) && n < 15) return 5;
        if ("previous".equals(name) && n > 1) return 3;
        if ("current".equals(name)) return 4;
        if ("diagram".equals(name) && n == 5) return 0;
        throw new ClientFailure("BIO_BUTTON", "Unsupported or unavailable manual button");
    }
}
