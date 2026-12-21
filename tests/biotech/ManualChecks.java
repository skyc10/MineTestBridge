package mtb.biotech;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import mtb.client.api.ClientFailure;

/** Synthetic public-page and refusal probes. Do not initialize a Minecraft class. */
public final class ManualChecks {
    private static int checked;
    private static void ensure(boolean valid) {
        if (!valid) throw new AssertionError();
        checked++;
    }
    private static void deny(Runnable test, String code) {
        try {
            test.run();
            throw new AssertionError("Expected " + code);
        } catch (ClientFailure error) {
            ensure(code.equals(error.code));
        }
    }

    private static JsonObject sample() {
        JsonObject page = new JsonObject();
        page.addProperty("section","设备手册 · ULV　1 / 15");
        page.addProperty("title","test");
        page.addProperty("text","line\nline");
        page.addProperty("album",false);
        page.addProperty("illustration",0);
        page.addProperty("diagram",false);
        page.addProperty("index","当前进度");
        page.addProperty("previous","");
        page.addProperty("next","下一级");
        page.add("options",new JsonArray());
        JsonObject frame = new JsonObject();
        frame.addProperty("revision","00112233-0000-0000-0000-987654321000");
        frame.add("page",page);
        return frame;
    }

    public static void main(String[] args) {
        JsonObject frame = sample();
        JsonObject page = frame.getAsJsonObject("page");
        page.addProperty("footer","private team");
        JsonObject out = Manual.parse(frame.toString());
        ensure(!out.has("revision") && !out.has("footer") && !out.toString().contains("private"));
        ensure(out.get("page").getAsInt() == 1 && out.get("lines").getAsInt() == 2);
        ensure(out.get("frameSha256").getAsString().matches("[0-9a-f]{64}"));
        ensure(Manual.button("next",out) == 5 && Manual.button("current",out) == 4);
        for (String action : new String[]{"previous","diagram","open","/biobook","reply","0","NEXT"}) {
            deny(() -> Manual.button(action,out),"BIO_BUTTON");
        }
        page.addProperty("album",true);
        deny(() -> Manual.parse(frame.toString()),"BIO_PRIVATE");
        page.addProperty("album",false);
        page.addProperty("section","private");
        deny(() -> Manual.parse(frame.toString()),"BIO_PRIVATE");
        page.addProperty("section","设备手册 · EV　5 / 15");
        page.addProperty("previous","上一级");
        deny(() -> Manual.parse(frame.toString()),"BIO_PRIVATE");
        page.getAsJsonArray("options").add(new com.google.gson.JsonPrimitive("查看五层装配图"));
        ensure(Manual.button("diagram",Manual.parse(frame.toString())) == 0);
        ensure(Manual.button("previous",Manual.parse(frame.toString())) == 3);
        page.addProperty("diagram",true);
        deny(() -> Manual.parse(frame.toString()),"BIO_PRIVATE");
        JsonArray labels = new JsonArray();
        labels.add(new com.google.gson.JsonPrimitive("返回操作说明"));
        page.add("options",labels);
        ensure(Manual.parse(frame.toString()).get("diagram").getAsBoolean());
        page.addProperty("index","封面");
        deny(() -> Manual.parse(frame.toString()),"BIO_PRIVATE");
        deny(() -> Manual.parse("{}"),"BIO_PRIVATE");
        deny(() -> Manual.parse("{" + frame.toString().substring(1) + "{}"),"BIO_PRIVATE");
        System.out.println("BioTech manual synthetic probes: " + checked);
    }
}
