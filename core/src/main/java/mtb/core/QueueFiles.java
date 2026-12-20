package mtb.core;

import com.google.gson.*;
import java.io.*;
import java.nio.*;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;

import static java.nio.file.LinkOption.NOFOLLOW_LINKS;
import static java.nio.file.StandardOpenOption.*;
import static mtb.core.Json.*;

/** Fixed filenames within an operator-private, same-host directory. Only used on the IO worker. */
final class QueueFiles {
    final Path root, requests, inbox, cancel, runs;

    QueueFiles(Path root) throws IOException {
        this.root = directory(root.toAbsolutePath().normalize());
        requests = directory(root.resolve("requests"));
        inbox = directory(root.resolve("inbox"));
        cancel = directory(root.resolve("cancel"));
        runs = directory(root.resolve("runs"));
    }

    static Path directory(Path p) throws IOException {
        if (Files.notExists(p, NOFOLLOW_LINKS)) {
            try { Files.createDirectory(p); } catch (FileAlreadyExistsException ignored) {}
        }
        verify(p,true);
        return p;
    }

    static void verify(Path p, boolean dir) throws IOException {
        BasicFileAttributes a = Files.readAttributes(p, BasicFileAttributes.class, NOFOLLOW_LINKS);
        if (a.isSymbolicLink() || a.isOther() || !(dir ? a.isDirectory() : a.isRegularFile())
                || !p.toRealPath().equals(p.toAbsolutePath().normalize()))
            throw new IOException("Unexpected file type or link in private queue");
    }

    boolean cancelled(String task) throws IOException {
        verify(cancel,true);
        Path marker = cancel.resolve(task + ".cancel");
        if (Files.notExists(marker, NOFOLLOW_LINKS)) return false;
        verify(marker,false);
        return true;
    }

    String next() throws IOException {
        verify(inbox,true);
        try (DirectoryStream<Path> files = Files.newDirectoryStream(inbox,"*.ready")) {
            for (Path file : files) {
                String name = file.getFileName().toString();
                String task = name.substring(0,name.length()-6);
                if (!Contract.taskId(task)) continue;
                verify(file,false);
                return task;
            }
        }
        return null;
    }

    void acknowledge(String task) throws IOException {
        verify(inbox,true);
        Files.deleteIfExists(inbox.resolve(task + ".ready"));
    }

    static byte[] read(Path p) throws IOException {
        verify(p.getParent(),true);
        verify(p,false);
        long size = Files.size(p);
        if (size > MAX_BYTES) throw new Problem("TOO_LARGE", "Payload exceeds 8 MiB");
        byte[] raw = new byte[(int)size];
        try (DataInputStream in = new DataInputStream(Files.newInputStream(p, READ, NOFOLLOW_LINKS))) {
            in.readFully(raw);
            if (in.read() != -1) throw new IOException("Request changed while being read");
        }
        return raw;
    }

    static void json(Path target, JsonObject data) throws IOException {
        bytes(target, GSON.toJson(data).getBytes(StandardCharsets.UTF_8));
    }

    static void bytes(Path target, byte[] payload) throws IOException {
        Path parent = target.getParent();
        verify(parent,true);
        if (Files.exists(target,NOFOLLOW_LINKS)) verify(target,false);
        Path tmp = Files.createTempFile(parent, ".mtb-", ".tmp");
        try {
            try (FileChannel f = FileChannel.open(tmp, WRITE, NOFOLLOW_LINKS)) {
                write(f,payload);
            }
            for (int attempt = 0; ; attempt++) {
                try {
                    Files.move(tmp,target,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
                    break;
                } catch (AccessDeniedException locked) {
                    // A short-lived Windows reader can deny a rename.
                    if (attempt == 6) throw locked;
                    try { Thread.sleep(3L << attempt); }
                    catch (InterruptedException stopped) { Thread.currentThread().interrupt(); throw locked; }
                }
            }
        } finally { Files.deleteIfExists(tmp); }
    }

    private static void write(FileChannel f, byte[] payload) throws IOException {
        ByteBuffer b = ByteBuffer.wrap(payload);
        while (b.hasRemaining()) f.write(b);
        f.force(true);
    }

    static void append(Path target, JsonObject event) throws IOException {
        verify(target.getParent(),true);
        if (Files.exists(target,NOFOLLOW_LINKS)) verify(target,false);
        byte[] payload = (GSON.toJson(event) + "\n").getBytes(StandardCharsets.UTF_8);
        if (payload.length > MAX_BYTES) throw new IOException("Event exceeds the evidence limit");
        try (FileChannel f = FileChannel.open(target, CREATE, WRITE, APPEND, NOFOLLOW_LINKS)) {
            write(f,payload);
        }
    }
}
