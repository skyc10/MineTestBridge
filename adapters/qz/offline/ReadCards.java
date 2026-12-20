package mtb.qz;

import club.heiqi.qz_architect.core.content.ContentSemantics;
import com.google.gson.JsonObject;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Base64;

/** Operator CLI only. Never packaged inside a game mod. */
public final class ReadCards {
    private ReadCards() {}

    public static void main(String[] args) throws Exception {
        if (args.length == 0 || args.length % 2 != 0) throw new IllegalArgumentException("Expected path SHA256 pairs");
        ContentSemantics semantics = ContentSemantics.snapshot();
        if (semantics.capability("qz:preserve") == null) {
            // Bare source builds have no META-INF/services entries.
            new club.heiqi.qz_architect.content.BuiltinContentSemantics().install();
            semantics = ContentSemantics.snapshot();
        }
        for (int i = 0; i < args.length; i += 2) {
            Path path = Paths.get(args[i]);
            CardData data = new CardData(path, args[i + 1], CardData.MAX_CELLS, semantics);
            JsonObject out = data.summary();
            out.addProperty("grid", Base64.getEncoder().encodeToString(data.cells));
            System.out.println(out);
        }
    }
}
