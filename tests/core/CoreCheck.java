package mtb.core;

import com.google.gson.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.*;
import static mtb.core.Json.*;

public final class CoreCheck {
    private static Path base;
    private static Contract contract;
    private static JsonObject status;
    private static int checks;
    private static long tick;
    private static final List<Throwable> errors = new CopyOnWriteArrayList<>();
    private static final AtomicInteger actions = new AtomicInteger(), closed = new AtomicInteger();
    private static final Thread owner = Thread.currentThread();

    private static void check(boolean ok, String name) {
        if (!ok) throw new AssertionError(name);
        checks++;
    }

    private static JsonObject json(Path file) throws Exception { return parse(Files.readAllBytes(file)); }
    private static byte[] utf(String s) { return s.getBytes(StandardCharsets.UTF_8); }
    private static void bad(String code,Runnable op) {
        try { op.run(); throw new AssertionError("Expected "+code); }
        catch (Problem p) { check(p.code.equals(code),p.code + " != " + code); }
    }

    private static void contracts(Path file, Path actionsFile) throws Exception {
        JsonObject in = json(file);
        status = in.getAsJsonObject("status");
        Set<String> names = new HashSet<>();
        for (JsonElement s : status.getAsJsonArray("capabilities")) names.add(s.getAsString());
        contract = new Contract(json(actionsFile),names,new Policy(status,"qa-session-01",true));
        for (JsonElement item : in.getAsJsonArray("cases")) {
            JsonObject vector = item.getAsJsonObject();
            String name = str(vector,"name","");
            byte[] data = utf(str(vector,"input",""));
            boolean ok = "OK".equals(str(vector,"expected",""));
            try {
                JsonObject scene = parse(data);
                String task = str(scene,"runId","")+"."+str(scene,"requestId","");
                contract.validate(scene,task);
                check(ok,"accepted "+name);
                check(str(vector.getAsJsonObject("sdk"),"sha256","").equals(sha256(data)),"request digest "+name);
            } catch (Problem p) { check(!ok,"rejected "+name+" "+p.code); }
        }
        check(!Contract.taskId("x../abc") && !Contract.id("NUL") && !Contract.id("a/b"),"unsafe path");
        for (String invalid : Arrays.asList("[]","{}{}","{a:1}","{\"a\":1,\"a\":2}",
                "{\"n\":1e9999}","{\"q\":NaN}","{\"q\":\"one\ntwo\"}","{\"x\":\"\\ud800\"}","{\"x\":\"\\uDC00\"}",
                "{\"k\":9223372036854775808}","{\"a\":true,}","\ufeff{}","{\"q\":\"a\\'\"}"))
            bad("INVALID_JSON",()->parse(utf(invalid)));
        bad("INVALID_JSON",()->parse(new byte[]{(byte)0xfd}));
        bad("INVALID_INTEGER",()->integer(parse(utf("{\"n\":1e0}")).get("n")));
        check(integer(new JsonPrimitive(new java.math.BigDecimal("7")))==7,"network integer");
        check(parse(utf("{\"q\":\"\\ud83c\\udf3f\"}")).get("q").getAsString().equals("🌿"),"paired surrogate");
        check(!Assertions.equalValues(value(9007199254740992L),value(9007199254740993L)),"large integers");
        check(!Assertions.equalValues(value(1),value(true)),"boolean vs number");
        Budget b = new Budget(contract.policy,obj("ticks",1,"seconds",1,"maxBlocks",2,"maxChunks",1));
        b.check(-16,20,-16);
        b.check(-1,20,-1);
        bad("BUDGET_EXCEEDED",()->b.check(0,20,-1));
        b.charge(2);
        bad("BUDGET_EXCEEDED",()->b.charge(Integer.MAX_VALUE));
        System.out.println("Python / Java contract vectors: "+in.getAsJsonArray("cases").size());
    }

    private static JsonObject scene(String id, int ticks, int seconds, JsonObject... steps) {
        return obj("protocol","1.0","runId","verify","requestId",id,"worldSession","qa-session-01",
                "actor",obj("id","alice","kind","server_actor"),"steps",steps,
                "limits",obj("ticks",ticks,"seconds",seconds,"maxBlocks",10,"maxChunks",1));
    }

    private static Path dir(String name) { return base.resolve("runs/verify."+name); }
    private static Path publish(JsonObject s) throws Exception {
        String name = str(s,"requestId","");
        QueueFiles.json(base.resolve("requests/verify."+name+".json"),s);
        Files.createFile(base.resolve("inbox/verify."+name+".ready"));
        return dir(name);
    }

    private static void await(BooleanSupplier done, Runnable loop, int ms, String reason) throws Exception {
        long end = System.nanoTime()+ms*1000000L;
        while (!done.getAsBoolean()) {
            if (System.nanoTime() >= end) throw new AssertionError("Timeout "+reason+" "+errors);
            loop.run();
            Thread.sleep(6);
        }
    }

    private static final Session.Factory probe = (input,results,progress) -> new Session() {
        public JsonObject step(long t, JsonObject step) {
            check(Thread.currentThread()==owner,"game thread");
            String id = str(step,"id","");
            if ("hold".equals(id)) { progress.accept(obj("at",t)); return null; }
            if ("unloaded".equals(id)) throw new Problem("CHUNK_UNLOADED","No block observation",8,80,8);
            if ("mid".equals(id)) {
                try {
                    Files.createFile(base.resolve("cancel/verify.mid.cancel"));
                    Thread.sleep(200);
                } catch (Exception e) { throw new AssertionError(e); }
            }
            actions.incrementAndGet();
            return obj("count",1,"xyz",arr(8,80,8),"items",arr("one"));
        }
        public JsonObject failureEvidence() { return obj("before",0); }
        public void close() { check(Thread.currentThread()==owner,"cleanup thread"); closed.incrementAndGet(); }
    };

    private static Engine start() throws Exception {
        Engine engine = new Engine(base,contract,status,errors::add);
        engine.start();
        await(()->Files.isRegularFile(base.resolve("status.json")),()->{},3000,"ready");
        return engine;
    }

    private static JsonObject result(Engine engine, String id, String state, String verdict) throws Exception {
        Path path=dir(id).resolve("summary.json");
        await(()->Files.exists(path),()->engine.tick(++tick,probe),5000,id);
        JsonObject summary = json(path);
        check(state.equals(str(summary,"state","")) && verdict.equals(str(summary,"verdict","")),id+" "+summary);
        return summary;
    }

    private static JsonObject read(String id) { return obj("id",id,"op","world.get","at",arr(8,80,8)); }
    private static JsonObject write(String id) { return obj("id",id,"op","world.set","block","minecraft:stone","at",arr(8,80,8)); }
    private static JsonObject assertion(String field,int expected) {
        return obj("id","expected","op","assert.equal","field",field,"expected",expected);
    }

    private static void observations() {
        JsonObject source = obj("xyz",arr(1,2,3),"counts",arr(9007199254740992L,9007199254740993L),
                "fraction",arr(0.1,0.2),"flag",true,"null",null);
        Map<String,JsonObject> results = Collections.singletonMap("s",source);
        check(flag(Assertions.evaluate(obj("op","assert.delta","before","s.counts.0","after","s.counts.1",
                "expected",1),results),"passed"),"integer delta past 2^53");
        check(flag(Assertions.evaluate(obj("op","assert.total","fields",arr("s.fraction.0","s.fraction.1"),
                "expected",0.3),results),"passed"),"exact decimal sum");
        check(flag(Assertions.evaluate(obj("op","assert.range","field","s.fraction.0","min",0.1,
                "max",0.1),results),"passed"),"inclusive range");
        bad("FIELD_UNAVAILABLE",()->Assertions.evaluate(obj("op","assert.delta","before","s.counts.7",
                "after","s.counts.1","expected",1),results));
        bad("FIELD_TYPE",()->Assertions.evaluate(obj("op","assert.total","fields",arr("s.flag","s.null"),
                "expected",1),results));
        bad("FIELD_TYPE",()->Assertions.evaluate(obj("op","assert.range","field","s.null","min",0,
                "max",1),results));
        bad("ASSERTION_FAILED",()->Assertions.evaluate(obj("op","assert.total","fields",arr("s.counts.0",
                "s.counts.1"),"expected",18014398509481984L),results));
        check(ObservationWindow.matches(value(9007199254740993L),value(9007199254740992L),"gt"),"large comparison");
        check(ObservationWindow.matches(value("idle"),value("active"),"ne"),"string inequality");
        check(ObservationWindow.matches(value(4),value(4.0),"gte"),"numeric threshold");
        check(ObservationWindow.matches(value(4.0),value(4),"eq"),"integral decimal");
        bad("FIELD_TYPE",()->ObservationWindow.matches(value("0"),value(0),"ne"));
        bad("FIELD_TYPE",()->ObservationWindow.matches(value(false),value(true),"gt"));
        ObservationWindow waiting = new ObservationWindow(obj("ticks",6,"stable",3));
        check(!waiting.observe(10,true,obj()) && !waiting.observe(11,false,obj())
                && !waiting.observe(12,true,obj()) && !waiting.observe(14,true,obj())
                && !waiting.observe(15,true,obj()) && waiting.observe(16,true,obj()),"reset after mismatch and gap");
        check(num(waiting.progress(),"missedTicks",0)==1 && num(waiting.progress(),"stable",0)==3,"window detail");
        bad("INVALID_TICK",()->waiting.observe(16,true,obj()));
        ObservationWindow timeout = new ObservationWindow(obj("ticks",2,"stable",2));
        check(!timeout.observe(0,true,obj()) && !timeout.observe(1,false,obj()),"not yet stable");
        try {
            timeout.observe(2,true,source);
            throw new AssertionError("timeout expected");
        } catch (Problem p) {
            check(p.code.equals("CONDITION_TIMEOUT") && source.equals(p.details.get("observed"))
                    && num(p.details.getAsJsonObject("window"),"longest",0)==1,"timeout evidence");
        }
        FieldSeries series = new FieldSeries(obj("fields",arr("sample:a","sample:b"),"ticks",3));
        check(!series.add(20,arr(false,9007199254740992L)),"series starts");
        JsonObject saved = series.progress();
        bad("INCOMPLETE_SERIES",series::result);
        bad("OBSERVATION_GAP",()->series.add(22,arr(false,9007199254740992L)));
        bad("INVALID_OBSERVATION",()->series.add(21,arr(false)));
        bad("INVALID_OBSERVATION",()->series.add(21,arr(false,null)));
        check(!series.add(21,arr(true,9007199254740993L)) && series.add(22,arr(false,9007199254740993L)),
                "one row per tick");
        JsonObject stream = series.result();
        check(saved.get("changes").equals(arr(0,0)) && stream.get("changes").equals(arr(2,1))
                && num(stream,"lastTick",0)==22 && stream.getAsJsonArray("samples").size()==3,"change counts");
        bad("BUDGET_EXCEEDED",()->new FieldSeries(obj("fields",arr("a","b","c","d","e","f"),"ticks",200)));
        FieldSeries large = new FieldSeries(obj("fields",arr("a","b"),"ticks",200));
        String text = new String(new char[1024]).replace((char)0,'界');
        bad("BUDGET_EXCEEDED",()->{for(int i=1;i<=200;i++) large.add(i,arr(text,text));});
    }

    private static void engine() throws Exception {
        try (Engine engine = start()) {
            JsonObject outside=write("outside"); outside.add("at",arr(100,80,8));
            publish(scene("bad",400,5,write("first"),outside));
            result(engine,"bad","REJECTED","BLOCKED");
            JsonObject stale=scene("stale",400,5,write("first"));
            stale.addProperty("worldSession","previous");
            publish(stale);
            result(engine,"stale","REJECTED","BLOCKED");
            check(actions.get()==0,"reject before writes");
            Path first=publish(scene("once",400,5,write("change"),assertion("change.count",1)));
            JsonObject ok=result(engine,"once","FINISHED","PASS");
            check(num(ok,"assertions",0)==1 && actions.get()==1 && closed.get()==1,"one operation");
            List<String> journal = Files.readAllLines(first.resolve("events.jsonl"));
            check(journal.size()==6 && journal.get(1).contains("INTENT") && journal.get(2).contains("CONFIRMED"),"journal");
            Path marker=Files.createFile(base.resolve("inbox/verify.once.ready"));
            await(()->!Files.exists(marker),()->engine.tick(++tick,probe),2500,"duplicate receipt");
            check(actions.get()==1 && Files.readAllLines(first.resolve("events.jsonl")).equals(journal),"no duplicate mutation");
            publish(scene("observed",400,5,read("inspect")));
            result(engine,"observed","FINISHED","OBSERVED");
            publish(scene("fail",400,5,read("inspect"),assertion("inspect.count",2),write("after")));
            JsonObject fail = result(engine,"fail","FINISHED","FAIL");
            check(fail.getAsJsonObject("firstDifference").getAsJsonArray("xyz").get(0).getAsInt()==8,"xyz");
            Path prefix=dir("fail").resolve("repro.json");
            check(json(prefix).getAsJsonArray("steps").size()==2 &&
                    sha256(Files.readAllBytes(prefix)).equals(str(fail,"reproSha256","")),"failure prefix");
            publish(scene("missing",400,5,read("inspect"),assertion("inspect.unknown",0)));
            JsonObject unavailable=result(engine,"missing","FINISHED","BLOCKED");
            check(str(unavailable.getAsJsonObject("firstDifference"),"code","").equals("FIELD_UNAVAILABLE"),"missing");
            publish(scene("numbers",400,5,read("initial"),read("last"),
                    obj("id","within","op","assert.range","field","last.count","min",1,"max",2),
                    obj("id","movement","op","assert.delta","before","initial.count","after","last.count","expected",0),
                    obj("id","sum","op","assert.total","fields",arr("initial.count","last.count"),"expected",2)));
            JsonObject numbers=result(engine,"numbers","FINISHED","PASS");
            check(num(numbers,"assertions",0)==3 && num(numbers,"completed",0)==5,"numeric receipt count");
            publish(scene("wrong",400,5,read("r"),
                    obj("id","missing","op","assert.total","fields",arr("r.xyz.0","r.count"),"expected",10),
                    write("never")));
            JsonObject wrong=result(engine,"wrong","FINISHED","FAIL");
            JsonObject difference=wrong.getAsJsonObject("firstDifference");
            check(num(difference,"actual",-1)==9 && num(difference,"expected",-1)==10 &&
                    difference.get("xyz").equals(arr(8,80,8)) && difference.getAsJsonArray("operands").size()==2 &&
                    num(wrong,"assertions",0)==1 && num(wrong,"completed",0)==1,"sum evidence and failed stop");
            publish(scene("unloaded",400,5,read("unloaded")));
            JsonObject blocked=result(engine,"unloaded","FINISHED","BLOCKED");
            check(blocked.getAsJsonObject("firstDifference").has("evidence"),"failure evidence");
            int before=actions.get();
            publish(scene("mid",400,5,write("mid"),write("never")));
            JsonObject cancelled=result(engine,"mid","CANCELLED","BLOCKED");
            check(num(cancelled,"completed",0)==1 && actions.get()==before+1,"in-flight receipt retained");
            publish(scene("timeout",15,5,read("hold"),write("after")));
            result(engine,"timeout","TIMED_OUT","BLOCKED");
            publish(scene("wall",400,1,read("hold"),write("after")));
            Path summary=dir("wall").resolve("summary.json");
            await(()->Files.isRegularFile(summary),()->{},5500,"wall watchdog without ticks");
            check("TIMED_OUT".equals(str(json(summary),"state","")),"wall timeout");
            publish(scene("after",400,5,read("read")));
            result(engine,"after","FINISHED","OBSERVED");
            check(actions.get()==before+2 && !engine.faulted() && errors.isEmpty(),"no actions after cancel or timeout");
        }
        // Simulate process loss with a durable intent but no game receipt and an incomplete last record.
        Path torn=Files.createDirectory(dir("torn"));
        JsonObject unfinished=scene("torn",400,5,write("pending"));
        QueueFiles.json(torn.resolve("scenario.json"),unfinished);
        byte[] journal=utf("{\"seq\":1,\"type\":\"INTENT\"}\n{\"seq\":2");
        Files.write(torn.resolve("events.jsonl"),journal);
        publish(unfinished);
        Files.delete(base.resolve("status.json"));
        int before=actions.get();
        try (Engine engine=start()) {
            result(engine,"torn","INDETERMINATE","BLOCKED");
            await(()->!Files.exists(base.resolve("inbox/verify.torn.ready")),()->engine.tick(++tick,probe),2000,"crash replay");
            check(actions.get()==before && Arrays.equals(Files.readAllBytes(torn.resolve("events.jsonl")),journal),
                    "torn log preserved and no replay");
            // Refuse the next journal write with a directory occupying the events filename.
            Path io=publish(scene("disk",400,5,read("hold"),write("mustNotRun")));
            Path log=io.resolve("events.jsonl");
            await(()->Files.exists(io.resolve("progress.json")),()->{},3000,"journal ready");
            Thread.sleep(120);
            Files.move(log,io.resolve("events.bak"));
            Files.createDirectory(log);
            Files.createFile(base.resolve("cancel/verify.disk.cancel"));
            await(engine::faulted,()->engine.tick(++tick,probe),3000,"closed evidence channel");
            check(errors.size()==1 && actions.get()==before && !Files.exists(io.resolve("summary.json")),"IO safety");
        }
    }

    private static void clocks() {
        bad("INVALID_ARGUMENT", () -> new TickTrace(1,0));
        bad("INVALID_ARGUMENT", () -> new TickTrace(1202,0));
        bad("INVALID_ARGUMENT", () -> new TickTrace(2,60001));
        TickTrace trace = new TickTrace(3,0);
        bad("INCOMPLETE_SERIES", trace::result);
        check(!trace.add(50,Integer.MAX_VALUE,100,-10),"first sample");
        check(!trace.add(51,Integer.MIN_VALUE,101,50000000L),"counter wrap");
        check(trace.add(52,Integer.MIN_VALUE+1,102,140000000L),"third sample");
        JsonObject r = trace.result();
        check(num(r,"discontinuities",-1)==0 && num(r,"elapsedNs",0)==140000010
                && num(r,"maxGapNs",0)==90000000 && r.getAsJsonArray("samples").size()==3
                && "COMPLETE".equals(str(r,"stopReason","")), "trace summary");
        bad("OBSERVATION_GAP",()->trace.add(53,0,0,0));
        TickTrace gap = new TickTrace(1201,150);
        gap.add(1,9,10,0);
        bad("OBSERVATION_GAP",()->gap.add(3,10,11,1));
        bad("INVALID_OBSERVATION",()->gap.add(2,10,11,-1));
        check(!gap.add(2,10,10,149999999L),"below threshold");
        check(gap.add(3,12,11,299999999L),"inclusive threshold");
        r = gap.result();
        check("GAP".equals(str(r,"stopReason","")) && num(r,"count",0)==3
                && num(r,"discontinuities",0)==2, "stalled world and skipped server counter");
    }

    public static void main(String[] args) throws Exception {
        base=Paths.get(args[0]);
        contracts(base.resolve("vectors.json"),Paths.get(args[1]));
        observations();
        clocks();
        engine();
        System.out.println("Core assertions: "+checks+" PASS (offline, Java 8 API, only Gson)");
    }
}
