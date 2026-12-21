package mtb.forge;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.*;
import mtb.core.Problem;
import net.minecraft.tileentity.TileEntity;

import static mtb.core.Json.*;

/** Read-only SPI for trusted, separately installed observer mods. No runtime method/class lookup. */
public final class MachineFields {
    @FunctionalInterface
    public interface Reader {
        /** Return a detached scalar. Null means the tile does not expose this field. */
        JsonElement read(TileEntity tile);
    }

    private static final Map<String,Reader> READERS = new TreeMap<>();
    private static final Map<String,JsonObject> FIELDS = new TreeMap<>();

    private MachineFields() {}

    public static synchronized void register(String name, String version, String type, String unit, Reader reader) {
        if (name==null || !name.matches("[a-z][a-z0-9_]{0,31}:[a-z][a-z0-9_.-]{0,63}") || reader == null ||
                version==null || version.isEmpty() || version.length()>128 || unit==null || unit.length()>64 ||
                READERS.containsKey(name) || !Arrays.asList("string","number","boolean").contains(type))
            throw new IllegalArgumentException("Invalid or duplicate machine field " + name);
        String namespace = name.substring(0,name.indexOf(':'));
        String prev = Adapters.VERSIONS.putIfAbsent(namespace,version);
        if (prev != null && !prev.equals(version)) throw new IllegalArgumentException("Inconsistent adapter versions");
        READERS.put(name,reader);
        FIELDS.put(name,obj("type",type,"unit",unit,"version",version,"side","server"));
    }

    static Map<String,JsonObject> describe() { return Collections.unmodifiableMap(FIELDS); }

    static TileEntity target(ForgeContext ctx, int[] p) {
        ctx.requireLoaded(p[0],p[1],p[2]);
        TileEntity te = WorldOps.tile(ctx.world,p[0],p[1],p[2]);
        if (te == null || te.isInvalid()) throw new Problem("MISSING_TILE","No valid block entity",p);
        return te;
    }

    static JsonObject read(ForgeContext ctx,int[] p,String name) {
        return read(ctx,p,name,target(ctx,p));
    }

    static JsonObject read(ForgeContext ctx,int[] p,String name,TileEntity te) {
        Reader reader = READERS.get(name);
        if (reader == null) throw new Problem("UNSUPPORTED","Missing observation field " + name,p);
        ctx.charge(1);
        JsonElement scalar = reader.read(te);
        if (scalar == null || scalar.isJsonNull()) throw new Problem("FIELD_UNAVAILABLE",name,p);
        if (!scalar.isJsonPrimitive()) throw new Problem("INVALID_OBSERVATION","Expected a scalar",p);
        JsonObject spec = FIELDS.get(name);
        String type = scalar.getAsJsonPrimitive().isNumber() ? "number" :
                scalar.getAsJsonPrimitive().isBoolean() ? "boolean" : "string";
        if (!type.equals(str(spec,"type","")) || scalar.getAsString().length() > 1024 ||
                ("number".equals(type) && !Double.isFinite(scalar.getAsDouble())))
            throw new Problem("INVALID_OBSERVATION","Field violates its declared type",p);
        return obj("field",name,"value",scalar,"unit",spec.get("unit"),"tick",ctx.tick,"xyz",p,
                "source",te.getClass().getName(),"version",spec.get("version"));
    }
}
