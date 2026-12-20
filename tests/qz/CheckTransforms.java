package mtb.qz;

import club.heiqi.qz_architect.core.content.ContentSemantics;
import club.heiqi.qz_architect.platform.forge.content.ForgeVanillaStateCodec;
import com.google.gson.JsonObject;
import java.nio.file.Paths;
import java.util.Arrays;
import mtb.core.Json;
import mtb.core.Problem;

/** Check Qz transforms against independent, signed Minecraft deltas. No game classes are loaded. */
public final class CheckTransforms {
    private static long checked;

    private static void require(boolean valid, String reason) {
        if (!valid) throw new AssertionError(reason);
    }

    private static int[] delta(int x, int y, int z, int rotation, String mirror) {
        if ("x".equals(mirror)) x = -x;
        if ("z".equals(mirror)) z = -z;
        for (int n = 0; n < rotation; n += 90) {
            int oldX = x;
            x = -z;
            z = oldX;
        }
        return new int[]{x, y, z};
    }

    private static void verify(CardData card, int rotation, String mirror, int[] anchor) {
        int[] at = {-17, 7, 42};
        JsonObject step = Json.obj("at", at, "rotation", rotation, "mirror", mirror);
        if (anchor != null) step.add("anchor", Json.value(anchor));
        Placement placement = new Placement(card, step);
        int[] offset = delta(card.width - 1, card.height - 1, card.length - 1, rotation, mirror);
        if (anchor != null) offset = delta(anchor[0], anchor[1], anchor[2], rotation, mirror);
        else for (int k = 0; k < 3; k++) offset[k] = Math.min(0, offset[k]);
        for (int i = 1; i < card.palette.size(); i++) {
            CardData.Tile tile = card.palette.get(i);
            int turned = ForgeVanillaStateCodec.transformSpatial(tile.key, tile.meta, placement.transform);
            require(turned == tile.meta, "Unsupported transform for " + tile.key + "/" + tile.meta);
        }
        for (int i = 0; i < card.cells.length; i++) {
            int x = i % card.width, z = (i / card.width) % card.length, y = i / card.width / card.length;
            int[] wanted = delta(x, y, z, rotation, mirror);
            for (int k = 0; k < 3; k++) wanted[k] += at[k] - offset[k];
            int[] actual = placement.cell(i);
            if (!Arrays.equals(wanted, actual)) throw new AssertionError(Arrays.toString(actual));
            for (int k = 0; k < 3; k++) {
                require(actual[k] >= placement.min[k] && actual[k] <= placement.max[k], "Out of bounds");
            }
            checked++;
        }
    }

    public static void main(String[] args) throws Exception {
        require(args.length > 0 && args.length % 2 == 0, "Pass local card path + SHA-256 pairs");
        for (int i = 0; i < args.length; i += 2) {
            CardData card = new CardData(Paths.get(args[i]), args[i+1], CardData.MAX_CELLS, ContentSemantics.snapshot());
            for (String mirror : new String[]{"none", "x", "z"}) {
                for (int rotation = 0; rotation < 360; rotation += 90) {
                    verify(card, rotation, mirror, null);
                    verify(card, rotation, mirror, new int[]{card.width / 2, 0, card.length - 1});
                }
            }
            for (JsonObject invalid : new JsonObject[]{
                    Json.obj("rotation", 91), Json.obj("mirror", "y"), Json.obj("anchor", new int[]{card.width,0,0})}) {
                invalid.add("at", Json.arr(0, 0, 0));
                try {
                    new Placement(card, invalid);
                    throw new AssertionError("Invalid transform accepted");
                } catch (Problem expected) {
                    require(expected.code.startsWith("INVALID"), expected.code);
                }
            }
        }
        System.out.println("Qz transforms OK " + args.length/2 + " cards, " + checked + " transformed cells");
    }
}
