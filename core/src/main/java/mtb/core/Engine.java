package mtb.core;

import com.google.gson.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.*;

import static mtb.core.Json.*;
import static mtb.core.QueueFiles.*;

/**
 * A single-writer local bridge. The IO worker owns validation, journals, assertion and scheduling.
 * Game code only sees immutable intents and hands back detached JSON. A volatile handoff in each
 * direction ensures that a tick cannot repeat a finished action while disk IO is still pending.
 */
public final class Engine implements AutoCloseable {
    private final Path root;
    private final Contract contract;
    private final JsonObject environment;
    private final Consumer<Throwable> errors;
    private final ScheduledExecutorService io;
    private volatile long tick, lastTickMs;
    private volatile Dispatch dispatch;
    private volatile boolean stopping, faulted;
    private volatile Session client;
    private QueueFiles queue;
    private Task task;
    private long nextHeartbeat, nextPoll;

    private static final class Dispatch {
        final Task task;
        final JsonObject step; // null signals cleanup
        // The IO worker may withdraw an idle dispatch, never one inside a game callback.
        static final int IDLE = 0, RUNNING = 1, COMPLETE = 2, WITHDRAWN = 3;
        final AtomicInteger phase = new AtomicInteger(IDLE);
        volatile JsonObject progress;
        long tick;
        JsonObject result, evidence;
        Problem failure;
        Dispatch(Task task, JsonObject step) { this.task = task; this.step = step; }
    }

    private static final class Task {
        final JsonObject input;
        final RunLog log;
        final long deadline, tickLimit;
        int offset;
        String state, verdict;
        JsonObject error;
        volatile boolean stopped;
        boolean archived;
        long lastProgress;
        Task(JsonObject input, RunLog log) {
            this.input = input;
            this.log = log;
            JsonObject limits = input.getAsJsonObject("limits");
            deadline = log.receivedMs + 1000L * integer(limits.get("seconds"));
            tickLimit = log.startTick + integer(limits.get("ticks"));
        }

        boolean expired(long now, long tick) { return now >= deadline || tick >= tickLimit; }

        JsonObject next() {
            JsonArray steps = input.getAsJsonArray("steps");
            return offset == steps.size() ? null : steps.get(offset).getAsJsonObject();
        }
    }

    public Engine(Path root, Contract contract, JsonObject environment, Consumer<Throwable> errors) {
        this.root = root.toAbsolutePath().normalize();
        this.contract = contract;
        this.environment = environment;
        this.errors = errors;
        io = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r,"MTB-local-queue");
            t.setDaemon(true);
            return t;
        });
    }

    public void start() {
        lastTickMs = System.currentTimeMillis();
        io.scheduleWithFixedDelay(this::poll,0,15,TimeUnit.MILLISECONDS);
    }

    /** Called once per server tick. Never blocks on a file, future or socket. */
    public void tick(long tick, Session.Factory platform) {
        this.tick = tick;
        lastTickMs = System.currentTimeMillis();
        if (faulted || stopping) { cleanup(); return; }
        Dispatch d = dispatch;
        if (d == null || !d.phase.compareAndSet(Dispatch.IDLE,Dispatch.RUNNING)) return;
        d.tick = tick;
        try {
            if (d.step == null) {
                try { d.result = client == null ? obj() : client.usage(); }
                finally { cleanup(); }
            } else {
                if (d.task.stopped || d.task.expired(lastTickMs,tick)) {
                    d.phase.set(Dispatch.IDLE);
                    return;
                }
                if (client == null) client = platform.open(d.task.input, Collections.unmodifiableMap(d.task.log.results),
                        data -> { Dispatch now = dispatch; if (now != null) now.progress = data; });
                if (d.task.stopped || faulted) {
                    d.phase.set(Dispatch.IDLE);
                    return;
                }
                d.result = client.step(tick,d.step);
                if (d.result == null) {
                    d.phase.set(Dispatch.IDLE);
                    return;
                }
            }
        } catch (RuntimeException | LinkageError | AssertionError error) {
            if (error instanceof Problem) d.failure = (Problem)error;
            else {
                errors.accept(error);
                d.failure = new Problem("PLATFORM_ERROR", error.getClass().getSimpleName());
            }
            if (client != null) {
                try { d.evidence = client.failureEvidence(); }
                catch (RuntimeException | LinkageError e) { errors.accept(e); }
            }
        }
        d.phase.set(Dispatch.COMPLETE);
    }

    private void cleanup() {
        Session previous = client;
        client = null;
        if (previous != null) previous.close();
    }

    private void poll() {
        if (faulted || stopping) return;
        try {
            long now = System.currentTimeMillis();
            if (queue == null) {
                queue = new QueueFiles(root);
                recover();
            }
            if (task != null) advance(now);
            else if (now >= nextPoll && now - lastTickMs < 5000) {
                nextPoll = now + 50;
                String taskId = queue.next();
                if (taskId != null) accept(taskId);
            }
            if (now >= nextHeartbeat) {
                heartbeat(now - lastTickMs >= 5000 ? "STALLED" : task == null ? "READY" : "RUNNING");
                nextHeartbeat = now + 1000;
            }
        } catch (RuntimeException | IOException e) {
            // No subsequent intents may be issued after losing durable evidence.
            faulted = true;
            if (task != null) task.stopped = true;
            errors.accept(e);
            try { heartbeat("IO_ERROR"); } catch (Exception ignored) {}
        }
    }

    private void heartbeat(String state) throws IOException {
        JsonObject out = new JsonObject();
        environment.entrySet().forEach(e -> out.add(e.getKey(),e.getValue()));
        out.addProperty("state",state);
        out.addProperty("tick",tick);
        out.addProperty("heartbeatMs",System.currentTimeMillis());
        out.addProperty("lastTickMs",lastTickMs);
        out.addProperty("currentTask", task == null ? null : task.log.task);
        json(root.resolve("status.json"),out);
    }

    private void recover() throws IOException {
        try (DirectoryStream<Path> dirs = Files.newDirectoryStream(queue.runs)) {
            for (Path dir : dirs) {
                String id = dir.getFileName().toString();
                if (!Contract.taskId(id)) continue;
                verify(dir,true);
                if (Files.notExists(dir.resolve("summary.json"), LinkOption.NOFOLLOW_LINKS))
                    new RunLog(dir,id,contract.policy.session).recover(tick,contract.policy.session);
            }
        }
    }

    private void accept(String id) throws IOException {
        Path dir = queue.runs.resolve(id);
        verify(queue.runs,true);
        if (Files.exists(dir,LinkOption.NOFOLLOW_LINKS)) {
            verify(dir,true);
            queue.acknowledge(id);
            return;
        }
        Files.createDirectory(dir);
        RunLog log = new RunLog(dir,id,contract.policy.session);
        try {
            byte[] b;
            try { b = read(queue.requests.resolve(id + ".json")); }
            catch (NoSuchFileException e) { throw new Problem("MISSING_REQUEST","No matching request"); }
            log.initialize(b,environment,tick);
            JsonObject input = parse(b);
            contract.validate(input,id);
            log.bind(input);
            log.progress(tick,"QUEUED",null,null);
            task = new Task(input,log);
        } catch (Problem p) {
            log.end(tick,"REJECTED","UNSUPPORTED".equals(p.code) ? "UNSUPPORTED" : "BLOCKED",
                    p.difference(null),false);
        }
        queue.acknowledge(id);
        nextHeartbeat = 0;
    }

    private void advance(long now) throws IOException {
        Task t = task;
        RunLog log = t.log;
        Dispatch current = dispatch;
        if (current != null && current.step == null) {
            if (current.phase.get() != Dispatch.COMPLETE) {
                if (!t.archived && now - lastTickMs > 3000 && now >= t.deadline) {
                    // Cleanup still awaits a tick. Do not start another task in the meantime.
                    log.end(tick,"TIMED_OUT","BLOCKED",obj("code","NO_TICKS",
                            "message","Tick stalled. Cleanup is pending."),false);
                    t.archived = true;
                }
                return;
            }
            if (current.result != null) log.usage = current.result;
            if (current.failure != null) {
                t.error = current.failure.difference("cleanup");
                t.state = "INDETERMINATE";
                t.verdict = "BLOCKED";
            }
            if (!t.archived) log.end(tick,t.state,t.verdict,t.error,false);
            dispatch = null;
            task = null;
            nextHeartbeat = 0;
            return;
        }

        if (t.archived) {
            // A callback stalled beyond the wall budget. Never report success or make
            // another write, even if it eventually returns an apparently valid receipt.
            if (current == null || current.phase.get() != Dispatch.RUNNING) dispatch = new Dispatch(t,null);
            return;
        }
        if (current != null && current.phase.get() == Dispatch.COMPLETE) {
            dispatch = null;
            if (current.failure != null) {
                failure(current.step,current.failure,current.evidence);
                return;
            }
            confirm(current.step,current.result,current.tick);
        }

        if (t.stopped || t.expired(now,tick) || queue.cancelled(log.task)) {
            boolean time = t.expired(now,tick);
            t.stopped = true;
            if (dispatch != null && !dispatch.phase.compareAndSet(Dispatch.IDLE,Dispatch.WITHDRAWN)) {
                if (dispatch.phase.get() == Dispatch.RUNNING && now >= t.deadline && now - lastTickMs > 3000) {
                    log.end(tick,"INDETERMINATE","BLOCKED",obj("code","NO_TICKS","step",dispatch.step.get("id"),
                            "pendingIntent",true,"lastProgress",dispatch.progress,
                            "message","A game callback did not return. Reconcile from a saved copy."),false);
                    t.archived = true;
                }
                // Consume any concurrently completed receipt before cancelling further steps.
                return;
            }
            JsonObject step = t.next();
            JsonObject reason = obj("code",time ? "TIMEOUT" : "CANCELLED","step",step == null ? null : step.get("id"),
                    "message","Stopped before the next action. Confirmed changes are retained.");
            if (dispatch != null) {
                reason.add("lastProgress",dispatch.progress);
                reason.addProperty("pendingIntent",true);
            }
            finish(time ? "TIMED_OUT" : "CANCELLED","BLOCKED",reason);
            return;
        }
        if (dispatch != null) {
            JsonObject progress = dispatch.progress;
            if (progress != null && now - t.lastProgress >= 250) {
                t.lastProgress = now;
                log.progress(tick,"WAITING",dispatch.step,progress);
                log.event(tick,"PROGRESS",dispatch.step,progress);
            }
            return;
        }
        JsonObject step = t.next();
        if (step == null) {
            finish("FINISHED",log.assertions > 0 ? "PASS" : "OBSERVED",null);
            return;
        }
        String op = str(step,"op","");
        log.progress(tick,"RUNNING",step,null);
        log.event(tick,"INTENT",step,obj("mode",contract.mode(op),"at",step.get("at")));
        if (Contract.isAssertion(op)) {
            try {
                JsonObject result = Assertions.evaluate(step,log.results);
                log.assertions++;
                confirm(step,result,tick);
            } catch (Problem failure) { failure(step,failure,null); }
        } else dispatch = new Dispatch(t,step);
    }

    private void confirm(JsonObject step, JsonObject result, long observedTick) throws IOException {
        RunLog log = task.log;
        log.event(observedTick,"CONFIRMED",step,result);
        log.results.put(str(step,"id",""),result);
        task.offset++;
    }

    private void failure(JsonObject step, Problem problem, JsonObject evidence) throws IOException {
        if (Contract.isAssertion(str(step,"op",""))) task.log.assertions++;
        JsonObject error = problem.difference(str(step,"id",""));
        if (!error.has("xyz") && step.has("at")) error.add("xyz",step.get("at"));
        if (evidence != null && evidence.entrySet().size() > 0) error.add("evidence",evidence);
        task.log.event(tick,"ERROR",step,error);
        boolean unsupported = problem.code.startsWith("UNSUPPORTED");
        boolean failure = "ASSERTION_FAILED".equals(problem.code);
        finish("PLATFORM_ERROR".equals(problem.code) ? "INDETERMINATE" : "FINISHED",
                failure ? "FAIL" : unsupported ? "UNSUPPORTED" : "BLOCKED",error);
    }

    private void finish(String state, String verdict, JsonObject error) throws IOException {
        task.stopped = true;
        task.state = state;
        task.verdict = verdict;
        task.error = error;
        task.log.progress(tick,"CLOSING",null,error);
        dispatch = new Dispatch(task,null);
    }

    public boolean faulted() { return faulted; }

    /** Called on a normal server stop, when there will be no more ticks. */
    @Override public void close() {
        stopping = true;
        try { cleanup(); } catch (RuntimeException | LinkageError e) { errors.accept(e); }
        io.execute(() -> {
            try {
                if (task != null && !task.archived && !faulted) {
                    task.log.end(tick,"INDETERMINATE","BLOCKED",obj("code","SERVER_STOP",
                            "message","Server stopped during a task. Reconcile from evidence."),false);
                }
                if (queue != null) heartbeat("STOPPED");
            } catch (IOException e) { errors.accept(e); }
        });
        io.shutdown();
        try { if (!io.awaitTermination(15,TimeUnit.SECONDS)) io.shutdownNow(); }
        catch (InterruptedException stopped) { Thread.currentThread().interrupt(); io.shutdownNow(); }
    }
}
