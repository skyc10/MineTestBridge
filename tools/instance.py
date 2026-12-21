"""Local-only supervisor. Operator CLI, deliberately not an MCP command executor."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import stat
import statistics
import subprocess
import sys
import time
import uuid
import zipfile

from memory_plan import heap_mib
import launch_checks

WORLD = "MTB_Test"
FORGE = "forge-1.7.10-10.13.4.1614-1.7.10-universal.jar"
MC = "minecraft_server.1.7.10.jar"
PIN = "72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f"
LIMITS = {"ticks": 72000, "seconds": 3600, "maxBlocks": 4194304, "maxChunks": 256}
BASE = Path(__file__).resolve().parents[1]
ITEMS = """stone dirt grass glass furnace cobblestone brick_block gold_block iron_block diamond_block emerald_block
glowstone lapis_block planks quartz_block redstone_block stained_glass stained_hardened_clay
stonebrick wool chest apple stick iron_ingot gold_ingot diamond iron_pickaxe wooden_pickaxe
diamond_pickaxe stone_pickaxe redstone torch log sand gravel coal iron_axe ladder""".split()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    if not isinstance(data, str):
        data = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_text(data, encoding="utf-8", newline="\n")


def safe(path: Path):
    info = path.lstat()
    require(not path.is_symlink() and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.absolute() == path.resolve(), f"Indirect path {path.name}")
    return path


def instance(path):
    root = safe(Path(path).absolute())
    identity = safe(root / ".mtb-isolated").read_text(encoding="ascii").strip()
    require(str(uuid.UUID(identity)) == identity, "Not an MTB private instance")
    require(safe(safe(root/WORLD)/".mtb-isolated").read_text(encoding="ascii").strip() == identity,
            "Test world identity mismatch")
    config = json.loads(safe(safe(root/"mtb")/"policy.json").read_bytes())
    require(config["instance"] == identity and config["profile"] in ("forge", "gtnh"), "Invalid policy")
    return root, config


def settings(root, policy):
    props = {}
    for raw in safe(root/"server.properties").read_text(encoding="latin-1").splitlines():
        if not raw or raw.startswith(("#","!")):
            continue
        key, sep, val = raw.partition("=")
        require(sep and re.fullmatch(r"[a-zA-Z0-9._-]+",key) and key not in props and "\\" not in val,
                "Invalid or duplicate server property")
        props[key] = val
    for key, expected in {"server-ip":"127.0.0.1", "level-name":WORLD, "server-port":str(policy["port"]),
                          "enable-rcon":"false","enable-query":"false","white-list":"true"}.items():
        require(props.get(key) == expected, f"Unsafe server property {key}")
    require(type(policy["port"]) is int and 1024 <= policy["port"] <= 65535, "Invalid port")
    if props.get("online-mode") == "false":
        roster = json.loads(safe(root/"whitelist.json").read_bytes())
        users = [a["id"] for a in policy["actors"] if "real_client" in a["kinds"]]
        require(sorted(users) in (["viewer"], ["viewer","viewer2"]), "Unexpected test identity")
        for name in users:
            data = hashlib.md5(("OfflinePlayer:"+name).encode(),usedforsecurity=False).digest()
            expected = {"name": name, "uuid": str(uuid.UUID(bytes=data,version=3))}
            require(len(roster) == len(users) and expected in roster, "Unexpected test whitelist")
    require(re.search(r"(?m)^eula=true$", safe(root/"eula.txt").read_text(encoding="latin-1")),
            "The operator must accept the Minecraft EULA first")
    return props


def unpack(archive, dest, mode):
    require(sha(archive) == PIN, "Expected the original GTNH 2.9.3 Java 17-26 dedicated ZIP")
    with zipfile.ZipFile(archive) as pack:
        for entry in pack.infolist():
            name = entry.filename
            if entry.is_dir() or (mode == "forge" and name not in (FORGE,MC) and not name.startswith("libraries/")):
                continue
            p = PurePosixPath(name)
            require(p.parts and not p.is_absolute() and ".." not in p.parts and ":" not in name
                    and "\\" not in name and name != "level.dat", "Invalid archive")
            pack.extract(entry,dest)


def copy_tree(src, dst):
    for p in [safe(src), *src.rglob("*")]:
        safe(p)
    shutil.copytree(src,dst)


def init(args):
    require(args.eula_accepted,"Operator acceptance required, see https://aka.ms/MinecraftEULA")
    industry = getattr(args, "industry_fixtures", False)
    require(not industry or (args.profile in ("forge","gtnh") and args.allow_writes and not args.restore),
            "Industry fixtures require a fresh writable Forge or GTNH instance")
    require(1024 <= args.port <= 65535, "Choose an unprivileged loopback port")
    target = args.instance.absolute()
    require(not target.exists() and not target.is_symlink() and target.resolve() == target,
            "Choose a new, empty, unlinked destination")
    target.mkdir(mode=0o700,parents=True)
    unpack(args.pack, target, args.profile)
    for d in ["mods","mtb","tmp","home","supervisor"]:
        (target/d).mkdir(mode=0o700, exist_ok=True)
    for file in ("ops.json","whitelist.json","banned-players.json","banned-ips.json","usercache.json"):
        if not (target/file).exists():
            write(target/file,[])
    identity = str(uuid.uuid4())
    config = {"instance":identity, "port":args.port, "profile":args.profile,"writes":args.allow_writes,
              "bounds":{"min":[-2048,5,-2048],"max":[2047,245,2047]}, "limits":LIMITS,
              "writable":["minecraft:"+key for key in ITEMS] + (["minecraft:hopper"] if industry else []),
              "packSha256":PIN,
              "actors":[{"id":key,"kinds":["server_actor","fake_player"],"write":key!="observer"}
                        for key in ["alice","bob","observer"]] +
                       [{"id":name,"kinds":["real_client"],"write":True}
                        for name in (["viewer","viewer2"] if args.clients == 2 else ["viewer"])]}
    if args.restore:
        snapshot = safe(args.restore.absolute())
        manifest = json.loads(safe(snapshot/"manifest.json").read_bytes())
        require(manifest["kind"] == "mtb-cold-snapshot-v1" and manifest["profile"] == args.profile,
                "Snapshot format or profile mismatch")
        require(tree_hashes(snapshot/WORLD) == manifest["files"],"Snapshot contents changed")
        copy_tree(snapshot/WORLD,target/WORLD)
        config["snapshot"] = sha(snapshot/"manifest.json")
    else:
        (target/WORLD).mkdir()
    write(target/".mtb-isolated",identity+"\n")
    write(target/WORLD/".mtb-isolated",identity+"\n")
    write(target/"mtb/policy.json",config)
    write(target/"eula.txt","eula=true\n")
    properties = {"server-ip":"127.0.0.1", "server-port":args.port,"level-name":WORLD,
                  "level-type":"FLAT","level-seed":74321242,"generate-structures":"false",
                  "white-list":"true","online-mode":"true","enable-query":"false","enable-rcon":"false",
                  "spawn-protection":0,"view-distance":4,"spawn-npcs":"false","spawn-animals":"false",
                  "spawn-monsters":"false","snooper-enabled":"false","allow-flight":"true",
                  "pvp":"false","max-players":4, "difficulty":0,"gamemode":0,"enable-command-block":"false",
                  "motd":"MTB isolated local tests"}
    write(target/"server.properties","".join(f"{key}={value}\n" for key,value in properties.items()))
    if args.jar:
        deploy(target,args.jar)
    print(json.dumps({"instance":str(target),"id":identity,"profile":args.profile,"port":args.port,
                      "world":WORLD,"writes":args.allow_writes}))


@contextlib.contextmanager
def lock(root):
    guard = safe(root/"supervisor")/"owner.lock"
    with guard.open("xb") as f:
        f.write(str(os.getpid()).encode())
        f.flush()
    try:
        yield
    finally:
        guard.unlink(missing_ok=True)


def deploy(root, files):
    root, _ = instance(root)
    with lock(root):
        mods = safe(root/"mods")
        for jar in files:
            require(jar.is_file() and jar.suffix == ".jar" and zipfile.is_zipfile(jar), "Expected an installable JAR")
            dest = mods / jar.name
            if dest.exists():
                safe(dest)
                if sha(dest) == sha(jar):
                    continue
                require(jar.name.startswith(("MineTestBridge-", "mtb_")),f"Refusing to overwrite {dest.name}")
            tmp = mods / (".mtb-"+uuid.uuid4().hex)
            shutil.copyfile(jar,tmp)
            require(sha(tmp) == sha(jar),"Copy verification failed")
            tmp.replace(dest)


def tree_hashes(path):
    safe(path)
    files = {}
    for p in sorted(path.rglob("*")):
        if safe(p).is_file():
            files[p.relative_to(path).as_posix()] = sha(p)
    return files


def snapshot(args):
    root, policy = instance(args.instance)
    out = args.output.absolute()
    require(root not in out.resolve().parents and out.resolve() == out and not out.exists(),
            "Snapshot needs a fresh destination outside the instance")
    with lock(root):
        previous = json.loads(safe(root/"supervisor/last-stop.json").read_bytes())
        require(previous["clean"] and previous["instance"] == policy["instance"],"Require clean stop")
        source = safe(root / WORLD)
        require((source/"level.dat").is_file(),"No saved world")
        out.mkdir(mode=0o700,parents=True)
        copy_tree(source,out/WORLD)
        manifest = tree_hashes(source)
        require(manifest == tree_hashes(out/WORLD),"World changed during snapshot")
        write(out/"manifest.json",{"kind":"mtb-cold-snapshot-v1","instance":policy["instance"],
                                    "profile":policy["profile"],"files":manifest,
                                    "lastStop":previous,"mods":tree_hashes(root/"mods")})
    print(json.dumps({"snapshot":str(out),"files":len(manifest),"sha256":sha(out/"manifest.json")}))


# SHA-256 of the sorted path -> SHA-256 map inside the official pack's mods/.
GT_TIME_MODS = "dc5c0c3b899f8aff68e6a0ce7599b215f2c80f31833572c9fec1843075f55b4a"


def check_scheduler_mods(root, experiment):
    from build import VERSION
    expected = {f"MineTestBridge-{VERSION}.jar", f"mtb_time-{VERSION}.jar"}
    if experiment:
        expected.add(f"mtb_gt-{VERSION}.jar")
    mods = safe(root/"mods")
    entries = {safe(p).name:p for p in mods.iterdir()}
    require(expected <= entries.keys() and all(p.is_file() for p in entries.values()),
            "Expected the dedicated main and scheduler JARs, no subdirectories")
    if experiment:
        stock = {k:sha(v) for k,v in entries.items() if k not in expected}
        data = json.dumps(stock, sort_keys=True, separators=(",",":")).encode()
        require(hashlib.sha256(data).hexdigest()==GT_TIME_MODS,
                "Experimental GT time requires the unmodified GTNH 2.9.3 server mod set")
    else:
        require(entries.keys()==expected, "Time control requires just the matching main and time JARs")


def serve(args):
    root, policy = instance(args.instance)
    settings(root,policy)
    throughput = getattr(args, "blueprint_throughput", False)
    if throughput:
        require(not args.disabled and not args.probe, "Blueprint throughput requires an active non-probe server")
    if args.writes:
        require(policy["writes"] and not args.disabled, "Writes require both initialization and startup opt-in")
    gtnh = policy["profile"] == "gtnh"
    if args.probe:
        require(not gtnh and not args.writes and not args.gt_fixtures,
                "Idle probes use a stopped, dedicated Forge instance without writes")
        require(not (root/"mtb/status.json").exists(), "Use a fresh isolated copy for the probe")
        has_mod = list((root/"mods").glob("MineTestBridge-*.jar"))
        require(len(has_mod) == (0 if args.probe=="uninstalled" else 1),"Check the probe's module selection")
        require(not args.disabled, "Choose disabled via --probe disabled")
        args.disabled = args.probe in ("disabled","uninstalled")
    java = shutil.which(str(args.java))
    require(java, "Java not found")
    launcher = "lwjgl3ify-forgePatches.jar" if gtnh else FORGE
    safe(root/launcher)
    if gtnh:
        safe(root/"java9args.txt")
    maximum = heap_mib(policy["profile"], "server", getattr(args, "server_heap_mib", None))
    jvm = [java,"-Xms256m",f"-Xmx{maximum}m","-XX:ActiveProcessorCount=4",
           "-Duser.language=en","-Dfile.encoding=UTF-8","-Dlog4j2.formatMsgNoLookups=true",
           f"-Duser.home={root/'home'}",f"-Djava.io.tmpdir={root/'tmp'}",
           "-Dfml.readTimeout=180","-Dmtb.instance="+(str(uuid.uuid4()) if args.probe=="refused" else policy["instance"])]
    if not args.disabled:
        jvm.append("-Dmtb.enabled=true")
    if args.writes:
        jvm.append("-Dmtb.writes=true")
    if throughput:
        jvm.append("-Dmtb.blueprint.throughput=true")
    experiment = getattr(args, "gt_time_experiment", False)
    timed = getattr(args, "time_control", False)
    require(not experiment or timed and gtnh, "GT experiment requires --time-control on GTNH")
    if timed:
        require(gtnh == experiment and args.writes and not args.disabled and not args.probe and not throughput
                and settings(root, policy).get("online-mode") == "true"
                and json.loads(safe(root/"whitelist.json").read_bytes()) == [],
                "Time control requires an unpaired writable dedicated server and GTNH needs --gt-time-experiment")
        check_scheduler_mods(root, experiment)
        jvm.append("-Dmtb.time.control=true")
        if experiment:
            jvm.append("-Dmtb.time.gtnh=true")
    if args.gt_fixtures:
        require(gtnh and args.writes,"GT fixtures require GTNH and write opt-in")
        jvm.append("-Dmtb.gt.fixture=true")
    if getattr(args, "allow_disconnect", False):
        require(args.writes and not args.disabled and not args.probe and
                [a["id"] for a in policy["actors"] if "real_client" in a["kinds"]] == ["viewer"] and
                settings(root, policy).get("online-mode") == "false",
                "Controlled disconnect requires one paired, private, writable viewer")
        jvm.append("-Dmtb.client.allowDisconnect=true")
    if gtnh:
        jvm.append("@java9args.txt")
    jvm += ["-jar", launcher,"nogui"]
    launch_id = str(getattr(args, "launch_id", None) or uuid.uuid4())
    with lock(root):
        control = root/"supervisor"
        def notify(data):
            print(json.dumps({"portCheck": data, "serverStarted": False}), flush=True)
        # A lab job has already waited before launching us. Check again under the instance lock,
        # without reserving or reusing the port. Never retry a JVM that may have touched the world.
        wait = getattr(args, "port_wait", launch_checks.DEFAULT_PORT_WAIT)
        check = launch_checks.port_check(policy["port"], wait, notify)
        notify(check)
        stamp = str(time.time_ns())
        log = control/(stamp+".log")
        (control/"last-stop.json").unlink(missing_ok=True)
        (control/"stop").unlink(missing_ok=True)
        with log.open("xb") as f:
            process = subprocess.Popen(jvm,cwd=root,stdin=subprocess.PIPE,stdout=f,stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            meta = {"pid":process.pid,"log":log.name,"instance":policy["instance"],"startMs":int(time.time()*1000),
                    "serverHeapMiB":maximum, "launchId":launch_id, "supervisorPid":os.getpid(), "portCheck":check,
                    "blueprintThroughput":throughput, "timeControl":timed, "gtTimeExperiment":experiment}
            requested,deadline = False,None
            try:
                # A failed receipt or broken output pipe must not orphan the JVM.
                write(control/"process.json",meta)
                print(json.dumps(meta),flush=True)
                if args.probe:
                    idle_probe(root,policy,log,process,args.probe,args.probe_samples)
                    (control/"stop").touch()
                while process.poll() is None:
                    if (control/"stop").is_file() and not requested:
                        process.stdin.write(b"save-all\nstop\n")
                        process.stdin.flush()
                        requested = True
                        deadline = time.monotonic()+180
                    if deadline and time.monotonic()>deadline:
                        raise TimeoutError("Normal server stop timed out")
                    time.sleep(.25)
            finally:
                if process.poll() is None:
                    try:
                        process.stdin.write(b"stop\n")
                        process.stdin.flush()
                        process.wait(120)
                    except (OSError,subprocess.TimeoutExpired):
                        process.terminate()
                        process.wait(30)
                process.stdin.close()
                text = log.read_bytes().decode("utf-8","replace")
                clean = requested and process.returncode == 0 and "Stopping server" in text and "Saving chunks" in text
                meta.update(clean=clean,exitCode=process.returncode,stopMs=int(time.time()*1000))
                write(control/"last-stop.json",meta)
                (control/"process.json").unlink(missing_ok=True)
                print(json.dumps(meta),flush=True)
        if not clean:
            raise SystemExit(1)


def idle_probe(root,policy,log,process,mode,count):
    """Same read-only Forge console query in every arm. One rolling 100-tick mean per sample."""
    start = time.monotonic()
    pattern = re.compile(r"Overall\s*:\s*Mean tick time:\s*([0-9.]+) ms\. Mean TPS:\s*([0-9.]+)")
    marker = {"uninstalled":"Done (","disabled":"MTB_DISABLED","active":"MTB_READY","refused":"MTB_REFUSED"}[mode]
    samples = []
    def output():
        return log.read_bytes().decode("utf-8","replace")
    while marker not in output() or "Done (" not in output():
        require(process.poll() is None and time.monotonic()-start<180,"Server startup failed or timed out")
        time.sleep(.2)
    elapsed = time.monotonic()-start
    for i in range(count):
        time.sleep(8 if i==0 else 5.25)
        process.stdin.write(b"forge tps\n")
        process.stdin.flush()
        deadline = time.monotonic()+10
        while len(rows:=pattern.findall(output())) <= i:
            require(time.monotonic()<deadline and process.poll() is None,"No Forge idle timing receipt")
            time.sleep(.1)
        samples.append({"meanMspt":float(rows[i][0]),"tps":float(rows[i][1])})
    status=root/"mtb/status.json"
    if mode=="active":
        state=json.loads(safe(status).read_bytes())
        require(state["instance"]==policy["instance"] and not state["writes"] and state["state"]=="READY",
                "Unexpected active state")
        require(not any((root/"mtb/runs").iterdir()),"Unexpected task during idle probe")
    else:
        require(not status.exists() and not (root/"mtb/runs").exists() and "MTB_READY" not in output(),
                "The local bridge was not disabled")
    if mode=="uninstalled":
        require("MTB_DISABLED" not in output() and "MTB_REFUSED" not in output(),"Unexpected module present")
    times=sorted(row["meanMspt"] for row in samples)
    out={"profile":policy["profile"],"kind":mode,"windowTicks":100,"count":count,"samples":samples,
         "startupSeconds":elapsed,"source":"Forge 1614 forge tps overall means",
         "medianMeanMspt":statistics.median(times),"p95MeanMspt":times[math.ceil(.95*count)-1],
         "ready":mode=="active","runDirectories":0,"snapshot":policy.get("snapshot"),
         "mods":tree_hashes(root/"mods"),"protocol":"1.0"}
    write(root/"supervisor/idle.json",out)
    print(json.dumps(out),flush=True)


def stop(args):
    root, _ = instance(args.instance)
    control = safe(root/"supervisor")
    require((control/"process.json").is_file() and (control/"owner.lock").is_file(),"No active MTB supervisor")
    (control/"stop").touch(exist_ok=True)
    deadline = time.monotonic()+args.timeout
    while (control/"owner.lock").exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Stop pending")
        time.sleep(.25)
    result = json.loads((control/"last-stop.json").read_bytes())
    print(json.dumps(result))
    require(result["clean"], "Server did not stop cleanly")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="op",required=True)
    def command(name):
        p = commands.add_parser(name)
        p.add_argument("instance",type=Path)
        return p
    p = command("init")
    p.add_argument("--pack",type=Path,required=True)
    p.add_argument("--profile",choices=["forge","gtnh"],default="forge")
    p.add_argument("--eula-accepted",action="store_true",help="Only after you accept https://aka.ms/MinecraftEULA")
    p.add_argument("--allow-writes",action="store_true")
    p.add_argument("--industry-fixtures",action="store_true",
                   help="Allow minecraft:hopper in a new writable Forge or GTNH test instance")
    p.add_argument("--clients",choices=[1,2],type=int,default=1,
                   help="Private real_client identity count, pair the roster before first boot")
    p.add_argument("--port",default=25741,type=int)
    p.add_argument("--jar",type=Path,action="append")
    p.add_argument("--restore",type=Path)
    p = command("serve")
    p.add_argument("--java",required=True)
    launch_checks.port_option(p)
    p.add_argument("--launch-id", type=uuid.UUID, help=argparse.SUPPRESS)
    p.add_argument("--blueprint-throughput", action="store_true",
                   help="Allow larger native blueprint work slices on a quiet server without connected players")
    p.add_argument("--server-heap-mib",type=int,help="Server maximum heap in MiB")
    p.add_argument("--writes",action="store_true")
    p.add_argument("--disabled",action="store_true")
    p.add_argument("--probe",choices=["disabled","active","uninstalled","refused"],
                   help="Measure the same bounded Forge TPS query, verify bridge isolation and stop")
    p.add_argument("--probe-samples",type=int,choices=range(1,25),default=6)
    p.add_argument("--time-control",action="store_true",help="Opt into bounded full ticks on an unpaired Forge server")
    p.add_argument("--gt-time-experiment",action="store_true",help="Allow experimental controlled ticks on stock GTNH")
    p.add_argument("--gt-fixtures",action="store_true")
    p.add_argument("--allow-disconnect",action="store_true",help="Opt into the isolated viewer disconnect fault")
    command("stop").add_argument("--timeout",type=float,default=200)
    command("snapshot").add_argument("output",type=Path)
    command("deploy").add_argument("jar",type=Path,nargs="+")
    args = parser.parse_args()
    if args.op == "deploy":
        deploy(args.instance,args.jar)
    else:
        try:
            {"init":init,"serve":serve,"stop":stop,"snapshot":snapshot}[args.op](args)
        except launch_checks.Blocked as exc:
            print(json.dumps({exc.check: exc.receipt, "blocked": exc.code, "serverStarted": False,
                              "error": str(exc)}), flush=True)
            raise SystemExit(launch_checks.PORT_EXITS[exc.code]) from None


if __name__ == "__main__":
    main()
