package mtb.qz;

import club.heiqi.qz_architect.content.BuiltinContentSemantics;
import club.heiqi.qz_architect.content.vanilla.VanillaSpatialContracts;
import club.heiqi.qz_architect.core.construction.ConstructionData.Interpretation;
import club.heiqi.qz_architect.core.construction.ConstructionData.Material;
import club.heiqi.qz_architect.core.content.ContentRecord;
import club.heiqi.qz_architect.core.content.ContentSemantics;
import club.heiqi.qz_architect.core.content.RecordRef;
import club.heiqi.qz_architect.core.content.SemanticFields;
import club.heiqi.qz_architect.core.content.SemanticValue;
import club.heiqi.qz_architect.core.library.BlueprintIdentity;
import club.heiqi.qz_architect.core.space.SpatialTransform;
import club.heiqi.qz_architect.platform.forge.content.ForgeVanillaStateCodec;
import club.heiqi.qz_architect.storage.binary.BodyReader;
import club.heiqi.qz_architect.storage.png.PngCardReader;
import club.heiqi.qz_architect.storage.png.PngCardRewriter;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Read the actual Qz body, without a running game. Intentionally accepts only exact,
 * one-item vanilla records and explicit preserve cells. No hidden entities or annexes.
 * A local operator stages the cards. Files supplied by a scenario are never opened.
 */
final class CardData {
    static final int MAX_BYTES = 8 * 1024 * 1024;
    static final int MAX_CELLS = 4194304;
    final BlueprintIdentity identity;
    final String sha256;
    final int width, height, length;
    final long pages, records;
    final byte[] cells;  // [Y][Z][X], 0 = PRESERVE
    final List<Tile> palette = new ArrayList<>();
    int preserve;

    private static void require(boolean ok, String message) throws IOException {
        if (!ok) throw new IOException(message);
    }

    static String digest(Path path) throws IOException {
        BasicFileAttributes attrs = Files.readAttributes(path, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
        require(attrs.isRegularFile() && !attrs.isSymbolicLink() && !attrs.isOther()
                && attrs.size() > 0 && attrs.size() <= MAX_BYTES, "Invalid card file or size");
        MessageDigest sha;
        try {
            sha = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
        try (java.io.InputStream input = Files.newInputStream(path, LinkOption.NOFOLLOW_LINKS)) {
            byte[] buffer = new byte[16384];
            int total = 0;
            for (int n; (n = input.read(buffer)) != -1;) {
                total += n;
                require(total <= MAX_BYTES, "Card size changed");
                sha.update(buffer, 0, n);
            }
            require(total == attrs.size(), "Card size changed");
        }
        StringBuilder text = new StringBuilder(64);
        for (byte b : sha.digest()) {
            text.append(Character.forDigit((b & 255) >>> 4, 16)).append(Character.forDigit(b & 15, 16));
        }
        return text.toString();
    }

    static final class Tile {
        final String key;
        final int meta;
        int count;

        Tile(String key, int meta) {
            this.key = key;
            this.meta = meta;
        }
    }

    private int decode(ContentRecord record, ContentSemantics semantics, SpatialTransform identity)
            throws IOException {
        String key = record.contract;
        require(ContentRecord.ENTRY.equals(record.ref.partition), "Non-block record");
        if (BuiltinContentSemantics.PRESERVE.equals(key)) {
            require(SemanticValue.properties().equals(record.value), "Malformed preserve record");
            return 0;
        }
        require(key.startsWith("minecraft:") && !VanillaSpatialContracts.blockEntity(key),
                "Unsupported block " + key);
        Interpretation interpreted = semantics.interpret(record, identity);
        require(key.equals(interpreted.identity) && !interpreted.dependent && !interpreted.tileEntity
                && interpreted.problem.isEmpty() && interpreted.materials.size() == 1,
                "Ambiguous material " + key);
        Material item = interpreted.materials.get(0);
        require(key.equals(item.identity) && item.count == 1 && item.data() == null
                && item.damage >= 0 && item.damage < 16, "Non-trivial material " + key);
        SemanticValue state = ForgeVanillaStateCodec.decodeSpatial(key, item.damage);
        require(state != null && ForgeVanillaStateCodec.encodeSpatial(key, state) == item.damage,
                "Unknown vanilla state " + key);
        state = SemanticFields.with(state, "block_entity", SemanticValue.bool(false));
        state = SemanticFields.with(state, "semantic_complete", SemanticValue.bool(true));
        require(state.equals(record.value), "Non-canonical or extended state " + key);
        for (int i = 1; i < palette.size(); ++i) {
            Tile tile = palette.get(i);
            if (tile.key.equals(key) && tile.meta == item.damage) return i;
        }
        require(palette.size() < 255, "Too many materials");
        palette.add(new Tile(key, item.damage));
        return palette.size() - 1;
    }

    CardData(Path path, String expectedDigest, int limit, ContentSemantics semantics) throws IOException {
        sha256 = digest(path);
        require(sha256.equals(expectedDigest), "Original PNG SHA-256 mismatch");
        try (PngCardReader png = new PngCardReader(path); BodyReader body = new BodyReader(png)) {
            identity = png.identity();
            long volume = Math.multiplyExact(Math.multiplyExact(body.sizeX(), body.sizeY()), body.sizeZ());
            require(volume > 0 && volume <= Math.min(limit, MAX_CELLS), "Card volume exceeds budget");
            pages = body.pageCount();
            records = body.recordCount();
            require(records > 0 && records <= 255 && body.attachmentCount() == 0 && body.entityCount() == 0,
                    "Attachments, entities or unbounded palette");
            width = Math.toIntExact(body.sizeX());
            height = Math.toIntExact(body.sizeY());
            length = Math.toIntExact(body.sizeZ());
            PngCardRewriter.verify(path, identity, () -> !Thread.currentThread().isInterrupted());
            body.verifyStructure(1024 * 1024);
            SpatialTransform transform = SpatialTransform.identity(width, height, length);
            cells = new byte[(int) volume];
            Arrays.fill(cells, (byte) -1);
            palette.add(new Tile(BuiltinContentSemantics.PRESERVE, 0));
            Map<RecordRef, Integer> resolved = new HashMap<>();
            body.readCellRefs(0, 0, 0, width - 1, height - 1, length - 1, (x, y, z, ref) -> {
                if (Thread.currentThread().isInterrupted()) throw new InterruptedIOException("Card read cancelled");
                Integer value = resolved.get(ref);
                if (value == null) {
                    value = decode(body.record(ref), semantics, transform);
                    resolved.put(ref, value);
                }
                int index = Math.toIntExact((y * length + z) * width + x);
                require(cells[index] == -1, "Duplicate cell");
                cells[index] = value.byteValue();
                palette.get(value).count++;
            });
            for (byte cell : cells) require(cell != -1, "Incomplete grid");
            require(resolved.size() == records, "Unused record");
            preserve = palette.get(0).count;
        }
        require(digest(path).equals(sha256), "Card changed during read");
    }

    JsonObject summary() {
        JsonObject out = new JsonObject();
        out.addProperty("sha256", sha256);
        out.addProperty("identity", identity.toString());
        out.addProperty("pages", pages);
        out.addProperty("records", records);
        JsonArray size = new JsonArray();
        for (int n : new int[]{width, height, length}) size.add(new com.google.gson.JsonPrimitive(n));
        out.add("sizeXYZ", size);
        out.addProperty("solid", cells.length - preserve);
        out.addProperty("preserve", preserve);
        out.addProperty("kinds", palette.size() - 1);
        JsonArray materials = new JsonArray();
        for (int i = 1; i < palette.size(); ++i) {
            Tile tile = palette.get(i);
            JsonObject row = new JsonObject();
            row.addProperty("block", tile.key);
            row.addProperty("meta", tile.meta);
            row.addProperty("count", tile.count);
            materials.add(row);
        }
        out.add("materials", materials);
        return out;
    }
}
