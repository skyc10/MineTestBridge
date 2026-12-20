import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;
import org.objectweb.asm.*;
import org.objectweb.asm.commons.ClassRemapper;
import org.objectweb.asm.commons.Remapper;

/**
 * MCP -> Forge SRG for Minecraft 1.7.10 only. Class names and descriptors stay in the
 * deobfuscated namespace. Resolve inherited fields, methods and overrides from bytecode,
 * never by loading mod classes or by a global short-name substitution.
 */
public final class Reobfuscate extends Remapper {
    private final Map<String,String> methods = new HashMap<>(), fields = new HashMap<>();
    private final Map<String,List<String>> parents = new HashMap<>();
    private int changed;

    private Reobfuscate(Path srg) throws IOException {
        super(Opcodes.ASM9);
        for (String line : Files.readAllLines(srg)) {
            String[] s = line.split(" ");
            if ("CL:".equals(s[0]) && !s[1].equals(s[2]))
                throw new IOException("Expected MCP to SRG, not a class remap");
            if ("MD:".equals(s[0])) {
                if (!s[2].equals(s[4])) throw new IOException("Changed descriptor");
                methods.put(s[1]+s[2], simple(s[3]));
            } else if ("FD:".equals(s[0])) fields.put(s[1],simple(s[2]));
        }
        if (!"func_147439_a".equals(methods.get("net/minecraft/world/World/getBlock(III)Lnet/minecraft/block/Block;")))
            throw new IOException("Unexpected namespace or mapping version");
    }

    private static String simple(String member) { return member.substring(member.lastIndexOf('/') + 1); }

    private List<String> hierarchy(String owner) {
        if (owner.startsWith("java/") || owner.startsWith("[") || owner.startsWith("javax/"))
            return Collections.emptyList();
        return parents.computeIfAbsent(owner, key -> {
            try (InputStream stream = Reobfuscate.class.getClassLoader().getResourceAsStream(key + ".class")) {
                if (stream == null) return Collections.emptyList();
                ClassReader reader = new ClassReader(stream);
                List<String> out = new ArrayList<>();
                if (reader.getSuperName() != null) out.add(reader.getSuperName());
                out.addAll(Arrays.asList(reader.getInterfaces()));
                return out;
            } catch (IOException e) { throw new UncheckedIOException(e); }
        });
    }

    private String find(Map<String,String> map, String owner, String member) {
        String result = map.get(owner + "/" + member);
        if (result != null) return result;
        for (String parent : hierarchy(owner)) {
            result = find(map,parent,member);
            if (result != null) return result;
        }
        return null;
    }

    @Override public String mapMethodName(String owner,String name,String desc) {
        if (name.startsWith("<")) return name;
        String m = find(methods,owner,name+desc);
        if (m == null || m.equals(name)) return name;
        changed++;
        return m;
    }

    @Override public String mapFieldName(String owner,String name,String desc) {
        String f = find(fields,owner,name);
        if (f == null || f.equals(name)) return name;
        changed++;
        return f;
    }

    public static void main(String[] args) throws IOException {
        Reobfuscate mapper = new Reobfuscate(Paths.get(args[0]));
        Path input = Paths.get(args[1]), output = Paths.get(args[2]);
        try (Stream<Path> paths = Files.walk(input)) {
            for (Path path : (Iterable<Path>)paths.filter(p -> p.toString().endsWith(".class"))::iterator) {
                ClassReader r = new ClassReader(Files.readAllBytes(path));
                if (r.readShort(6) != 52 || !r.getClassName().startsWith("mtb/"))
                    throw new IOException("Unexpected compile output: " + r.getClassName());
                ClassWriter w = new ClassWriter(0);
                r.accept(new ClassRemapper(w,mapper),0);
                Path dest = output.resolve(input.relativize(path));
                Files.createDirectories(dest.getParent());
                Files.write(dest,w.toByteArray());
            }
        }
        System.out.println("MCP -> SRG member mappings applied: " + mapper.changed);
    }
}
