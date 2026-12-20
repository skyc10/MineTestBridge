package mtb.client.visual;

import com.google.gson.JsonObject;
import java.util.Locale;

/** A renderer name is evidence about the running context, not proof of GPU passthrough. */
final class RendererProbe {
    private RendererProbe() {}

    static JsonObject describe(String vendor, String renderer, String version) {
        JsonObject gl = new JsonObject();
        gl.addProperty("GL_VENDOR", vendor);
        gl.addProperty("GL_RENDERER", renderer);
        gl.addProperty("GL_VERSION", version);
        String name = ((vendor == null ? "" : vendor) + " " + (renderer == null ? "" : renderer))
                .toLowerCase(Locale.ROOT);
        String classification = "unverified";
        if (name.matches(".*(llvmpipe|softpipe|swrast|lavapipe|swiftshader|software rasterizer|gdi generic|basic render).*")) {
            classification = "software";
        } else if (renderer != null && !renderer.trim().isEmpty()
                && name.matches(".*(intel|radeon|amd|nvidia).*")) {
            classification = "hardware_candidate";
        }
        gl.addProperty("classification", classification);
        return gl;
    }
}
