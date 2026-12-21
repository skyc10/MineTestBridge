"""Isolated Windows or Linux x86_64 client. Only the launch subcommand runs Java."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from memory_plan import heap_mib

LOCK = json.loads(Path(__file__).with_name("libraries.json").read_bytes())
GTNH_ZIP = "dab0362d995f99834b8a08ab97a5de416cb28e091acab49fd4defc2ac84581a1"
PREFIX = "GT New Horizons 2.9.3/"
PATCH = PREFIX + "patches/me.eigenraven.lwjgl3ify.forgepatches.json"
PLAYER = "viewer"
PLAYERS = (PLAYER, "viewer2")
# Vanilla EntityPlayer.func_146094_a for a local test profile. No launcher account is accessed.
USERS = {name: uuid.UUID(bytes=hashlib.md5(("OfflinePlayer:" + name).encode(), usedforsecurity=False).digest(),
                         version=3) for name in PLAYERS}
USER = USERS[PLAYER]
IDENTITIES = [{"uuid": str(USER), "name": PLAYER}]
OPTIONS = """pauseOnLostFocus:false
snooperEnabled:false
soundCategory_master:0.0
music:0.0
chatVisibility:2
enableVsync:false
renderDistance:4
maxFps:60
fancyGraphics:false
hideServerAddress:true
showInventoryAchievementHint:false
"""


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(path: Path, algorithm="sha256"):
    with path.open("rb") as f:
        return hashlib.file_digest(f, algorithm).hexdigest()


def isolated(path: Path):
    root = path.resolve(strict=True)
    require(root == path.absolute(), "Indirect instance path")
    marker = root / ".mtb-isolated"
    require(marker.is_file() and not marker.is_symlink() and marker.stat().st_size < 65, "Missing MTB marker")
    value = marker.read_text(encoding="ascii").strip()
    require(str(uuid.UUID(value)) == value.lower(), "Invalid MTB marker")
    return root


def libraries(mode, target):
    if target == "windows":
        return LOCK[mode]
    require(target == "linux", "Unexpected client OS")
    # Minecraft's Linux profile omits the Windows-only Twitch natives.
    return [lib for item in LOCK[mode] if (lib := LOCK["linuxNatives"].get(item["path"], item))]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected redirect while fetching a pinned native")


def fetch_linux_native(dest: Path, item):
    """Optional download of the locked JInput/LWJGL natives only, never the game or a pack."""
    url = item["url"]
    info = urlparse(url)
    require(info.scheme == "https" and info.netloc in ("libraries.minecraft.net", "repo.maven.apache.org")
            and info.path.endswith("-natives-linux.jar") and not info.query and not info.fragment,
            "Untrusted native dependency URL")
    with build_opener(NoRedirect()).open(url, timeout=60) as response:
        content = response.read(8 * 1024 * 1024)
    require(hashlib.sha256(content).hexdigest() == item["sha256"], f"Unexpected native digest {dest.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as out:
        out.write(content)
    return dest


def copy_cache(game: Path, roots, relative: str, expected: str, algorithm="sha256"):
    rel = PurePosixPath(relative)
    require(not rel.is_absolute() and ".." not in rel.parts and "\\" not in relative and ":" not in relative, "Invalid path")
    dest = game / relative
    if dest.exists():
        require(digest(dest, algorithm) == expected, f"Unexpected cache collision {relative}")
        return dest
    for root in roots:
        source = root / relative
        if source.is_file() and digest(source, algorithm) == expected:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
            require(digest(dest, algorithm) == expected, f"Corrupt copy {relative}")
            return dest
    raise ValueError(f"No valid local copy of {relative}")


def pack_files(game, archive):
    require(digest(archive) == GTNH_ZIP, "Expected the original GTNH 2.9.3 Java 17-26 MultiMC ZIP")
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            if entry.is_dir():
                continue
            if entry.filename.startswith(PREFIX + ".minecraft/"):
                name = entry.filename[len(PREFIX + ".minecraft/"):]
            elif entry.filename == PREFIX + "libraries/lwjgl3ify-3.1.0-forgePatches.jar":
                name = entry.filename[len(PREFIX):]
            else:
                continue
            rel = PurePosixPath(name)
            require(rel.parts and not rel.is_absolute() and ".." not in rel.parts and ":" not in name
                    and "\\" not in name and rel.parts[0] not in {"saves", "logs", "screenshots"}, "Unexpected pack path")
            target = game / name
            target.parent.mkdir(parents=True, exist_ok=True)
            # The pinned 2.9.3 ZIP contains byte-identical ru_Ru.lang and ru_RU.lang.
            if target.exists():
                require(target.read_bytes() == z.read(entry), f"Conflicting pack entry {name}")
                continue
            with z.open(entry) as src, target.open("xb") as dest:
                shutil.copyfileobj(src, dest)
        # Exact JVM options from the pinned pack. Never load launcher configuration from a game directory.
        options = json.loads(z.read(PATCH))["+jvmArgs"]
        (game / "mtb-gtnh-jvm.json").write_text(json.dumps(options), encoding="ascii")


def prepare(args):
    game = args.game.resolve()
    roots = [x.resolve(strict=True) for x in args.cache]
    require(not game.exists() and args.game.absolute() == game and not args.game.is_symlink(),
            "Use a fresh unlinked destination outside existing game directories")
    require(not any(game.is_relative_to(x) for x in roots), "Refusing to prepare inside a source cache")
    game.mkdir(mode=0o700, parents=True)
    mode = "gtnh" if args.pack else "forge"
    target = args.platform
    require(target == "linux" or not args.fetch_linux_natives, "Choose --platform linux for Linux natives")
    if args.pack:
        pack_files(game, args.pack)
    for name in ("mods", "mtb-home", "mtb-tmp", "mtb-natives", "qz-architect/cards", "config",
                 "mtb-home/.cache", "mtb-home/.config", "mtb-home/.local/share", "mtb-run"):
        (game / name).mkdir(mode=0o700, exist_ok=True, parents=True)
    asset = LOCK["assetIndex"]
    assets = json.loads(copy_cache(game, roots, asset["path"], asset["sha256"]).read_bytes())["objects"]
    for entry in assets.values():
        sha = entry["hash"]
        require(re.fullmatch(r"[a-f0-9]{40}", sha), "Invalid asset hash")
        copy_cache(game, roots, f"assets/objects/{sha[:2]}/{sha}", sha, "sha1")
    libs = libraries(mode, target)
    for item in libs:
        try:
            library = copy_cache(game, roots, item["path"], item["sha256"])
        except ValueError:
            if not (args.fetch_linux_natives and "url" in item):
                raise
            library = fetch_linux_native(game / item["path"], item)
        if item.get("extract"):
            with zipfile.ZipFile(library) as z:
                for name in z.namelist():
                    if name.lower().endswith(".so" if target == "linux" else ".dll"):
                        require(Path(name).name == name, "Unexpected native path")
                        with (game / "mtb-natives" / name).open("xb") as out:
                            out.write(z.read(name))
    (game / "options.txt").write_text(OPTIONS, encoding="ascii")
    (game / "config/splash.properties").write_text("enabled=false\n", encoding="ascii")
    (game / ".mtb-client").write_text(mode, encoding="ascii")
    (game / ".mtb-platform").write_text(target, encoding="ascii")
    (game / ".mtb-isolated").write_text(str(uuid.uuid4()), encoding="ascii")
    print(f"Prepared {game} ({target} {mode}, {len(assets)} assets, {len(libs)} libraries). Install the test JARs in mods/.")


def properties(server: Path):
    path = server / "server.properties"
    require(not path.is_symlink() and path.resolve() == path, "Indirect server properties")
    data = {}
    for raw in path.read_text(encoding="latin-1").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "!")):
            continue
        key, sep, value = line.partition("=")
        require(sep and re.fullmatch(r"[A-Za-z0-9._-]+", key) and key not in data and not value.endswith("\\"),
                "Expected canonical, unambiguous server properties")
        data[key] = value
    expected = {"level-name": "MTB_Test", "server-ip": "127.0.0.1", "enable-query": "false",
                "enable-rcon": "false", "white-list": "true"}
    for key, value in expected.items():
        require(data.get(key) == value, f"Expected {key}={value}")
    require(1024 <= int(data["server-port"]) <= 65535, "Invalid loopback port")
    return data


def server_profile(server: Path, props):
    world = isolated(server / "MTB_Test")
    marker = (server / ".mtb-isolated").read_text(encoding="ascii").strip()
    require((world / ".mtb-isolated").read_text(encoding="ascii").strip() == marker, "Mismatched world marker")
    policy_path = server / "mtb/policy.json"
    require(policy_path.resolve() == policy_path, "Indirect server policy")
    policy = json.loads(policy_path.read_bytes())
    require(policy["instance"] == marker and policy["port"] == int(props["server-port"])
            and policy["profile"] in ("forge", "gtnh"), "Wrong MTB instance, profile or port")
    identities(policy)
    return policy


def identities(policy):
    actors = [a["id"] for a in policy["actors"] if "real_client" in a["kinds"]]
    require(len(actors) == len(set(actors)) and PLAYER in actors and set(actors) <= set(PLAYERS),
            "Expected viewer and optionally viewer2 as the only private client identities")
    return [{"uuid": str(USERS[name]), "name": name} for name in PLAYERS if name in actors]


def roster_matches(roster, expected):
    return isinstance(roster, list) and len(roster) == len(expected) and all(row in roster for row in expected)


def pair(args):
    require(args.offline_test_user, "Opt in to the private offline test identity")
    server = isolated(args.server)
    props = properties(server)
    policy = server_profile(server, props)
    guard = server / "supervisor/owner.lock"
    require(guard.parent.resolve() == guard.parent and guard.parent.is_dir(), "Missing private supervisor")
    with guard.open("xb") as lock:
        try:
            configure_viewer(server, props, policy)
        finally:
            lock.close()
            guard.unlink()


def configure_viewer(server, props, policy):
    restored = re.fullmatch(r"[a-f0-9]{64}", policy.get("snapshot", ""))
    require((restored or not (server / "MTB_Test/level.dat").exists()) and not (server / "mtb/status.json").exists()
            and not (server / "supervisor/last-stop.json").exists() and not (server / "supervisor/process.json").exists(),
            "Use a fresh, stopped, never-started isolated server")
    roster = server / "whitelist.json"
    expected = identities(policy)
    require(not roster.is_symlink() and roster.resolve() == roster, "Indirect whitelist")
    prior = json.loads(roster.read_bytes()) if roster.exists() else []
    require(prior == [] or roster_matches(prior, expected), "Refusing to overwrite other users")
    require(props.get("online-mode") in {"true", "false"}, "Expected online-mode")
    config = server / "server.properties"
    old = config.read_text(encoding="latin-1")
    new, count = re.subn(r"(?m)^online-mode=(?:true|false)$", "online-mode=false", old)
    require(count == 1, "Ambiguous account mode")
    # Publish the whitelist first, then switch the explicitly isolated test copy only.
    for target, text in [(roster, json.dumps(expected)), (config, new)]:
        tmp = target.with_name(".mtb-pair-" + uuid.uuid4().hex)
        with tmp.open("x", encoding="latin-1", newline="\n") as out:
            out.write(text)
        tmp.replace(target)
    print(f"Private offline roster {expected} for 127.0.0.1:{props['server-port']}")


def profile(game: Path):
    mode = (game / ".mtb-client").read_text(encoding="ascii")
    platform_file = game / ".mtb-platform"
    target = platform_file.read_text(encoding="ascii") if platform_file.exists() else "windows"
    require(mode in ("forge", "gtnh") and target in ("linux", "windows"), "Unsupported client")
    return mode, target


def classpath(game: Path, mode: str, target: str):
    cp = []
    natives = set()
    for item in libraries(mode, target):
        file = game / item["path"]
        require(file.resolve() == file and digest(file) == item["sha256"], f"Missing or modified {file.name}")
        if not item.get("extract"):
            cp.append(str(file))
            continue
        with zipfile.ZipFile(file) as z:
            for name in z.namelist():
                if name.lower().endswith(".so" if target == "linux" else ".dll"):
                    native = game / "mtb-natives" / name
                    require(native.resolve() == native and native.read_bytes() == z.read(name),
                            f"Missing or modified {name}")
                    natives.add(name)
    require({p.name for p in (game / "mtb-natives").iterdir()} == natives, "Unexpected native files")
    require(cp[-1].endswith("minecraft-1.7.10-client.jar"), "Missing Minecraft client")
    return (":" if target == "linux" else ";").join(cp)


def check(args):
    game = isolated(args.game)
    mode, target = profile(game)
    classpath(game, mode, target)
    asset = LOCK["assetIndex"]
    index = game / asset["path"]
    require(digest(index) == asset["sha256"], "Unexpected asset index")
    assets = json.loads(index.read_bytes())["objects"]
    for item in assets.values():
        sha = item["hash"]
        require(digest(game / "assets/objects" / sha[:2] / sha, "sha1") == sha, f"Bad asset {sha}")
    if mode == "gtnh":
        require(digest(game / "mtb-gtnh-jvm.json") == LOCK["gtnhJvmSha256"], "Unexpected GTNH launch options")
    print(f"Checked {target} {mode}: {len(assets)} assets, {len(libraries(mode, target))} libraries, no Java launch")


def local_display(env):
    value = env.get("DISPLAY", "")
    require(re.fullmatch(r":\d+(?:\.\d+)?", value), "Provide a private local X display such as :97, no remote display")
    return value


def parse_glx(text: str):
    facts = {}
    for line in text.splitlines():
        name, sep, value = line.strip().partition(":")
        if sep and name in ("direct rendering", "Accelerated", "OpenGL vendor string",
                            "OpenGL renderer string", "OpenGL version string"):
            facts[name] = value.strip()
    renderer = facts.get("OpenGL renderer string")
    require(renderer, "glxinfo did not report an OpenGL renderer")
    software = re.search(r"llvmpipe|softpipe|swrast|lavapipe|swiftshader|software rasterizer", renderer, re.I)
    accelerated = (not software and facts.get("direct rendering") == "Yes" and
                   facts.get("Accelerated", "").lower() == "yes")
    facts["classification"] = "software" if software else "accelerated" if accelerated else "unverified"
    return facts


def check_display(env, require_gpu=False):
    require(sys.platform.startswith("linux") and platform.machine() == "x86_64", "Linux x86_64 required")
    local_display(env)
    info = subprocess.run(["glxinfo", "-B"], capture_output=True, timeout=20,
                          env=dict(env, LC_ALL="C"), encoding="utf-8", errors="replace")
    require(info.returncode == 0, "GLX check failed. Verify this user's private X display and graphics driver.")
    facts = parse_glx(info.stdout)
    print(json.dumps(facts, ensure_ascii=False), flush=True)
    require(not require_gpu or facts["classification"] == "accelerated",
            "Direct accelerated rendering not confirmed. Inspect GLX and the in-game GL_RENDERER separately.")


def process_env(game: Path, target: str, software: bool):
    env = os.environ.copy()
    for key in ("_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "CLASSPATH"):
        env.pop(key, None)
    for key in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME"):
        env[key] = str(game / "mtb-home")
    env["TMPDIR"] = env["TMP"] = env["TEMP"] = str(game / "mtb-tmp")
    if target == "linux":
        env.update(XDG_RUNTIME_DIR=str(game / "mtb-run"), XDG_CACHE_HOME=str(game / "mtb-home/.cache"),
                   XDG_CONFIG_HOME=str(game / "mtb-home/.config"), XDG_DATA_HOME=str(game / "mtb-home/.local/share"),
                   SDL_AUDIODRIVER="dummy", SDL_VIDEODRIVER="x11", ALSOFT_DRIVERS="null")
        env.pop("WAYLAND_DISPLAY", None)
        if software:
            env.update(LIBGL_ALWAYS_SOFTWARE="1", LP_NUM_THREADS="2")
    return env


def launch_spec(args):
    actor = getattr(args, "actor", PLAYER)
    require(actor in PLAYERS, "Only private viewer or viewer2 identities are supported")
    game = isolated(args.game)
    server = isolated(args.server)
    require(game != server and not (game / "saves").is_symlink(), "Use a separate test client")
    mode, target = profile(game)
    props = properties(server)
    policy = server_profile(server, props)
    require(mode == policy["profile"], "Incompatible client and server profiles")
    expected = identities(policy)
    roster = server / "whitelist.json"
    require(props.get("online-mode") == "false" and roster.resolve() == roster
            and roster_matches(json.loads(roster.read_bytes()), expected)
            and actor in {row["name"] for row in expected}, "Unexpected private player identity or roster")
    port = props["server-port"]
    cp = classpath(game, mode, target)
    status = json.loads((server / "mtb/status.json").read_bytes())
    require(status["protocol"] == "1.0" and status["state"] == "READY" and
            abs(time.time() * 1000 - status["heartbeatMs"]) < 15000, "Wait for a live READY server")
    require(status["instance"] == (server / ".mtb-isolated").read_text(encoding="ascii").strip()
            and status["port"] == int(port) and status["world"] == "MTB_Test", "Unexpected handshake")
    session = status["worldSession"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", session), "Invalid session")
    require("client.pose" in status["capabilities"], "Missing server-side client adapter")
    require(identities(status) == expected, "Server handshake did not confirm the private client roster")
    require(any(p.name.lower().endswith(".jar") and has_endpoint(p) for p in (game / "mods").iterdir()),
            "Install the mtb_client JAR on the client")
    java = args.java.resolve(strict=True)
    maximum = heap_mib(mode, "client", getattr(args, "client_heap_mib", None))
    command = [str(java), "-Xms512m", f"-Xmx{maximum}m",
               "-XX:ActiveProcessorCount=3", "-Dfile.encoding=UTF-8", "-Dfml.noGrab=true",
               "-Dfml.readTimeout=180", "-Dlog4j2.formatMsgNoLookups=true",
               "-Dhttp.proxyHost=127.0.0.1", "-Dhttp.proxyPort=1", "-Dhttps.proxyHost=127.0.0.1", "-Dhttps.proxyPort=1",
               "-Duser.home=" + str(game / "mtb-home"), "-Djava.io.tmpdir=" + str(game / "mtb-tmp"),
               "-Djava.library.path=" + str(game / "mtb-natives"),
               "-Dmtb.client.enabled=true", "-Dmtb.client.detachedInput=true", "-Dmtb.client.root=" + str(server / "mtb"),
               "-Dmtb.client.actor=" + actor, "-Dmtb.client.session=" + session,
               "-Dmtb.client.port=" + port, "-Dmtb.client.exitOnDisconnect=true",
               "-Dmtb.client.allowActions=" + str(args.allow_actions).lower(),
               "-Dmtb.client.allowCapture=" + str(args.allow_capture).lower()]
    main = "net.minecraft.launchwrapper.Launch"
    if mode == "gtnh":
        jvm = game / "mtb-gtnh-jvm.json"
        require(digest(jvm) == LOCK["gtnhJvmSha256"], "Unexpected GTNH launch options")
        # Forge 1614 must initialize its play-client latch before spawning the fast
        # local login thread. Let the scoped client endpoint perform a single login.
        command.append("-Dmtb.client.loopbackLogin=true")
        command.extend(json.loads(jvm.read_bytes()))
        main = "com.gtnewhorizons.retrofuturabootstrap.MainStartOnFirstThread"
    command.extend(["-cp", cp, main, "--version", "1.7.10", "--gameDir", str(game),
                    "--assetsDir", str(game / "assets"), "--assetIndex", "1.7.10",
                    "--username", actor, "--uuid", USERS[actor].hex, "--accessToken", "0",
                    "--userType", "legacy", "--userProperties", "{}",
                    "--width", "1024", "--height", "640",
                    *([] if mode=="gtnh" else ["--server", "127.0.0.1", "--port", port]),
                    "--tweakClass", "cpw.mods.fml.common.launcher.FMLTweaker"])
    return game, target, command, process_env(game, target, args.software)


def has_endpoint(file: Path):
    if file.is_symlink() or not file.is_file():
        return False
    with zipfile.ZipFile(file) as z:
        return "mtb/client/ClientMod.class" in z.namelist()


def launch(args):
    game, target, command, env = launch_spec(args)
    if args.require_gpu or args.software:
        require(target == "linux", "GPU preflight and software mode apply only to Linux")
    if args.require_gpu:
        check_display(env, require_gpu=True)
    print(f"Validated isolated client {game}, actor {getattr(args, 'actor', PLAYER)}, private loopback endpoint", flush=True)
    if not args.check_only:
        if target == "linux":
            require(sys.platform.startswith("linux") and platform.machine() == "x86_64", "Linux x86_64 required")
            local_display(env)
            require(os.geteuid() != 0, "Run this isolated client as an unprivileged user")
        else:
            require(os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"), "Windows x64 required")
        return subprocess.run(command, cwd=game, env=env, stdin=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    prep = subs.add_parser("prepare", help="Build a fresh isolated client from owned cached dependencies")
    prep.add_argument("--game", type=Path, required=True)
    prep.add_argument("--cache", type=Path, required=True, action="append", help="Local library and asset cache, repeatable")
    prep.add_argument("--pack", type=Path, help="Optional original GTNH 2.9.3 MultiMC Java 17-26 ZIP")
    prep.add_argument("--platform", choices=("linux", "windows"), default="windows" if os.name == "nt" else "linux")
    prep.add_argument("--fetch-linux-natives", action="store_true", help="Download missing pinned JInput/LWJGL natives only")
    verify = subs.add_parser("check", help="Verify assets and native libraries without starting Java or a server")
    verify.add_argument("--game", type=Path, required=True)
    display = subs.add_parser("display", help="Check an already running Linux X display using glxinfo -B")
    display.add_argument("--require-gpu", action="store_true")
    bind = subs.add_parser("pair", help="Provision the policy's viewer roster before the private server's first start")
    bind.add_argument("--server", required=True, type=Path)
    bind.add_argument("--offline-test-user", action="store_true", required=True,
                      help="Explicitly opt into offline mode in this new whitelisted loopback copy only")
    run = subs.add_parser("launch", help="Connect a prepared, isolated client to the READY loopback server")
    run.add_argument("--game", required=True, type=Path)
    run.add_argument("--server", required=True, type=Path)
    run.add_argument("--java", required=True, type=Path, help="Java 8 for Forge, Java 17+ for GTNH 2.9.3")
    run.add_argument("--client-heap-mib", type=int, help="Client maximum heap in MiB")
    run.add_argument("--actor", choices=PLAYERS, default=PLAYER, help="A viewer enabled by this server's private policy")
    run.add_argument("--allow-actions", action="store_true")
    run.add_argument("--allow-capture", action="store_true")
    renderer = run.add_mutually_exclusive_group()
    renderer.add_argument("--require-gpu", action="store_true", help="Linux GLX hardware preflight before running")
    renderer.add_argument("--software", action="store_true", help="Explicit Linux Mesa software-rendering fallback")
    run.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if args.action == "display":
        return check_display(os.environ, args.require_gpu)
    return {"prepare": prepare, "check": check, "pair": pair, "launch": launch}[args.action](args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.TimeoutExpired) as exc:
        sys.exit(f"MTB client: {exc}")
