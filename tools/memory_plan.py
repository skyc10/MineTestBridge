"""Plan local MTB JVM heaps. Read-only and independent of Minecraft, SSH and the job lock."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

MIB = 1024 * 1024
HEAPS = {"forge": {"server": 1536, "client": 2048}, "gtnh": {"server": 5900, "client": 5120}}


def heap_mib(profile, role, value=None):
    """Integer heap size only. Keep the existing launcher defaults and minimum (-Xms)."""
    if profile not in HEAPS or role not in HEAPS[profile]:
        raise ValueError("Invalid heap profile or role")
    default = HEAPS[profile][role]
    if value is None:
        return default
    floor = 256 if role=="server" else 512
    if type(value) is not int or not floor <= value <= 2**31-1:
        raise ValueError(f"{role} heap must be a whole number of MiB and at least {floor}")
    return value


def _read_number(file):
    value = file.read_text(encoding="ascii").strip()
    if value == "max":
        return None
    if not value.isdecimal():
        raise ValueError("Non-numeric memory counter")
    return int(value)


def measure(proc=Path("/proc"), cgroups=Path("/sys/fs/cgroup")):
    """Use visible Linux memory and the tightest visible cgroup v2 ancestor headroom.

    Deliberately do not count swap or assume the cgroup's file cache can be reclaimed.
    Systems without /proc are reported as unknown, never as having infinite memory.
    """
    info = {"unit":"MiB", "available":None, "source":"unavailable"}
    try:
        lines = (proc/"meminfo").read_text(encoding="ascii").splitlines()
        values = {row[0].rstrip(":"):int(row[1])//1024 for row in map(str.split,lines)
                  if len(row)==3 and row[0] in ("MemTotal:","MemAvailable:") and row[2]=="kB"
                  and row[1].isdecimal()}
        if "MemTotal" in values:
            info["total"] = values["MemTotal"]
        if "MemAvailable" in values:
            info.update(available=min(values.values()),memAvailable=values["MemAvailable"],source="meminfo")
    except (OSError,ValueError):
        pass
    paths = [cgroups]
    try:
        rows = (proc/"self/cgroup").read_text(encoding="utf-8").splitlines()
        name = next((row[3:] for row in rows if row.startswith("0::/")), None)
        if name is not None:
            components = name.split("/")[1:]
            if not any(item in (".","..") or "\\" in item or ":" in item for item in components):
                for part in components:
                    if part:
                        paths.append(paths[-1]/part)
    except (OSError,ValueError):
        pass
    headroom = []
    for path in paths:
        try:
            ceiling = _read_number(path/"memory.max")
        except FileNotFoundError:
            continue
        except (OSError,ValueError):
            info["incompleteCgroup"] = True
            continue
        if ceiling is None:
            continue
        try:
            current = _read_number(path/"memory.current")
            if current is None:
                raise ValueError("No current memory usage")
            headroom.append((max(0,ceiling-current)//MIB, ceiling//MIB, current//MIB))
        except (OSError,ValueError):
            info["incompleteCgroup"] = True
    if headroom:
        available, maximum, current = min(headroom)
        info.update(cgroupHeadroom=available,cgroupMax=maximum,cgroupCurrent=current)
        if info["available"] is None or available < info["available"]:
            info.update(available=available,source="cgroup-v2")
    if info.get("incompleteCgroup"):
        info.update(available=None,source="unavailable")
    return info


def plan(profile, clients, *, server_heap_mib=None, client_heap_mib=None, reserve_mib=None, reading=None):
    if type(clients) is not int or clients not in (0,1,2):
        raise ValueError("Expected 0, 1 or 2 isolated clients")
    if not clients and client_heap_mib is not None:
        raise ValueError("Client heap requested for server-only job")
    if reserve_mib is not None and (type(reserve_mib) is not int or reserve_mib<0):
        raise ValueError("Reserve must be a non-negative integer in MiB")
    server = heap_mib(profile,"server",server_heap_mib)
    client = heap_mib(profile,"client",client_heap_mib) if clients else 0
    data = measure() if reading is None else reading
    available = data["available"]
    heaps = server + client*clients
    required = heaps + (reserve_mib or 0)
    margin = None if available is None else available-required
    return {"profile":profile, "clients":clients, "serverHeapMiB":server, "perClientHeapMiB":client,
            "totalHeapMiB":heaps, "reserveMiB":reserve_mib, "requiredMiB":required,
            "measurement":data, "marginMiB":margin, "enforced":reserve_mib is not None,
            "decision":"UNKNOWN" if margin is None else ("FITS" if margin >= 0 else "SHORTFALL")}


def options(parser):
    parser.add_argument("--server-heap-mib",type=int,help="Server maximum heap in MiB")
    parser.add_argument("--client-heap-mib",type=int,help="Maximum heap in MiB for each isolated client")
    parser.add_argument("--reserve-mib",type=int,help="Do not launch unless all heaps plus this reserve fit")


def for_lab(args,profile):
    return plan(profile, int(bool(args.game)) + int(bool(args.peer_game)),
                server_heap_mib=args.server_heap_mib, client_heap_mib=args.client_heap_mib,
                reserve_mib=args.reserve_mib)


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--profile",choices=HEAPS,required=True)
    parser.add_argument("--clients",choices=(0,1,2),type=int,default=0)
    options(parser)
    args = parser.parse_args()
    try:
        result = plan(**vars(args))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result,sort_keys=True))
    if result["enforced"] and result["decision"]!="FITS":
        raise SystemExit(3)


if __name__=="__main__":
    main()
