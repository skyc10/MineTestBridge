"""Seal or copy one dedicated blank Forge probe. No process launch or remote access."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
import uuid
import zipfile

import instance as inst
from instance import FORGE, MC, WORLD, require, safe, sha


KIND = "mtb-cold-forge-v1"
ROSTERS = ("ops.json", "whitelist.json", "usercache.json", "banned-players.json", "banned-ips.json")
PROPERTIES = {
    "server-ip": "127.0.0.1", "level-name": WORLD, "level-type": "FLAT", "level-seed": "74321242",
    "generate-structures": "false", "white-list": "true", "online-mode": "true",
    "enable-query": "false", "enable-rcon": "false", "enable-command-block": "false",
    "spawn-protection": "0", "view-distance": "4", "spawn-npcs": "false", "spawn-animals": "false",
    "spawn-monsters": "false", "snooper-enabled": "false", "allow-flight": "true", "pvp": "false",
    "max-players": "4", "difficulty": "0", "gamemode": "0", "motd": "MTB isolated local tests",
}


def direct(path):
    """Reject redirected parents as well as symlink, junction and hard-linked leaves."""
    path = path.absolute()
    require(".." not in path.parts, "Unsafe parent traversal")
    for parent in reversed(path.parents):
        safe(parent)
    safe(path)
    require(path.is_dir() or path.stat().st_nlink == 1, "Hard-linked file")
    return path


def new_file(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(data if isinstance(data, str) else json.dumps(data, indent=2) + "\n")


def files(directory):
    """Inventory before recursion so an indirect directory is never descended."""
    for path in sorted(directory.iterdir()):
        safe(path)
        if path.is_dir():
            yield from files(path)
        else:
            require(path.stat().st_nlink == 1, "Hard-linked input")
            yield path


def archive_inputs(pack):
    require(sha(direct(pack)) == inst.PIN, "Expected pinned 2.9.3 dedicated server archive")
    inputs = {}
    with zipfile.ZipFile(pack) as archive:
        for item in archive.infolist():
            name = item.filename
            if item.is_dir() or not (name in (FORGE, MC) or name.startswith("libraries/")):
                continue
            require(name not in inputs and "\\" not in name and ":" not in name
                    and not set(name.split("/")) & {"", ".", ".."}, "Invalid library path")
            with archive.open(item) as stream:
                inputs[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return inputs


def read(path):
    return json.loads(direct(path).read_bytes())


def probe(root):
    _, policy = inst.instance(root)
    require(policy["profile"] == "forge" and policy["writes"] is False and "snapshot" not in policy
            and policy["packSha256"] == inst.PIN, "Require a fresh non-writable Forge source")
    props = inst.settings(root, policy)
    require(all(props.get(key) == value for key, value in PROPERTIES.items()),
            "Source must use the blank Forge test settings")
    for name in ROSTERS:
        require(read(root / name) == [], "Unexpected player or permission data")
    require({p.name for p in (root / "mtb").iterdir()} == {"policy.json"},
            "Source contains bridge state or pending requests")
    require(not list(files(safe(root / "mods"))), "Source contains mods")
    control = root / "supervisor"
    stop = read(control / "last-stop.json")
    idle = read(control / "idle.json")
    require(stop["instance"] == policy["instance"] and stop["clean"] is True
            and type(stop["exitCode"]) is int and stop["exitCode"] == 0
            and 0 < stop["startMs"] < stop["stopMs"] and re.fullmatch(r"[0-9]+\.log", stop["log"]),
            "Require a clean supervised shutdown")
    require(idle["kind"] == "uninstalled" and idle["profile"] == "forge" and idle["snapshot"] is None
            and idle["mods"] == {} and idle["runDirectories"] == 0 and idle["ready"] is False
            and idle["count"] > 0 and len(idle["samples"]) == idle["count"],
            "Require an uninstalled idle probe")
    require(direct(control / "stop").is_file() and {p.name for p in control.iterdir()} == {
        "owner.lock", "stop", "idle.json", "last-stop.json", stop["log"]},
        "Source has a process record, multiple launches or unexpected supervisor state")
    log = direct(control / stop["log"]).read_bytes()
    require(all(s in log for s in (b"Done (", b"Stopping server", b"Saving chunks"))
            and not any(s in log for s in (b"joined the game", b"MTB_READY", b"MTB_DISABLED",
                                           b"MTB_REFUSED", b"logged in with entity id")),
            "Unexpected source lifecycle")
    return policy, stop


def world_inputs(root, stop):
    world = root / WORLD
    result = {}
    for path in files(safe(world)):
        name = path.relative_to(world).as_posix()
        if name in (".mtb-isolated", "session.lock", "level.dat_old"):
            continue
        if re.fullmatch(r"(?:DIM-?1/)?forcedchunks\.dat", name):
            # Forge 1614 persists an uncompressed empty NBT list even without tickets.
            with path.open("rb") as stream:
                require(stream.read(23) == b"\x0a\x00\x00\x09\x00\x0aTicketList" + bytes(6),
                        "Unexpected Forge chunk tickets")
            continue
        require(name == "level.dat" or re.fullmatch(
            r"(?:DIM-?1/)?(?:region/r\.-?[0-9]+\.-?[0-9]+\.mca|data/villages(?:_end|_nether)?\.dat)", name),
            "Unexpected world file, player data or chunk tickets")
        require(path.stat().st_mtime_ns // 1_000_000 <= stop["stopMs"], "World changed after stop")
        result[WORLD + "/" + name] = sha(path)
    require(any(k.startswith(WORLD + "/region/") for k in result), "No saved overworld regions")
    with gzip.open(world / "level.dat", "rb") as stream:
        data = stream.read(8 * 1024**2)
    require(data.startswith(b"\x0a") and len(data) < 8 * 1024**2 and b"\x00\x06Player" not in data
            and b"\x00\x0aRandomSeed" + (74321242).to_bytes(8, "big") in data,
            "Expected blank dedicated level metadata and test seed")
    return result


def inventory(root):
    policy, stop = probe(root)
    for path in root.iterdir():
        safe(path)
        require(path.name not in (".mtb-client.lock", "owner.lock", "process.json"),
                "Unexpected process or lock")
    install = {name: sha(direct(root / name)) for name in (FORGE, MC)}
    for file in files(safe(root / "libraries")):
        install[file.relative_to(root).as_posix()] = sha(file)
    require(len(install) > 2, "Missing libraries")
    evidence = {name: sha(direct(root / name)) for name in
                ("mtb/policy.json", "supervisor/last-stop.json", "supervisor/idle.json",
                 "supervisor/" + stop["log"], "server.properties", "eula.txt",
                 ".mtb-isolated", WORLD + "/.mtb-isolated")}
    return {"kind": KIND, "packSha256": inst.PIN, "port": policy["port"], "evidence": evidence,
            "install": install, "world": world_inputs(root, stop)}


def sibling(root, path):
    target = path.absolute()
    require(target.parent == root.parent and target != root and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", target.name)
            and not os.path.lexists(target), "Choose a fresh sibling path outside the source")
    return target


def seal(source, pack, out):
    root = direct(source)
    output = sibling(root, out)
    expected = archive_inputs(pack)
    with inst.lock(root):
        saved = inventory(root)
        require(saved["install"] == expected, "Installed Forge files differ from original archive")
        with output.open("x", encoding="utf-8") as stream:
            json.dump(saved, stream, sort_keys=True, indent=2)
    return {"kind": KIND, "sha256": sha(output), "worldFiles": len(saved["world"]),
            "installFiles": len(expected), "serverStarted": False}


def initialize(target, port, writable, digest):
    for folder in ("mods", "mtb", "tmp", "home", "supervisor"):
        (target / folder).mkdir(mode=0o700)
    for roster in ROSTERS:
        new_file(target / roster, [])
    identity = str(uuid.uuid4())
    policy = {"instance": identity, "port": port, "profile": "forge", "writes": writable,
              "bounds": {"min": [-2048, 5, -2048], "max": [2047, 245, 2047]}, "limits": inst.LIMITS,
              "packSha256": inst.PIN, "coldSeal": digest,
              "actors": [{"id": role, "kinds": ["server_actor"], "write": writable and role != "observer"}
                         for role in ("alice", "bob", "observer")],
              "writable": ["minecraft:stone", "minecraft:chest", "minecraft:stained_glass"] if writable else []}
    new_file(target / WORLD / ".mtb-isolated", identity + "\n")
    new_file(target / "mtb/policy.json", policy)
    new_file(target / "eula.txt", "eula=true\n")
    new_file(target / "server.properties", f"server-port={port}\n" +
             "".join(f"{key}={value}\n" for key, value in PROPERTIES.items()))
    inst.settings(target, policy)
    return identity


def clone(source, target, manifest, digest, port, *, eula_accepted=False, allow_writes=False):
    start = time.monotonic_ns()
    require(eula_accepted, "Operator acceptance required, see https://aka.ms/MinecraftEULA")
    root = direct(source)
    target = sibling(root, target)
    require(manifest.absolute().parent == root.parent, "Use a sibling seal")
    data = direct(manifest).read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, "Wrong trusted seal digest")
    expected = json.loads(data)
    with inst.lock(root):
        saved = inventory(root)
        require(saved == expected, "Cold source differs from seal")
        require(port != saved["port"], "Choose a different port")
        check = inst.launch_checks.port_check(port, 0)
        target.mkdir(mode=0o700)
        inputs = {**saved["install"], **saved["world"]}
        total = 0
        for name in inputs:
            src, dst = safe(root / name), target / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            safe(dst.parent)
            with src.open("rb") as reader, dst.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            total += dst.stat().st_size
        require(inventory(root) == saved, "Source changed during copy")
        require({p.relative_to(target).as_posix(): sha(p) for p in files(safe(target))} == inputs,
                "Cold copy differs from seal")
        identity = initialize(target, port, allow_writes, digest)
        receipt = {"kind": KIND, "sealSha256": digest, "portCheck": check,
                   "files": len(inputs), "bytes": total, "writes": allow_writes, "serverStarted": False,
                   "durationMs": (time.monotonic_ns() - start) // 1_000_000,
                   "policySha256": sha(target / "mtb/policy.json")}
        new_file(target / "supervisor/cold.json", receipt)
        # Publish only after all checks. A partial target cannot pass instance.instance().
        with (target / ".mtb-isolated").open("x", encoding="ascii") as output:
            output.write(identity + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    p = commands.add_parser("seal")
    p.add_argument("source", type=Path)
    p.add_argument("--pack", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("clone")
    p.add_argument("source", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--seal", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--eula-accepted", action="store_true", required=True)
    p.add_argument("--allow-writes", action="store_true")
    args = parser.parse_args()
    if args.action == "seal":
        receipt = seal(args.source, args.pack, args.out)
    else:
        receipt = clone(args.source, args.target, args.seal, args.sha256, args.port,
                        eula_accepted=args.eula_accepted, allow_writes=args.allow_writes)
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
