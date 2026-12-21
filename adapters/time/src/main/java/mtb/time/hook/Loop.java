package mtb.time.hook;

import net.minecraft.launchwrapper.IClassTransformer;
import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;
import static org.objectweb.asm.Opcodes.*;

/** Only the dedicated 1614 run loop. No tick body, global clock, tick calls or jump targets are replaced. */
public final class Loop implements IClassTransformer {
    private static final String SERVER = "net.minecraft.server.MinecraftServer";
    private static final String GATE = "mtb/time/hook/Gate";

    private static AbstractInsnNode prev(AbstractInsnNode n) {
        do { n = n.getPrevious(); } while (n != null && n.getOpcode() < 0);
        return n;
    }

    private static boolean variable(AbstractInsnNode n, int op, int slot) {
        return n instanceof VarInsnNode && n.getOpcode()==op && ((VarInsnNode)n).var==slot;
    }

    private static boolean fifty(AbstractInsnNode n) {
        return n instanceof LdcInsnNode && Long.valueOf(50).equals(((LdcInsnNode)n).cst);
    }

    private static MethodInsnNode hook(String name) {
        return new MethodInsnNode(INVOKESTATIC,GATE,name,"(J)J",false);
    }

    public byte[] transform(String name, String transformed, byte[] original) {
        if (!SERVER.equals(transformed) || original == null) return original;
        try {
            ClassNode type = new ClassNode();
            new ClassReader(original).accept(type,0);
            for (Object raw : type.methods) {
                MethodNode method = (MethodNode)raw;
                if (!"run".equals(method.name) || !"()V".equals(method.desc)) continue;
                if (!rewrite(method.instructions,type.name)) {
                    System.err.println("MTB_TIME_UNAVAILABLE LOOP_SHAPE");
                    return original;
                }
                ClassWriter out = new ClassWriter(ClassWriter.COMPUTE_MAXS);
                type.accept(out);
                return out.toByteArray();
            }
        } catch (RuntimeException | LinkageError incompatible) {
            System.err.println("MTB_TIME_UNAVAILABLE " + incompatible.getClass().getSimpleName());
        }
        return original;
    }

    private static boolean rewrite(InsnList code, String owner) {
        AbstractInsnNode add=null, tick=null, sleep=null;
        int calls=0;
        for (AbstractInsnNode n : code.toArray()) {
            if (n.getOpcode()==LADD) {
                if (add!=null) return false;
                add=n;
            }
            if (!(n instanceof MethodInsnNode)) continue;
            MethodInsnNode m=(MethodInsnNode)n;
            if (GATE.equals(m.owner)) return false;
            if (owner.equals(m.owner) && ("func_71217_p".equals(m.name) || "tick".equals(m.name))
                    && "()V".equals(m.desc) && m.getOpcode()==INVOKEVIRTUAL) {
                calls++;
                tick=n;
            }
            if ("java/lang/Thread".equals(m.owner) && "sleep".equals(m.name) && "(J)V".equals(m.desc)) {
                if (sleep!=null) return false;
                sleep=n;
            }
        }
        if (calls!=2 || add==null || sleep==null || code.indexOf(add)>=code.indexOf(tick)
                || code.indexOf(tick)>=code.indexOf(sleep)) return false;
        // Match the exact accumulator update, >50 back edge and sleep(max(1,50-credit)).
        AbstractInsnNode store=prev(prev(tick)), minus=prev(store), amount=prev(minus), load=prev(amount);
        if (!(store instanceof VarInsnNode) || store.getOpcode()!=LSTORE || minus.getOpcode()!=LSUB
                || !fifty(amount) || !variable(prev(tick),ALOAD,0)) return false;
        int slot=((VarInsnNode)store).var;
        AbstractInsnNode branch=prev(load), compare=prev(branch), bound=prev(compare);
        AbstractInsnNode max=prev(sleep);
        if (!variable(load,LLOAD,slot) || branch.getOpcode()!=IFLE || compare.getOpcode()!=LCMP
                || !fifty(bound) || !variable(prev(bound),LLOAD,slot)
                || !variable(prev(prev(add)),LLOAD,slot) || !variable(add.getNext(),LSTORE,slot)
                || !(max instanceof MethodInsnNode) || !"java/lang/Math".equals(((MethodInsnNode)max).owner)
                || !"max".equals(((MethodInsnNode)max).name) || prev(max).getOpcode()!=LSUB
                || !variable(prev(prev(max)),LLOAD,slot) || !fifty(prev(prev(prev(max))))) return false;
        code.insert(new MethodInsnNode(INVOKESTATIC,GATE,"enter","()V",false));
        code.insert(add,hook("credit"));
        InsnList boundary=new InsnList();
        boundary.add(new VarInsnNode(LLOAD,slot));
        boundary.add(hook("residual"));
        boundary.add(new VarInsnNode(LSTORE,slot));
        code.insert(tick,boundary);
        code.insertBefore(sleep,hook("delay"));
        return true;
    }
}
