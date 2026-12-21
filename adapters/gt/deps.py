"""Check compile-only GT5U dependencies. Network access is explicit and hash pinned."""
import argparse
from hashlib import sha256
from pathlib import Path
import tempfile
import zipfile
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / ".local" / "gt" / "deps"
# Repository, release version, asset name, local filename, official SHA-256.
LOCK = (
    ("GTNH-pack", "2.9.3", "mods/appliedenergistics2-rv3-beta-1104-GTNH.jar",
     "appliedenergistics2-rv3-beta-1104-GTNH.jar", "b75e8eef374eb9e0139e72491ab603fd15b1507dd0f856417badef3954081303"),
    ("GT5-Unofficial", "5.09.54.279", "gregtech-5.09.54.279-dev.jar",
     "GT5-Unofficial-5.09.54.279-dev.jar", "279cfc87499938a7dc375f04c09a26de5ceaf1bf481e5dbbb785c64e2a9125eb"),
    ("GTNHLib", "0.11.60", "gtnhlib-0.11.60-dev.jar",
     "GTNHLib-0.11.60-dev.jar", "24c5d80ef05833e1367817e77662b1853e926ef21b8a6229edddc124518aee29"),
    ("ModularUI2", "2.3.99-1.7.10", "modularui2-2.3.99-1.7.10-dev.jar",
     "ModularUI2-2.3.99-1.7.10-dev.jar", "0255916cbd0f993172217a308deab5c42676286823531258ccc703f690cf71d0"),
)


def verify(path, expected):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(f"{path.name} SHA-256 mismatch: {digest.hexdigest()}")


def prepare(fetch=False, pack=None):
    for project, version, asset, name, expected in LOCK:
        target = DEST / name
        if not target.is_file() and project == "GTNH-pack":
            if pack is None:
                raise ValueError(f"Run python -B adapters/gt/deps.py --pack PATH_TO_GTNH_SERVER_ZIP for {name}")
            verify(pack, "72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f")
            DEST.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(pack) as archive, tempfile.TemporaryDirectory(dir=DEST) as tmp:
                candidate = Path(tmp) / name
                candidate.write_bytes(archive.read(asset))
                verify(candidate, expected)
                try:
                    target.hardlink_to(candidate)
                except FileExistsError:
                    pass
        elif not target.is_file() and fetch:
            DEST.mkdir(parents=True, exist_ok=True)
            url = f"https://github.com/GTNewHorizons/{project}/releases/download/{version}/{asset}"
            request = Request(url, headers={"User-Agent": "MineTestBridge-GT-dependencies"})
            with tempfile.TemporaryDirectory(dir=DEST) as tmp:
                candidate = Path(tmp) / name
                with urlopen(request, timeout=60) as source, candidate.open("xb") as dest:
                    for part in iter(lambda: source.read(1024 * 1024), b""):
                        if dest.tell() + len(part) > 100 * 1024 * 1024:
                            raise ValueError(f"{name} exceeds size ceiling")
                        dest.write(part)
                verify(candidate, expected)
                # Same volume and exclusive publication. A racing writer cannot be overwritten.
                try:
                    target.hardlink_to(candidate)
                except FileExistsError:
                    pass
        verify(target, expected)
        yield target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="download missing pinned artifacts")
    parser.add_argument("--pack", type=Path, help="Local GTNH 2.9.3 server ZIP for the compile-only AE2 API")
    args = parser.parse_args()
    for jar in prepare(args.fetch, args.pack):
        print(jar.name, "OK")
