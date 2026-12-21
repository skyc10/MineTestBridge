"""Operator-only lifecycle for one isolated server and up to two loopback clients."""
from __future__ import annotations

import argparse
import copy
import contextlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import threading
import time
import uuid

from instance import BASE, WORLD, instance, safe, require, settings, sha
from build import MODS, VERSION
import launch_checks
import memory_plan

sys.path.insert(0, str(BASE / "sdk-python"))
sys.path.insert(0, str(BASE / "tests/client"))
import pair
from mtb import Bridge, BridgeError, loads, validate
from mtb.protocol import ASSERTIONS, valid_id


def report(**info):
    print(json.dumps(info, ensure_ascii=False), flush=True)


class PhaseClock:
    """Disjoint intervals inside the lab process, including interrupted attempts and cleanup."""
    def __init__(self, record):
        self.started = self.last = time.monotonic_ns()
        self.phase = "preflight"
        self.totals = record["phaseMs"] = {}

    def switch(self, phase):
        now = time.monotonic_ns()
        # Round relative boundaries once so totals add up even after hundreds of short calls.
        elapsed = (now - self.started) // 1_000_000 - (self.last - self.started) // 1_000_000
        self.totals[self.phase] = self.totals.get(self.phase, 0) + elapsed
        self.last = now
        self.phase = phase


def memory(jobs, server, record, done):
    """Measure only our children. RSS includes shared pages and is not additive."""
    data = record.setdefault("memory", {"unit":"KiB","samples":0,"maxRss":{}})
    while not done.is_set():
        try:
            pids = {k:p.pid for k,p in list(jobs.items()) if k != "server" and p.poll() is None}
            process = read(server/"supervisor/process.json")
            if own_jvm(process, jobs["server"], record):
                pids["server"] = process["pid"]
            for name,pid in pids.items():
                for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                    if line.startswith("VmRSS:"):
                        peak = data["maxRss"].get(name,0)
                        data["maxRss"][name] = max(peak,int(line.split()[1]))
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    free = int(line.split()[1])
                    data["minAvailable"] = min(free,data.get("minAvailable",free))
                    data["samples"] += 1
        except (OSError,ValueError,RuntimeError):
            pass
        done.wait(1)


def read(path):
    try:
        return json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError):
        return {}


def artifacts(root):
    """Keep local MTB binaries separate from the pack. Preserve name and exact bytes."""
    mods = safe(root.absolute() / "mods")
    prefixes = tuple(name + "-" for name, _ in MODS.values())
    return {p.name: sha(safe(p)) for p in sorted(mods.glob("*.jar"))
            if p.name.startswith(prefixes)}


def deployment_pin(folder, installed):
    """Reject missing or mixed MTB components before occupying a JVM. External SPI mods are independent."""
    manifest = folder / "RELEASE.json"
    pin = {"expectedVersion": VERSION, "release": manifest.exists() or manifest.is_symlink()}
    wanted = {f"{name}-{VERSION}.jar" for name, _ in MODS.values()}
    main = f"MineTestBridge-{VERSION}.jar"
    if main not in installed or not installed.keys() <= wanted:
        raise launch_checks.Blocked("jarPreflight", pin, "MTB_JAR_SET",
                                    "Install one matching main JAR and only matching MTB components")
    if pin["release"]:
        try:
            require(safe(manifest).stat().st_size <= 16 * 1024 * 1024, "Oversized manifest")
            data = loads(manifest.read_bytes())
            require(data["project"] == "MineTestBridge" and data["version"] == VERSION
                    and data["protocol"] == "1.0" and re.fullmatch("[0-9a-f]{40}", data["sourceCommit"]),
                    "Wrong release identity")
            expected = {name: data["artifacts"]["dist/" + name] for name in wanted}
            require(all(re.fullmatch("[a-f0-9]{64}", digest) for digest in expected.values()),
                    "Invalid artifact digest")
            pin["sourceCommit"] = data["sourceCommit"]
        except (OSError, KeyError, ValueError, TypeError, BridgeError):
            raise launch_checks.Blocked("jarPreflight", pin, "MTB_RELEASE_INVALID",
                                        "Check the extracted RELEASE.json and outer package") from None
        if any(value != expected[name] for name, value in installed.items()):
            raise launch_checks.Blocked("jarPreflight", pin, "MTB_JAR_MISMATCH",
                                        "Installed MTB components differ from RELEASE.json")
    return {**pin, "status": "READY"}


def verify_live_build(record, status):
    pin, build = record["jarPreflight"], status["build"]
    require(build.get("version") == pin["expectedVersion"]
            and status.get("jarSha256") == record["artifacts"][f"MineTestBridge-{VERSION}.jar"],
            "Live server is using a different MTB JAR")
    if pin["release"]:
        require(build.get("sourceCommit") == pin["sourceCommit"] and build.get("sourceDirty") is False,
                "Live build differs from the clean release")


def verify_pairing(server, clients):
    if not clients:
        return
    expected = {name: digest for name, digest in server.items()
                if name.startswith(("mtb_client-", "mtb_gtclient-", "mtb_biotech-", "mtb_qz-"))}
    for prefix in ("mtb_client-", "mtb_gtclient-", "mtb_biotech-", "mtb_qz-"):
        count = sum(name.startswith(prefix) for name in expected)
        require(count == 1 if prefix == "mtb_client-" else count <= 1,
                "Check paired JAR count for " + prefix)
    for actor, installed in clients.items():
        require(installed == expected, "MTB client/server JAR mismatch for " + actor)


def until(timeout, processes, test, what):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for name, child in processes.items():
            status = child.poll()
            if status is not None:
                raise RuntimeError(f"{name} exited with code {status} before {what}")
        value = test()
        if value:
            return value
        time.sleep(.5)
    raise TimeoutError(what)


def ready(server, identity, previous):
    state = read(server / "mtb/status.json")
    return state if (state.get("state") == "READY" and state.get("instance") == identity
                     and state.get("worldSession") != previous
                     and abs(time.time() * 1000 - state.get("heartbeatMs", 0)) < 10000) else None


def load_case(value, run_id):
    path, *args = value.split(",")
    require(len(args) <= 2, "Use FILE[,VERDICT[,CODE]]")
    body = loads(Path(path).read_bytes())
    body["runId"] = run_id
    validate(body)
    return body, args[0] if args else "PASS", args[1] if len(args) > 1 else None


def submit(bridge, session, entry):
    case, expected, code = entry
    case["worldSession"] = session
    receipt = bridge.run(case)
    task = receipt["taskId"]
    require(not receipt["duplicate"], f"{task} already existed, choose a fresh run ID")
    try:
        result = bridge.wait(task, timeout=case["limits"]["seconds"] + 30)
    except (BridgeError, KeyboardInterrupt):
        bridge.cancel(task)
        raise
    require(result["sha256"] == receipt["sha256"] and result["worldSession"] == session, "Evidence mismatch")
    row = {k: result[k] for k in ("taskId", "worldSession", "sha256", "state", "verdict", "assertions",
                                    "elapsedMs", "firstDifference")}
    row["expected"] = expected
    row["matched"] = (row["verdict"] == expected and row["state"] == "FINISHED"
                      and (not code or (row["firstDifference"] or {}).get("code") == code))
    if expected in ("PASS", "OBSERVED"):
        assertions = [step["id"] for step in case["steps"] if step["op"] in ASSERTIONS]
        row["matched"] &= (bool(assertions) == (expected == "PASS") and row["assertions"] == len(assertions)
                           and row["firstDifference"] is None
                           and set(result["results"]) == {step["id"] for step in case["steps"]}
                           and all(result["results"][key].get("passed") is True for key in assertions))
    for step in case["steps"]:
        if step["op"] == "client.capture" and step["id"] in result["results"]:
            image = bridge.image(task, step["id"])
            row.setdefault("images", {})[step["id"]] = image.metadata["sha256"]
    report(**row)
    return row, result


def launch_client(args, log):
    game, target, command, env = pair.launch_spec(args)
    if target == "linux":
        require(sys.platform.startswith("linux") and platform.machine() == "x86_64" and os.geteuid() != 0,
                "Use an unprivileged x86_64 Linux account")
        pair.local_display(env)
        if args.vglrun:
            command = [str(args.vglrun.resolve(strict=True)), "-d", "egl0", "-c", "proxy", *command]
    else:
        require(os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64") and not args.vglrun,
                "Use a native x86_64 Windows client")
    return subprocess.Popen(command, cwd=game, env=env, stdin=subprocess.DEVNULL, stdout=log,
                            stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def stop_client(child, grace):
    try:
        child.wait(timeout=grace)
        return False
    except subprocess.TimeoutExpired:
        child.terminate()
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=15)
        return True


def connect(args, actor, job, jobs, out, server_log, record, *, log_prefix=None):
    """Retry only a failed FML handshake before joining, never any scenario action."""
    with server_log.open("rb") as feed:
        feed.seek(0,2)
        for attempt in range(1,args.login_attempts+1):
            file = out/((log_prefix or job) + ("" if attempt == 1 else f"-{attempt}") + ".log")
            with file.open("xb") as log:
                jobs[job] = launch_client(args,log)
                joined = (actor+" joined the game").encode()
                with file.open("rb") as src:
                    suffix = b""
                    def check_login():
                        nonlocal suffix
                        chunk = suffix+feed.read()
                        suffix = chunk[-128:]
                        if joined in chunk:
                            return "joined"
                        if b"playClientBlock" in src.read():
                            return "handshake"
                    event = until(args.timeout,jobs,check_login,actor+" login")
                if event == "joined":
                    record.setdefault("clientLogin",{})[actor] = {"ms":int(time.time()*1000),"attempt":attempt}
                    report(login=actor,attempt=attempt)
                    time.sleep(2)
                    return
                stop_client(jobs.pop(job),3)
                report(actor=actor,code="FML_HANDSHAKE_FAILED",attempt=attempt)
        raise RuntimeError(f"{actor} did not complete the Forge handshake")


def reconnect_cases(profile, run_id):
    """Run one chest transfer round trip, disconnect in idle state, then only re-read the chest."""
    sequence = ["chest", "disconnect", "rejoin"]
    if profile == "gtnh":
        sequence = ["empty-hand", "chest", "disconnect", "return-empty", "rejoin"]
    for case in sequence:
        template = "empty-hand" if case == "return-empty" else case
        entry = load_case(str(BASE / "scenarios/client" / (template + ".json")), run_id)
        if case == "return-empty":
            entry[0]["requestId"] = case
            validate(entry[0])
        yield entry


def connection(receipt):
    require(receipt.get("actor") == "viewer" and receipt.get("uuid") == str(pair.USER),
            "Expected the isolated viewer identity")
    key = receipt.get("connectionId")
    require(isinstance(key, str) and str(uuid.UUID(key)) == key, "Missing connection ID")
    return key


def reconnect(args, bridge, record, jobs, out, server_log, result, original):
    """Do not restart the client on a lost receipt, an abrupt exit or an unconfirmed disconnect."""
    drop = result["results"]["drop"]
    ack = drop["server"]
    require(result["worldSession"] == record["worldSession"] and
            connection(result["results"]["online"]["server"]) == connection(ack) == original,
            "The original viewer connection changed")
    require(drop["source"] == "network_client" and drop["client"].get("authorized") is True
            and drop["client"].get("idle") is True and ack.get("confirmed") is True
            and ack.get("disconnected") is True and ack.get("channelClosed") is True
            and type(ack.get("onlineCount")) is int and ack["onlineCount"] == 0
            and type(ack.get("requestedTick")) is type(ack.get("tick")) is int
            and 0 <= ack["requestedTick"] < ack["tick"], "No confirmed single-client disconnect")
    event = record["reconnect"] = {"actor":"viewer", "before":original}
    event["clientExit"] = jobs["client"].wait(timeout=90)
    event["exitedMs"] = int(time.time() * 1000)
    require(event["clientExit"] == 0, "Original client did not exit normally")
    del jobs["client"]
    def idle():
        status = bridge.status()
        require(status["worldSession"] == record["worldSession"] and
                status["instance"] == record["instance"], "World changed during reconnect")
        return status["ready"] and status["state"] == "READY" and not status.get("currentTask")
    until(30, jobs, idle, "same running server ready for reconnect")
    event["artifacts"] = artifacts(args.game)
    require(event["artifacts"] == record["clientArtifacts"]["viewer"], "Client JAR changed during reconnect")
    event["startedMs"] = int(time.time() * 1000)
    second = {}
    connect(args, "viewer", "client", jobs, out, server_log, second, log_prefix="rejoin")
    event["login"] = second["clientLogin"]["viewer"]
    event["loginMs"] = int(time.time() * 1000)


def supervisor_python():
    # CPython Windows venv python.exe redirects to a child process. The stdlib-only
    # supervisor must own the PID returned by Popen. Keep MCP in its original venv.
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        base = getattr(sys, "_base_executable", None)
        require(base and Path(base).is_absolute() and Path(base).is_file()
                and not Path(base).samefile(sys.executable), "Need a direct base Python for the supervisor")
        return base
    return sys.executable


def own_jvm(receipt, owner, record):
    """A launcher PID alone cannot identify a previous stop or an unrelated server."""
    return (isinstance(receipt, dict) and receipt.get("instance") == record["instance"]
            and receipt.get("launchId") == record["launchId"] and type(receipt.get("supervisorPid")) is int
            and receipt["supervisorPid"] == owner.pid and type(receipt.get("pid")) is int
            and receipt["pid"] > 0)


def drain(server, jobs, record):
    control = server / "supervisor"
    owner = jobs.get("server")
    if owner and owner.poll() is None:
        # Only the child supervisor of this invocation can be asked to stop.
        for _ in range(50):
            if owner.poll() is not None:
                break
            try:
                if ((control/"owner.lock").read_text() == str(owner.pid)
                        and own_jvm(read(control/"process.json"), owner, record)):
                    record["serverStarted"] = True
                    (control/"stop").touch()
                    break
            except FileNotFoundError:
                pass
            time.sleep(.1)
    try:
        if owner:
            code = record["launcherExit"] = owner.wait(timeout=330)
            stopped = read(control / "last-stop.json")
            if own_jvm(stopped, owner, record):
                record["serverStarted"] = True
                record["serverExit"] = stopped.get("exitCode")
                record["clean"] = (code == 0 and type(record["serverExit"]) is int
                                   and record["serverExit"] == 0 and stopped.get("clean") is True)
            elif record["serverStarted"] or own_jvm(read(control/"process.json"), owner, record):
                record.update(serverStarted=True, clean=False)
            else:
                # The port may have been claimed between the lab check and the child's bind.
                cause = next((name for name, value in launch_checks.PORT_EXITS.items() if code == value), None)
                record["blocked"] = cause or "LAUNCHER_FAILED"
                if cause:
                    record["portRecheck"] = {"status": "BLOCKED", "code": cause, "waitSeconds": 0}
    finally:
        for key in ("client","peer"):
            client = jobs.get(key)
            if client:
                if stop_client(client,45):
                    record["clientForced"] = True
                record[key+"Exit"] = client.returncode


def interactive(args, bridge, session, jobs, record, out):
    """Keep only this test world available for a bounded, operator-started stdio session."""
    deadline = time.monotonic() + args.session_seconds
    receipt = {"runId":args.run_id,"worldSession":session,"durationSeconds":args.session_seconds,
               "startedMs":int(time.time()*1000),"clients":int(bool(args.game))+int(bool(args.peer_game))}
    record["session"] = receipt
    report(interactive=receipt)
    while time.monotonic() < deadline and not (out/"finish").is_file():
        for name, child in jobs.items():
            require(child.poll() is None, name+" exited before end of session")
        status = bridge.status()
        require(status["worldSession"] == session and status["ready"], "Lost the selected world session")
        time.sleep(.5)
    receipt["reason"] = "operator" if (out/"finish").is_file() else "expired"
    # Never replay pending actions. Preserve any confirmed ones when the lease expires.
    state = bridge.status()
    require(state["worldSession"] == session, "World session changed")
    task = state.get("currentTask")
    if task:
        bridge.cancel(task)
        receipt["cancelledTask"] = task
        receipt["terminalState"] = bridge.wait(task, timeout=30)["state"]
    receipt["endedMs"] = int(time.time()*1000)


def check_memory(args, record):
    plan = record["memoryPlan"] = memory_plan.for_lab(args, record["profile"])
    report(memoryPlan=plan)
    if plan["enforced"] and plan["decision"] != "FITS":
        record["blocked"] = "MEMORY_" + plan["decision"]
        raise ValueError(record["blocked"] + ": check heap limits and available memory")
    return plan


def run(args):
    server, policy = instance(args.server)
    settings(server, policy)
    reuse_check = getattr(args, "reuse_check", False)
    experiment = getattr(args, "gt_time_experiment", False)
    if getattr(args, "time_control", False):
        require((policy["profile"] == "gtnh") == experiment,
                "Select --gt-time-experiment only and always for controlled GTNH runs")
    if reuse_check:
        require(policy["profile"] == "gtnh" and policy["writes"] is True and "snapshot" not in policy
                and settings(server,policy).get("online-mode")=="true" and read(server/"whitelist.json")==[]
                and {p.name for p in safe(server / WORLD).iterdir()} == {".mtb-isolated"}
                and {p.name for p in safe(server / "mtb").iterdir()} == {"policy.json"}
                and not any(safe(server / "supervisor").iterdir()), "Reuse check requires an unused private GTNH instance")
    if getattr(args, "quick", False):
        # Check after cloud.py's flock wait, before creating any batch or process.
        require(policy["profile"] == "forge" and policy["writes"] is True and "snapshot" not in policy
                and {p.name for p in safe(server / WORLD).iterdir()} == {".mtb-isolated"}
                and {p.name for p in safe(server / "mtb").iterdir()} == {"policy.json"}
                and not any(safe(server / "supervisor").iterdir()),
                "Quick needs an unused writable Forge instance")
    require(valid_id(args.run_id), "Invalid run ID")
    throughput = getattr(args, "blueprint_throughput", False)
    require(not throughput or not args.game, "Use --blueprint-throughput only for server-side native work")
    require(not args.gt_fixtures or policy["profile"] == "gtnh" and args.writes, "GT opt-in requires GTNH and writes")
    require(args.game or not (args.allow_capture or args.allow_actions or args.renderer or args.vglrun or args.peer_game),
            "Client flags require --game")
    if args.peer_game:
        require(args.game.resolve()!=args.peer_game.resolve(), "Use two independent game directories")
        require(len(pair.identities(policy)) == 2, "Initialize this instance with --clients 2 and pair it")
        pair.isolated(args.peer_game)
    cases = [load_case(value, args.run_id) for value in args.case]
    if args.reconnect:
        require(len(pair.identities(policy)) == 1, "Use a fresh single-viewer roster for --reconnect")
        cases.extend(reconnect_cases(policy["profile"], args.run_id))
    require(reuse_check or args.game or cases or args.gt_phase or args.check_server or args.check_mcp or args.session_seconds,
            "Supply at least one test or a bounded session")
    if args.game:
        pair.isolated(args.game)
        cases.insert(0, load_case(str(BASE / "scenarios/client/renderer.json") + ",OBSERVED", args.run_id))
    require(len({case[0]["requestId"] for case in cases}) == len(cases), "Duplicate request ID")
    prior = read(server / "mtb/status.json").get("worldSession")
    control = safe(server / "supervisor")
    out = control / ("lab-" + args.run_id)
    out.mkdir(mode=0o700)
    record = {"instance": policy["instance"], "profile": policy["profile"], "runId": args.run_id,
              "tasks": [], "startedMs": int(time.time()*1000), "matched": False,
              "planned": [{"taskId":args.run_id + "." + scene["requestId"], "expected":expected,
                           "code":code} for scene,expected,code in cases],
              "checks":{"suite":args.check_server, "mcp":args.check_mcp, "gt":args.gt_phase},
              "artifacts": {}, "clientArtifacts": {}, "launcherStarted": False, "serverStarted": False,
              "launchId": str(uuid.uuid4()), "blueprintThroughput": throughput}
    if args.check_mcp:
        record["checks"]["batches"] = True
    if reuse_check:
        record["checks"]["reuse"] = True
    clock = PhaseClock(record)
    jobs = {}
    cmd = [supervisor_python(), "-B", str(BASE / "tools/instance.py"), "serve", str(server), "--java", str(args.java),
           "--port-wait", "0", "--launch-id", record["launchId"]]
    if args.writes:
        cmd.append("--writes")
    if throughput:
        cmd.append("--blueprint-throughput")
    if getattr(args, "time_control", False):
        cmd.append("--time-control")
        record["timeControl"] = True
        if experiment:
            cmd.append("--gt-time-experiment")
            record["gtTimeExperiment"] = True
    if args.gt_fixtures:
        cmd.append("--gt-fixtures")
    if args.reconnect:
        cmd.append("--allow-disconnect")
    with contextlib.ExitStack() as stack:
        try:
            plan = check_memory(args, record)
            record["artifacts"] = artifacts(server)
            for actor, game in (("viewer", args.game), ("viewer2", args.peer_game)):
                if game:
                    record["clientArtifacts"][actor] = artifacts(game)
            verify_pairing(record["artifacts"], record["clientArtifacts"])
            record["jarPreflight"] = deployment_pin(BASE, record["artifacts"])
            report(jarPreflight=record["jarPreflight"])
            if args.check_mcp:
                record["mcpPreflight"] = launch_checks.mcp_check(BASE, args.installed, VERSION)
                report(mcpPreflight=record["mcpPreflight"])
            record["portCheck"] = launch_checks.port_check(
                policy["port"], args.port_wait, lambda data: report(portCheck=data, serverStarted=False))
            report(portCheck=record["portCheck"])
            if args.check_mcp or record["portCheck"]["attempts"] > 1:
                # A long wait can invalidate the initial memory reading under the scheduler lock.
                record["memoryBeforeChecks"] = plan
                plan = check_memory(args, record)
            cmd.extend(["--server-heap-mib", str(plan["serverHeapMiB"])])
            for game in filter(None,[args.game,args.peer_game]):
                lock = game / ".mtb-client.lock"
                guard = lock.open("xb")
                stack.callback(lock.unlink)
                stack.callback(guard.close)
            clock.switch("startup")
            try:
                jobs["server"] = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
            except OSError:
                record["blocked"] = "LAUNCHER_FAILED"
                raise
            record["launcherStarted"] = True
            if sys.platform.startswith("linux"):
                done = threading.Event()
                monitor = threading.Thread(target=memory,args=(jobs,server,record,done),daemon=True)
                monitor.start()
                stack.callback(monitor.join,2)
                stack.callback(done.set)
            status = until(args.timeout, jobs, lambda: ready(server, policy["instance"], prior), "fresh READY")
            process = read(control / "process.json")
            require(own_jvm(process, jobs["server"], record), "No matching JVM launch receipt")
            record["serverStarted"] = True
            require(("fault.disconnect" in status["capabilities"]) == args.reconnect,
                    "Disconnect capability does not match operator consent")
            require(("time.window" in status["capabilities"]) == getattr(args,"time_control",False),
                    "Time control unavailable or missing operator consent")
            session = status["worldSession"]
            require(process.get("serverHeapMiB") == plan["serverHeapMiB"],
                    "Supervisor heap configuration differs from the memory plan")
            require(process.get("blueprintThroughput", False) is throughput,
                    "Supervisor blueprint configuration differs from the lab")
            require(process.get("timeControl",False) is getattr(args,"time_control",False),
                    "Supervisor time control differs from the lab")
            require(process.get("gtTimeExperiment",False) is experiment, "GT scheduler opt-in mismatch")
            require(status.get("coldSeal") == policy.get("coldSeal"), "Cold source identity differs from policy")
            if "coldSeal" in policy:
                require(read(control/"cold.json").get("sealSha256") == policy["coldSeal"], "Unmatched cold copy")
                record["coldSeal"] = policy["coldSeal"]
            verify_live_build(record, status)
            require(record["artifacts"] == artifacts(server), "Installed MTB components changed during startup")
            bridge = Bridge(server / "mtb")
            record.update(worldSession=session, serverReadyMs=int(time.time()*1000), adapters=status["adapters"],
                          build=status["build"], jarSha256=status["jarSha256"])
            server_log = control / process["log"]
            report(ready=session, profile=policy["profile"], adapters=status["adapters"])
            if reuse_check:
                import reuse
                clock.switch("reuse")
                checked = reuse.run(server)
                with (out/"reuse.json").open("x", encoding="utf-8") as file:
                    json.dump(checked,file,ensure_ascii=False,allow_nan=False)
                record["reuse"] = checked["status"]
                report(reuse=checked)
                require(checked["status"]=="MATCH", "Isolate this instance after a failed reset")
            if args.check_server:
                clock.switch("serverSuite")
                suite = [sys.executable,"-B",str(BASE/"tests/live/server_suite.py"),"--root",str(server/"mtb"),
                         "--run-id",args.run_id,"--out",str(out/"suite.json")]
                if args.restore_from:
                    suite += ["--restore-from",str(args.restore_from),"--original-id",args.original_id]
                subprocess.run(suite,check=True,timeout=900)
                record["suite"] = read(out/"suite.json")["matched"]
                require(record["suite"] is True, "Missing completed server suite")
            if args.check_mcp:
                clock.switch("mcp")
                cmd = [sys.executable,"-B",str(BASE/"tests/live/mcp_acceptance.py"),"--root",str(server/"mtb"),
                       "--run-id",args.run_id+"-mcp","--output",str(out/"mcp.json")]
                if args.installed:
                    cmd.extend(["--installed","--server-python",str(args.installed)])
                subprocess.run(cmd,check=True,timeout=300)
                record["mcp"] = read(out/"mcp.json")["verdict"]
                require(record["mcp"] == "PASS", "Missing completed MCP acceptance record")
            for phase in args.gt_phase:
                clock.switch("gt")
                # The reload check refers back to the fixture run, but ports must be new per boot.
                group = args.run_id if phase == "ports" else args.gt_id or args.run_id
                subprocess.run([sys.executable, "-B", str(BASE/"tests/gt/live.py"), "--root", str(server/"mtb"),
                                "--run-id", group, "--phase", phase],
                               timeout=args.timeout, check=True)
                record.setdefault("gt", []).append(phase)
                record.setdefault("gtRuns", {})[phase] = group
            if args.game:
                # The client launcher will independently verify the live instance and roster.
                args.actor = "viewer"
                clock.switch("login")
                connect(args,"viewer","client",jobs,out,server_log,record)
                if args.peer_game:
                    clock.switch("peerLogin")
                    peer = copy.copy(args)
                    peer.game,peer.actor = args.peer_game,"viewer2"
                    connect(peer,"viewer2","peer",jobs,out,server_log,record)
                record["loginMs"] = int(time.time()*1000)
            original = None
            for entry in cases:
                clock.switch("cases")
                row, result = submit(bridge, session, entry)
                record["tasks"].append(row)
                require(row["matched"], f"Unexpected outcome for {row['taskId']}")
                if args.reconnect:
                    case = entry[0]["requestId"]
                    if case == "chest":
                        original = connection(result["results"]["online"]["server"])
                    elif case == "disconnect":
                        clock.switch("reconnect")
                        reconnect(args, bridge, record, jobs, out, server_log, result, original)
                    elif case == "rejoin":
                        after = connection(result["results"]["online"]["server"])
                        require(after != original, "No new viewer connection")
                        record["reconnect"]["after"] = after
                if args.game and entry is cases[0]:
                    record["gl"] = gl = result["results"]["device"]["client"]["gl"]
                    record["frames"] = result["results"]["timing"]["client"]
                    report(gl=gl, frames=record["frames"])
                    if args.renderer:
                        require(gl["classification"] == "hardware_candidate" and args.renderer in gl["GL_RENDERER"],
                                "Requested GPU not reported by Minecraft")
                if args.peer_game and entry[0]["requestId"] == "parallel" and args.renderer:
                    views = result["results"]["sample"]["stages"]["frames"]
                    for actor in ("viewer", "viewer2"):
                        sample = views[actor]["client"]
                        for key in ("start", "end"):
                            gl = sample[key]["gl"]
                            require(gl["classification"] == "hardware_candidate" and args.renderer in gl["GL_RENDERER"],
                                    "GPU not confirmed for "+actor)
                        record.setdefault("renderers", {})[actor] = sample["start"]["gl"]
            if args.session_seconds:
                clock.switch("interactive")
                interactive(args, bridge, session, jobs, record, out)
            record["matched"] = True
        except BaseException as exc:
            if isinstance(exc, launch_checks.Blocked):
                record[exc.check] = exc.receipt
                record["blocked"] = exc.code
                report(**{exc.check: exc.receipt}, blocked=exc.code, error=str(exc), serverStarted=False)
            record["error"] = str(exc)[:512]
            raise
        finally:
            clock.switch("cleanup")
            try:
                drain(server, jobs, record)
            finally:
                clock.switch(None)
                record["endedMs"] = int(time.time()*1000)
                record["matched"] &= bool(record.get("clean") and record.get("clientExit", 0) == 0
                                          and record.get("peerExit", 0) == 0
                                          and not record.get("clientForced"))
                (out / "lab.json").write_text(json.dumps(record, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
                report(runId=args.run_id, matched=record["matched"], clean=record.get("clean"),
                       launcherStarted=record["launcherStarted"], serverStarted=record["serverStarted"],
                       blocked=record.get("blocked"), clientExit=record.get("clientExit"))
        require(record["matched"], "Abnormal process exit")


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--server", required=True, type=Path)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--peer-game", type=Path, help="Second independent game directory for viewer2")
    parser.add_argument("--reconnect", action="store_true", help="Dedicated single-viewer disconnect/rejoin test")
    parser.add_argument("--login-attempts",type=int,choices=[1,2,3],default=2)
    parser.add_argument("--java", required=True, type=Path)
    memory_plan.options(parser)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--case", action="append", default=[], metavar="FILE[,VERDICT[,CODE]]")
    parser.add_argument("--timeout", type=int, default=900, help="Each startup deadline in seconds")
    launch_checks.port_option(parser)
    parser.add_argument("--blueprint-throughput", action="store_true",
                        help="Enable adaptive native blueprint slices for server-only runs")
    parser.add_argument("--session-seconds", type=int, default=0,
                        help="After checks, allow a separate local SDK or stdio MCP session for 10..3600 seconds")
    parser.add_argument("--writes", action="store_true")
    parser.add_argument("--allow-actions", action="store_true")
    parser.add_argument("--allow-capture", action="store_true")
    parser.add_argument("--reuse-check",action="store_true",help="Check reversible writes on a fresh isolated GTNH instance")
    parser.add_argument("--gt-time-experiment",action="store_true",help="Opt into bounded GTNH scheduling")
    parser.add_argument("--time-control",action="store_true",help="Enable the optional Forge schedule adapter")
    parser.add_argument("--gt-fixtures", action="store_true")
    parser.add_argument("--gt-phase", choices=["discover","fixtures","reload","ports"], action="append", default=[])
    parser.add_argument("--gt-id", help="Shared GT group ID across reloads. Ports always use --run-id")
    parser.add_argument("--check-server",action="store_true",help="Run the fresh-world server regression")
    parser.add_argument("--quick", action="store_true", help="Fresh Forge MCP and four server scenarios")
    parser.add_argument("--restore-from",type=Path,help="Exchange root of the stopped server before restore")
    parser.add_argument("--original-id",default="baseline",help="Original run ID for restored repro check")
    parser.add_argument("--check-mcp",action="store_true",help="Verify using the official MCP SDK in this interpreter")
    parser.add_argument("--installed",type=Path,help="Run the MCP endpoint using this interpreter and installed wheels")
    parser.add_argument("--renderer", help="Require a hardware candidate containing this exact renderer substring")
    renderer = parser.add_mutually_exclusive_group()
    renderer.add_argument("--vglrun", type=Path, help="Path to operator-provided VirtualGL wrapper, EGL device 0")
    renderer.add_argument("--software", action="store_true")
    args = parser.parse_args(argv)
    if args.reuse_check:
        require(args.writes and not any((args.time_control,args.game,args.quick,args.check_server,args.check_mcp,
                args.blueprint_throughput,args.session_seconds,args.reconnect,args.gt_phase,args.restore_from)),
                "Reuse needs an isolated writable server and runs before optional cases")
    require(not args.gt_time_experiment or args.time_control, "GT experiment requires --time-control")
    if args.time_control:
        require(args.writes and (not args.gt_fixtures or args.gt_time_experiment)
                and not (args.game or args.quick or args.blueprint_throughput),
                "Time control requires an independent writable server-only run")
    if args.quick:
        require(args.writes and not any((args.case, args.game, args.peer_game, args.reconnect,
                args.gt_phase, args.gt_id, args.gt_fixtures, args.check_server, args.restore_from,
                args.session_seconds, args.blueprint_throughput, args.allow_actions, args.allow_capture,
                args.software, args.renderer, args.vglrun)), "Quick requires --writes and no other workload")
        args.check_mcp = True
        args.case = [str(BASE / "scenarios" / name) for name in (
            "actors/box-reload.json", "world/conservation.json", "actors/swap.json", "blueprint/small.json")]
    require(valid_id(args.run_id) and (not args.check_mcp or valid_id(args.run_id+"-mcp"))
            and (not args.check_server or args.restore_from or valid_id(args.run_id+"-guards")),
            "Invalid run ID or generated suite ID")
    require(not args.reconnect or args.game and args.allow_actions and args.writes and
            not (args.peer_game or args.allow_capture or args.case or args.check_server or args.check_mcp
                 or args.gt_fixtures or args.gt_phase or args.gt_id or args.session_seconds),
            "Reconnect needs one game, --writes and --allow-actions, with no other workload")
    require(args.session_seconds == 0 or 10 <= args.session_seconds <= 3600, "Session duration must be 10..3600 s")
    require(not args.restore_from or args.check_server,"--restore-from requires --check-server")
    require(not args.installed or args.check_mcp,"--installed requires --check-mcp")
    require(not args.software or not args.renderer, "Conflicting renderer requirements")
    if args.gt_id:
        require(valid_id(args.gt_id), "Invalid fixture group ID")
    require(len(set(args.gt_phase)) == len(args.gt_phase), "Duplicate GT phase")
    return args


def main():
    args = arguments()
    if os.name == "posix":
        def terminate(*_):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, terminate)
    try:
        run(args)
    except launch_checks.Blocked as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
