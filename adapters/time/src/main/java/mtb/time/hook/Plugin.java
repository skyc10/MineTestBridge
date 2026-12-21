package mtb.time.hook;

import java.util.Map;
import cpw.mods.fml.relauncher.IFMLLoadingPlugin;

@IFMLLoadingPlugin.MCVersion("1.7.10")
@IFMLLoadingPlugin.SortingIndex(1001)
@IFMLLoadingPlugin.TransformerExclusions({"mtb.time.hook."})
public final class Plugin implements IFMLLoadingPlugin {
    public String[] getASMTransformerClass() {
        return Boolean.getBoolean("mtb.time.control") && Boolean.getBoolean("mtb.enabled")
                && Boolean.getBoolean("mtb.writes") ? new String[]{"mtb.time.hook.Loop"} : new String[0];
    }
    public String getModContainerClass() { return null; }
    public String getSetupClass() { return null; }
    public String getAccessTransformerClass() { return null; }
    public void injectData(Map<String,Object> data) {}
}
