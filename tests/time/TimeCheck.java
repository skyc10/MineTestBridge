package mtb.time.hook;

import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.Arrays;
import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;
import static org.objectweb.asm.Opcodes.*;

/** Check the pinned compiled loop without loading or running any Minecraft class. */
public final class TimeCheck {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError("Unexpected scheduler behavior");
    }

    public static void main(String[] args) throws Exception {
        byte[] raw=Files.readAllBytes(Paths.get(args[0]));
        String server="net.minecraft.server.MinecraftServer";
        Loop patch=new Loop();
        check(patch.transform(server,"other",raw)==raw);
        byte[] changed=patch.transform(server,server,raw);
        check(!Arrays.equals(raw,changed));
        check(patch.transform(server,server,changed)==changed);
        ClassNode node=new ClassNode(ASM5);
        new ClassReader(changed).accept(node,0);
        int ticks=0, hooks=0;
        for (MethodNode m:node.methods) for (AbstractInsnNode n:m.instructions.toArray()) {
            if (!(n instanceof MethodInsnNode)) continue;
            MethodInsnNode call=(MethodInsnNode)n;
            if (call.owner.equals("mtb/time/hook/Gate")) {
                check(m.name.equals("run"));
                hooks++;
            }
            if (m.name.equals("run") && call.name.equals("tick")) ticks++;
        }
        check(ticks==2 && hooks==4);
        new ClassReader(raw).accept(node=new ClassNode(ASM5),0);
        for (MethodNode m:node.methods) if (m.name.equals("run"))
            for (AbstractInsnNode n:m.instructions.toArray()) if (n instanceof LdcInsnNode
                    && Long.valueOf(50).equals(((LdcInsnNode)n).cst)) ((LdcInsnNode)n).cst=49L;
        ClassWriter writer=new ClassWriter(0);
        node.accept(writer);
        byte[] other=writer.toByteArray();
        check(patch.transform(server,server,other)==other);
        check(!Gate.available());
        Gate.enter();
        check(Gate.available() && Gate.credit(80)==80 && Gate.delay(20)==20 && Gate.residual(101)==101);
        Gate.arm(5,400);
        check(Gate.residual(1700)==0 && Gate.delay(10)>=400 && Gate.credit(500)==51 && Gate.grants()==1);
        check(Gate.residual(1)==0 && Gate.delay(50)==50 && Gate.credit(50)==50 && Gate.grants()==1);
        Gate.arm(1,1000);
        Gate.reset();
        check(Gate.delay(7)==7 && Gate.credit(60)==60 && Gate.grants()==1);
        for (int[] invalid:new int[][]{{0,1},{11,0},{1,1001},{1,-1}}) {
            try { Gate.arm(invalid[0],invalid[1]); throw new AssertionError("Invalid permit"); }
            catch (IllegalStateException expected) {}
        }
        System.out.println("Time adapter loop, shape rejection, one-shot gate and reset OK");
    }
}
