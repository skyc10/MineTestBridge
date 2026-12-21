"""Build and validate the release locally without a Minecraft process."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zipfile

from build import DEPS, DIST, MODS, ROOT, VERSION, classpath, sha
from impact import UNITS, checkout_plan

sys.path.insert(0,str(ROOT/"sdk-python"))
from mtb import __version__, loads, validate


def check(ok,why):
    if not ok:
        raise ValueError(why)


def artifacts():
    check(__version__ == VERSION, "Bridge client and JAR versions differ")
    results={}
    for key,(filename,folders) in MODS.items():
        jar=DIST/f"{filename}-{VERSION}.jar"
        with zipfile.ZipFile(jar) as archive:
            check(not archive.testzip(), "Broken archive")
            meta=json.loads(archive.read("mtb/build.json" if key=="main" else f"mtb/{key}/build.json"))
            check(meta.get("version") == VERSION and
                  f"Implementation-Version: {VERSION}".encode() in archive.read("META-INF/MANIFEST.MF").splitlines(),
                  "JAR version mismatch " + filename)
            if "mcmod.info" in archive.namelist():
                mods=json.loads(archive.read("mcmod.info"))
                check(len(mods)==1 and mods[0].get("version")==VERSION, "Forge metadata mismatch "+filename)
            source=hashlib.sha256()
            for f in sorted(p for folder in folders for p in (ROOT/folder/"src/main/java").rglob("*.java")):
                source.update(f.relative_to(ROOT).as_posix().encode()+b"\0"+f.read_bytes())
            check(source.hexdigest()==meta["sourceSha256"],"Stale Java sources "+filename)
            if key=="main":
                check(archive.read("mtb/actions.json")== (ROOT/"protocol/actions.json").read_bytes(),"Contract drift")
            for name in archive.namelist():
                check(name.startswith(("mtb/","META-INF/","mcmod.info")),"Unexpected vendored file "+name)
                if name.endswith(".class"):
                    body=archive.read(name)
                    check(body[:8]==bytes.fromhex("cafebabe00000034"),"Unexpected bytecode "+name)
                    if name.startswith(("mtb/core/","mtb/blueprint/")):
                        for dep in (b"net/minecraft/",b"cpw/mods/",b"mtb/forge/",b"org/lwjgl/",b"gregtech/"):
                            check(dep not in body,"Non-portable core "+name)
        results[jar.name]={"sha256":sha(jar),**meta}
    return results


def source_digest(root):
    """Fingerprint only test and build inputs. Ignore private data, compiled outputs and VCS state."""
    h = hashlib.sha256()
    ignore = {".local","build","dist","__pycache__","runtime","private"}
    for module in ("adapters","client","core","mcp-server","platform","protocol","scenarios","sdk-python","tests","tools"):
        for folder, dirs, names in os.walk(root / module):
            dirs[:] = sorted(d for d in dirs if d not in ignore)
            for name in sorted(names):
                path = Path(folder) / name
                if name.endswith((".java",".java.in",".py",".toml",".json",".info",".properties",".jsonl",".csv",".txt")):
                    h.update(path.relative_to(root).as_posix().encode() + b"\0" + bytes.fromhex(sha(path)))
    return h.hexdigest()


def execute_units(units, jobs):
    """Parallelize independent offline checks only. Each unit owns its sequential subprocess chain."""
    if jobs == 1:
        for unit in units.values():
            unit()
        return
    # Longest chains first. No additional actions may be taken on behalf of a failed unit.
    order = ("blueprint", "qz", "fixtures", "gt", "python", "actor", "client", "ops", "core", "mcp")
    with ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="mtb-offline") as pool:
        futures = [pool.submit(units[name]) for name in dict.fromkeys((*order, *units)) if name in units]
        try:
            for future in as_completed(futures):
                future.result()
        except BaseException:
            for future in futures:
                future.cancel()
            raise


def selection(changes, mcp, fixtures):
    disabled = [name for name, enabled in (("mcp", mcp), ("fixtures", fixtures)) if not enabled]
    wanted = changes if changes is not None else {
        "units": list(UNITS), "full": True, "notSelected": [], "reasons": ["default"]}
    return {**wanted, "mode": "since" if changes is not None else "all",
            "disabled": disabled, "missing": [u for u in wanted["units"] if u in disabled],
            "enabled": [u for u in wanted["units"] if u not in disabled]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True,help="New JSON record, never overwritten")
    parser.add_argument("--with-fixtures",action="store_true",help="Enable 19-card handoff and Qz beta2/beta3 checks")
    parser.add_argument("--since", help="Limit offline suites to local Git changes since the given commit")
    parser.add_argument("--mcp-python",type=Path,help="Environment containing the official MCP Python SDK")
    parser.add_argument("--reuse",action="store_true",help="Check already built jars")
    parser.add_argument("--jobs", type=int, default=1, choices=range(1, 5),
                        help="Independent offline test workers after a single build (default 1)")
    args=parser.parse_args()
    inputs = source_digest(ROOT)
    try:
        changes = checkout_plan(ROOT, args.since) if args.since is not None else None
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    scope = selection(changes, args.mcp_python, args.with_fixtures)
    print("Offline suites:", ", ".join(scope["enabled"]), "mode:", scope["mode"], flush=True)
    if scope["missing"]:
        print("Disabled requested suites:", ", ".join(scope["missing"]), flush=True)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    audit={"verdict":"NOT_RUN","python":sys.version.split()[0],"tests":[],"startedMs":int(time.time()*1000)}
    started_ns = time.monotonic_ns()
    audit["jobs"] = args.jobs
    audit.update(selection=scope, scope="offline-" + scope["mode"], liveVerification="NOT_RUN")
    lock_rows = threading.Lock()
    (ROOT/"build").mkdir(exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output, tempfile.TemporaryDirectory(dir=ROOT/"build") as directory:
        tmp=Path(directory)
        def run(key,*cmd,cwd=ROOT,timeout=360):
            started=time.monotonic()
            print(key,flush=True)
            try:
                result=subprocess.run(list(map(str,cmd)),cwd=cwd,timeout=timeout,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                      env={**os.environ,"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"})
            except (OSError, subprocess.TimeoutExpired) as error:
                with lock_rows:
                    audit["tests"].append({"name":key,"exitCode":None,"error":type(error).__name__,
                                           "durationMs":round(1000*(time.monotonic()-started))})
                raise
            text=result.stdout.decode("utf-8","replace")
            row={"name":key,"exitCode":result.returncode,"durationMs":round(1000*(time.monotonic()-started))}
            with lock_rows:
                audit["tests"].append(row)
            for match in re.finditer(r"Ran (\d+) tests? in ",text):
                row["unittestCount"]=row.get("unittestCount",0)+int(match.group(1))
            if "skipped=" in text:
                row["skips"]=sum(map(int,re.findall(r"skipped=(\d+)",text)))
            details=[line for line in text.splitlines() if re.search(
                r"Core assertions|contract vectors|Actor checks OK|transformed cells|checks passed|checks:|PASS|checks OK|"
                r"^OK|^Ran |^Packaged contract OK|^MTB [0-9.]+ contract:|^API catalog:|^GT offline contract and guards:|"
                r"^MCP Python |^test_no_indirect_destination .*skipped 'symlinks unavailable'",line)]
            if details:
                row["details"]=[line[:200] for line in details[-12:] if ":\\" not in line and "/home/" not in line]
            if result.returncode:
                print(text[-3500:])
                raise RuntimeError("Failed stage "+key)
            print("\n".join(details[-4:]),flush=True)
            return text
        try:
            audit["sourceDigest"] = inputs
            py=sys.executable
            audit["jdk"]=run("javac","javac","-version").strip()
            run("contract",py,"-B","tools/contract.py","--check")
            run("api",py,"-B","tools/api_catalog.py","--check")
            if not args.reuse:
                run("build",py,"-B","tools/build.py","--with","all")
            audit["artifacts"]=artifacts()
            scenes=sorted((ROOT/"scenarios").rglob("*.json"))
            for path in scenes:
                validate(loads(path.read_bytes()))
            audit["scenarioTemplates"]=len(scenes)

            def gt_checks():
                # Both launchers use the same local GT dependency cache.
                run("gt",py,"-B","tests/gt/check.py","--jar",DIST/f"mtb_gt-{VERSION}.jar")
                run("gt-client",py,"-B","tests/gt-client/check.py","--jar",DIST/f"mtb_gtclient-{VERSION}.jar")

                run("biotech",py,"-B","tests/biotech/check.py","--jar",DIST/f"mtb_biotech-{VERSION}.jar")

            def core_checks():
                run("time-audit",py,"-B","-m","unittest","discover","-s","tests/time","-p","test_gtnh_audit.py")
                run("core",py,"-B","tests/core/check.py")
                fixture=tmp/"server.class"
                with zipfile.ZipFile(DEPS/"forge-dev.jar") as source:
                    fixture.write_bytes(source.read("net/minecraft/server/MinecraftServer.class"))
                cp=classpath([tmp,DIST/f"mtb_time-{VERSION}.jar",DEPS/"*"])
                run("time-compile","javac","--release","8","-proc:none","-cp",cp,"-d",tmp,"tests/time/TimeCheck.java")
                run("time-runtime","java","-cp",cp,"mtb.time.hook.TimeCheck",fixture,cwd=tmp)

            def actor_checks():
                lock=json.loads((ROOT/"tools/deps.lock.json").read_bytes())
                paths=[DEPS/k for k in lock if k.endswith(".jar") and not k.startswith("asm-")]
                target=tmp/"actors"
                target.mkdir()
                run("actor-compile","javac","--release","8","-proc:none","-encoding","UTF-8","-cp",classpath(paths),
                    "-sourcepath",classpath([ROOT/"platform/forge1710/src/main/java",ROOT/"core/src/main/java"]),
                    "-d",target,ROOT/"tests/actors/ActorChecks.java")
                run("actor-runtime","java","-cp",classpath([target,*paths]),"mtb.forge.ActorChecks",ROOT,cwd=tmp)
                run("actor-swap",py,"-B","tests/actors/check_swap.py")

            def fixture_checks():
                folder=ROOT/"private/MTB-v1/fixtures"
                records=loads((folder/"index.json").read_bytes())
                check(len(records)==19,"Expected all 19 cards")
                run("handoff",py,"-B","private/MTB-v1/check_inputs.py")
                for version in ("beta2","beta3"):
                    host=ROOT/f".local/qz/qz_architect-0.1.0-{version}.jar"
                    run("decode-"+version,py,"-B","adapters/qz/cards.py","verify","--jar",host,
                        "--out",tmp/f"{version}.json")
                cp=[DIST/f"mtb_qz-{VERSION}.jar",DIST/f"MineTestBridge-{VERSION}.jar",host,DEPS/"gson-2.2.4.jar"]
                run("transform-compile","javac","--release","8","-encoding","UTF-8","-proc:none","-cp",classpath(cp),
                    "-d",tmp,"tests/qz/CheckTransforms.java","tests/qz/CheckSuite.java")
                suite=tmp/"qz"
                exported=run("qz-export",py,"-B","scenarios/qz/suite.py","--export",suite,"--samples",40)
                check(json.loads(exported)=={"cards":19,"tasks":23},"Incomplete Qz export")
                text=run("qz-contract","java","-Xmx384m","-cp",classpath([tmp,*cp]),"mtb.qz.CheckSuite",suite,cwd=tmp)
                check("23 tasks" in text,"Wrong Qz task count")
                audit["qzExport"]={"cards":19,"tasks":23}
                vec=[value for row in records for value in (folder/row["id"]/"original.png",row["sha256"])]
                text=run("transforms","java","-Xmx384m","-cp",classpath([tmp,*cp]),"mtb.qz.CheckTransforms",*vec,cwd=tmp)
                check("141579936 transformed cells" in text,"Wrong fixture version")
                audit["transformedCells"]=141579936

            units = {
                "core": core_checks,
                **{name: (lambda suite=name: run(suite, py, "-B", "-m", "unittest", "discover",
                                                "-s", f"tests/{suite}", "-v"))
                   for name in ("python", "ops", "blueprint", "qz")},
                "client": lambda: run("client", py, "-B", "tests/client/check.py"),
                "gt": gt_checks,
                "actor": actor_checks
            }
            if args.mcp_python:
                units["mcp"] = lambda: run("mcp", args.mcp_python, "-B", "tests/python/check_mcp_sdk.py")
            if args.with_fixtures:
                units["fixtures"] = fixture_checks
            check(set(units) == set(UNITS) - set(scope["disabled"]), "Offline suite inventory drift")
            execute_units({u: units[u] for u in scope["enabled"]}, args.jobs)
            check(inputs == source_digest(ROOT), "Source changed during offline checks")
            check(audit["artifacts"] == artifacts(), "JARs changed during offline checks")
            audit["verdict"]="PASS"
        except BaseException:
            audit["verdict"]="FAIL"
            raise
        finally:
            audit["stageCount"] = len(audit["tests"])
            audit["unittestCount"] = sum(row.get("unittestCount",0) for row in audit["tests"])
            audit["skips"] = sum(row.get("skips",0) for row in audit["tests"])
            audit["endedMs"]=int(time.time()*1000)
            audit["durationMs"] = (time.monotonic_ns() - started_ns) // 1_000_000
            json.dump(audit,output,ensure_ascii=False,indent=2)
    print("Offline checks PASS (" + scope["mode"] + ", enabled suites only)")


if __name__=="__main__":
    main()
