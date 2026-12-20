package mtb.client.visual;

import com.google.gson.JsonObject;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import javax.imageio.ImageIO;
import mtb.client.Wire;

/** Consumes a detached OpenGL pixel array. The background thread never sees the game. */
final class PngWriter {
    private PngWriter() {}

    private static Path directory(Path root, String name) throws IOException {
        Path path = root.resolve(name);
        if (!Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS) || !path.equals(path.toRealPath())) {
            throw new IOException("Untrusted visual directory");
        }
        return path;
    }

    static JsonObject save(Path bridge, String task, String step, int w, int h, int[] pixels)
            throws IOException, NoSuchAlgorithmException {
        String[] parts = task.split("\\.", -1);
        if (parts.length != 2) throw new IOException("Invalid task");
        String taskName = Wire.id(parts[0]) + "." + Wire.id(parts[1]);
        String name = Wire.id(step) + ".png";
        Path run = directory(directory(bridge.toRealPath(), "runs"), taskName);
        try {
            Files.createDirectory(run.resolve("visual"));
        } catch (FileAlreadyExistsException exists) {
            // Validate the existing directory below, including junctions and symlinks.
        }
        Path visual = directory(run, "visual");
        Path temp = Files.createTempFile(visual, ".capture-", ".tmp");
        try {
            BufferedImage image = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
            for (int row = 0; row < h; row++) {
                image.setRGB(0, h - 1 - row, w, 1, pixels, row * w, w);
            }
            if (!ImageIO.write(image, "png", temp.toFile())) throw new IOException("Missing PNG writer");
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[16384];
            try (InputStream input = Files.newInputStream(temp)) {
                int n;
                while ((n = input.read(buf)) != -1) digest.update(buf, 0, n);
            }
            StringBuilder hex = new StringBuilder(64);
            for (byte b : digest.digest()) hex.append(Integer.toHexString((b & 255) + 256).substring(1));
            JsonObject result = new JsonObject();
            result.addProperty("path", "visual/" + name);
            result.addProperty("sha256", hex.toString());
            result.addProperty("bytes", Files.size(temp));
            if (Thread.currentThread().isInterrupted()) throw new IOException("Cancelled");
            // Hard-link creation publishes an immutable, complete file and cannot replace an older capture.
            Files.createLink(visual.resolve(name), temp);
            return result;
        } finally {
            Files.deleteIfExists(temp);
        }
    }
}
