package mtb.qz;

import club.heiqi.qz_architect.core.space.SpatialTransform;
import club.heiqi.qz_architect.core.space.SpatialTransform.Axis;
import club.heiqi.qz_architect.core.space.SpatialTransform.Frame;
import com.google.gson.JsonObject;
import mtb.core.Json;
import mtb.core.Problem;
import mtb.forge.ForgeContext;

/** Qz's signed axis convention acts on cube boundaries. Align discrete cells after rotation. */
final class Placement {
    final SpatialTransform transform;
    final int[] min = new int[3], max = new int[3], size = new int[3];
    final int rotation;
    final String mirror;
    final int width, length;

    Placement(CardData card, JsonObject step) {
        width = card.width;
        length = card.length;
        rotation = Json.num(step, "rotation", 0);
        mirror = Json.str(step, "mirror", "none");
        if (rotation < 0 || rotation > 270 || rotation % 90 != 0)
            throw new Problem("INVALID_ROTATION", "Expected 0, 90, 180 or 270");
        SpatialTransform t = SpatialTransform.identity(width, card.height, length);
        if ("x".equals(mirror)) t = t.mirror(Axis.X, Frame.LOCAL);
        else if ("z".equals(mirror)) t = t.mirror(Axis.Z, Frame.LOCAL);
        else if (!"none".equals(mirror)) throw new Problem("INVALID_MIRROR", "Expected none, x or z");
        t = t.rotate(Axis.Y, -rotation / 90, Frame.WORLD);
        int[] at = Json.pos(step, "at");
        if (step.has("anchor")) {
            int[] anchor = Json.pos(step, "anchor");
            if (anchor[0] < 0 || anchor[0] >= width || anchor[1] < 0 || anchor[1] >= card.height
                    || anchor[2] < 0 || anchor[2] >= length)
                throw new Problem("INVALID_ANCHOR", "Local anchor outside card");
            transform = t.alignCell(anchor[0], anchor[1], anchor[2], at[0], at[1], at[2]);
        } else {
            long[] a = t.cell(0, 0, 0), b = t.cell(width - 1, card.height - 1, length - 1);
            transform = t.translate(at[0] - Math.min(a[0], b[0]), at[1] - Math.min(a[1], b[1]),
                    at[2] - Math.min(a[2], b[2]), Frame.WORLD);
        }
        long[] a = transform.cell(0, 0, 0), b = transform.cell(width - 1, card.height - 1, length - 1);
        for (int i = 0; i < 3; i++) {
            min[i] = Math.toIntExact(Math.min(a[i], b[i]));
            max[i] = Math.toIntExact(Math.max(a[i], b[i]));
            size[i] = max[i] - min[i] + 1;
        }
    }

    void check(ForgeContext ctx, boolean construction) {
        ctx.check(min[0], min[1], min[2]);
        ctx.check(max[0], max[1], max[2]);
        // Qz beta3 ForgeConstructionWorld.region() also retains a two-chunk halo for lighting.
        int halo = construction ? 2 : 0;
        for (int x = (min[0] >> 4) - halo; x <= (max[0] >> 4) + halo; ++x) {
            for (int z = (min[2] >> 4) - halo; z <= (max[2] >> 4) + halo; ++z) {
                ctx.check(Math.max(min[0] - 16 * halo, x << 4), min[1], Math.max(min[2] - 16 * halo, z << 4));
            }
        }
        if (construction) {
            ctx.check((min[0] & ~15) - 32, min[1], (min[2] & ~15) - 32);
            ctx.check((max[0] | 15) + 32, max[1], (max[2] | 15) + 32);
        }
    }

    int[] cell(int index) {
        long[] p = transform.cell(index % width, index / width / length, index / width % length);
        return new int[]{(int) p[0], (int) p[1], (int) p[2]};
    }

    long[] anchor() {
        return new long[]{transform.anchor(Axis.X), transform.anchor(Axis.Y), transform.anchor(Axis.Z)};
    }
}
