package mtb.forge;

import com.google.gson.*;
import cpw.mods.fml.common.*;
import cpw.mods.fml.common.event.*;
import cpw.mods.fml.common.eventhandler.SubscribeEvent;
import cpw.mods.fml.common.gameevent.TickEvent;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import mtb.core.*;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.WorldServer;
import net.minecraftforge.common.*;
import org.apache.logging.log4j.*;

import static mtb.core.Json.*;

@Mod(modid = "minetestbridge", name = "MineTestBridge", version = "1.0.0", acceptableRemoteVersions = "*",
     acceptedMinecraftVersions = "[1.7.10]")
public final class MineTestBridge {
    private static final Logger LOG = LogManager.getLogger("MineTestBridge");
    private static final String WORLD = "MTB_Test";
    private Engine engine;
    private WorldServer world;
    private Policy policy;
    private long ticks;
    private boolean registered;
    private File source;

    @Mod.EventHandler
    public void init(FMLPreInitializationEvent event) {
        source = event.getSourceFile();
        if (event.getSide().isServer() && Boolean.getBoolean("mtb.enabled"))
            ForgeChunkManager.setForcedChunkLoadingCallback(this, (tickets, w) -> {
                // A previous process may have crashed. Never resurrect an old job's leases.
                for (ForgeChunkManager.Ticket ticket : tickets) ForgeChunkManager.releaseTicket(ticket);
            });
    }

    private static Path safe(Path file, boolean dir) throws IOException {
        if (Files.isSymbolicLink(file) || (dir ? !Files.isDirectory(file,LinkOption.NOFOLLOW_LINKS) :
                !Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS)) || !file.toRealPath().equals(file))
            throw new IOException("Missing or linked test instance component " + file.getFileName());
        return file;
    }

    private static byte[] read(Path file) throws IOException {
        if (Files.size(safe(file,false)) > 65536) throw new IOException("Oversized instance metadata");
        return Files.readAllBytes(file);
    }

    private static String marker(Path dir) throws IOException {
        return UUID.fromString(new String(read(dir.resolve(".mtb-isolated")), StandardCharsets.US_ASCII).trim()).toString();
    }

    @Mod.EventHandler
    public void start(FMLServerStartedEvent event) {
        if (!Boolean.getBoolean("mtb.enabled")) {
            LOG.info("MTB_DISABLED");
            return;
        }
        try {
            MinecraftServer server = MinecraftServer.getServer();
            if (!server.isDedicatedServer() || !"127.0.0.1".equals(server.getServerHostname()) ||
                    !WORLD.equals(server.getFolderName())) throw new IOException("Expected isolated loopback dedicated server");
            world = server.worldServerForDimension(0);
            if (world == null || world.isRemote || world.provider.dimensionId != 0 ||
                    !WORLD.equals(world.getWorldInfo().getWorldName())) throw new IOException("Expected test overworld");
            Path home = Paths.get("").toAbsolutePath().normalize();
            Path save = safe(home.resolve(WORLD),true);
            if (!world.getChunkSaveLocation().getCanonicalFile().toPath().equals(save))
                throw new IOException("Unexpected chunk directory");
            String instance = marker(home);
            if (!instance.equals(marker(save)) || !instance.equals(System.getProperty("mtb.instance")))
                throw new IOException("Test world marker mismatch");
            Path root = safe(home.resolve("mtb"),true);
            JsonObject config = parse(read(root.resolve("policy.json")));
            if (!instance.equals(str(config,"instance","")) || server.getServerPort() != num(config,"port",-1))
                throw new IOException("Instance or port mismatch");
            int[] lo = pos(config.getAsJsonObject("bounds"),"min"), hi = pos(config.getAsJsonObject("bounds"),"max");
            if (lo[1] < 0 || hi[1] >= world.getActualHeight()) throw new IOException("Invalid build height");
            policy = new Policy(config,UUID.randomUUID().toString(),Boolean.getBoolean("mtb.writes"));
            JsonObject actions = resource("mtb/actions.json");
            JsonObject nativeOps = resource("mtb/native.json");
            Set<String> capabilities = new TreeSet<>();
            nativeOps.entrySet().forEach(e -> capabilities.add(e.getKey()));
            capabilities.addAll(MachineFields.describe().keySet());
            for (String op : Adapters.FACTORIES.keySet()) if (actions.has(op)) capabilities.add(op);
            Contract contract = new Contract(actions,capabilities,policy);
            JsonObject env = policy.describe();
            JsonObject build = resource("mtb/build.json");
            env.add("build",build);
            env.addProperty("instance",instance);
            env.addProperty("mode","real_ticks");
            env.addProperty("minecraft",MinecraftForge.MC_VERSION);
            env.addProperty("forge",ForgeVersion.getVersion());
            env.addProperty("java",System.getProperty("java.version"));
            env.addProperty("seed",world.getSeed());
            env.addProperty("height",world.getActualHeight());
            env.addProperty("dimension",world.provider.dimensionId);
            env.addProperty("port",server.getServerPort());
            env.addProperty("world",WORLD);
            env.addProperty("serverOnly",true);
            if (source != null && source.isFile()) env.addProperty("jarSha256",sha256(Files.readAllBytes(source.toPath())));
            env.add("mods",value(RegistryOps.mods()));
            env.add("adapters",value(Adapters.VERSIONS));
            env.add("machineFields",value(MachineFields.describe()));
            env.addProperty("profile",str(config,"profile","unknown"));
            if (config.has("packSha256")) env.add("packSha256",config.get("packSha256"));
            if (config.has("snapshot")) env.add("snapshot",config.get("snapshot"));
            if (config.has("coldSeal")) {
                String cold = str(config,"coldSeal","");
                if (!cold.matches("[0-9a-f]{64}") || !"forge".equals(str(config,"profile",""))
                        || config.has("snapshot")) throw new IOException("Invalid Forge cold source identity");
                env.addProperty("coldSeal",cold);
            }
            env.add("capabilities",value(capabilities));
            env.addProperty("side","dedicated_server");
            env.addProperty("viewDistance",server.getConfigurationManager().getViewDistance());
            engine = new Engine(root,contract,env,e -> LOG.error("MTB_ERROR",e));
            ActorEvents.install();
            FMLCommonHandler.instance().bus().register(this);
            registered = true;
            engine.start();
            LOG.info("MTB_READY session={} writes={} capabilities={}",policy.session,policy.writes,capabilities.size());
        } catch (RuntimeException | IOException | LinkageError error) {
            LOG.error("MTB_REFUSED: cannot prove isolation or load contract",error);
        }
    }

    @SubscribeEvent
    public void tick(TickEvent.ServerTickEvent event) {
        if (event.phase != TickEvent.Phase.END || engine == null) return;
        engine.tick(++ticks,(input,results,progress) -> new ForgeSession(
                new ForgeContext(this,world,policy,input,results,progress)));
    }

    @Mod.EventHandler
    public void stop(FMLServerStoppingEvent event) {
        if (registered) FMLCommonHandler.instance().bus().unregister(this);
        if (engine != null) {
            engine.close();
            engine = null;
            LOG.info("MTB_STOPPED");
        }
    }
}
