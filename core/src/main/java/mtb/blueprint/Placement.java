package mtb.blueprint;

/** Mirror in local coordinates first, then rotate around Y. The caller chooses either
 * a local anchor or the minimum corner of the resulting bounding box. */
public final class Placement {
    public final VoxelPlan plan;
    public final int minX, minY, minZ, maxX, maxY, maxZ, rotation;
    public final String mirror;
    private final int xx, xz, zx, zz, baseX, baseZ;
    private final int[] anchor;

    public Placement(VoxelPlan plan, int[] at, int[] anchor, int rotation, String mirror) {
        this.plan = plan;
        this.rotation = rotation;
        this.mirror = mirror;
        this.anchor = anchor == null ? null : anchor.clone();
        if (!"x".equals(mirror) && !"z".equals(mirror) && !"none".equals(mirror)) {
            throw VoxelPlan.invalid("mirror must be none, x or z");
        }
        int sx = "x".equals(mirror) ? -1 : 1;
        int sz = "z".equals(mirror) ? -1 : 1;
        switch (rotation) {
            case 0: xx = sx; xz = 0; zx = 0; zz = sz; break;
            case 90: xx = 0; xz = -sz; zx = sx; zz = 0; break;
            case 180: xx = -sx; xz = 0; zx = 0; zz = -sz; break;
            case 270: xx = 0; xz = sz; zx = -sx; zz = 0; break;
            default: throw VoxelPlan.invalid("rotation must be 0, 90, 180 or 270");
        }
        int dx = (plan.width - 1) * xx + (plan.depth - 1) * xz;
        int dz = (plan.width - 1) * zx + (plan.depth - 1) * zz;
        int ax = Math.min(0, dx), ay = 0, az = Math.min(0, dz);
        if (anchor != null) {
            if (anchor.length != 3 || anchor[0] < 0 || anchor[0] >= plan.width
                    || anchor[1] < 0 || anchor[1] >= plan.height || anchor[2] < 0 || anchor[2] >= plan.depth) {
                throw VoxelPlan.invalid("Anchor outside plan");
            }
            ax = xx * anchor[0] + xz * anchor[2];
            ay = anchor[1];
            az = zx * anchor[0] + zz * anchor[2];
        }
        if (at.length != 3) throw VoxelPlan.invalid("Expected at XYZ");
        try {
            baseX = Math.subtractExact(at[0], ax);
            minY = Math.subtractExact(at[1], ay);
            baseZ = Math.subtractExact(at[2], az);
            minX = Math.addExact(baseX, Math.min(0, dx));
            minZ = Math.addExact(baseZ, Math.min(0, dz));
            maxX = Math.addExact(baseX, Math.max(0, dx));
            maxY = Math.addExact(minY, plan.height - 1);
            maxZ = Math.addExact(baseZ, Math.max(0, dz));
        } catch (ArithmeticException overflow) {
            throw VoxelPlan.invalid("World coordinates overflow");
        }
    }

    public int[] anchor() { return anchor == null ? null : anchor.clone(); }
    public int x(int localX, int localZ) { return baseX + xx * localX + xz * localZ; }
    public int y(int localY) { return minY + localY; }
    public int z(int localX, int localZ) { return baseZ + zx * localX + zz * localZ; }
    public int[] size() { return new int[] {maxX - minX + 1, maxY - minY + 1, maxZ - minZ + 1}; }

    @FunctionalInterface
    public interface PointCheck { void check(int x, int y, int z); }

    private int chunksWide() { return (maxX >> 4) - (minX >> 4) + 1; }
    public int chunkCount() { return chunksWide() * ((maxZ >> 4) - (minZ >> 4) + 1); }
    public int chunkX(int n) { return Math.max(minX, ((minX >> 4) + n % chunksWide()) << 4); }
    public int chunkZ(int n) { return Math.max(minZ, ((minZ >> 4) + n / chunksWide()) << 4); }

    public void reserve(PointCheck checker) {
        checker.check(minX, minY, minZ);
        checker.check(maxX, maxY, maxZ);
        if (chunkCount() > 256) throw VoxelPlan.invalid("Too many chunks");
        for (int i = 0; i < chunkCount(); i++) checker.check(chunkX(i), minY, chunkZ(i));
    }

    public boolean sameCells(Placement other) {
        return plan == other.plan && baseX == other.baseX && minY == other.minY && baseZ == other.baseZ
                && rotation == other.rotation && mirror.equals(other.mirror);
    }
}
