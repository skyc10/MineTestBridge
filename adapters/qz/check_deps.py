"""Verify optional Qz dependencies. Network access is opt-in and limited to pinned releases."""
import argparse
import hashlib
import io
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import zipfile


HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "deps.lock.json").read_bytes())
CACHE = HERE.parents[1] / ".local/qz"
ARCHIVE = next(iter(LOCK["archives"]))
RELEASE = {
    "qz_architect-0.1.0-beta3.jar": ("QuanhuZeYu/Qz-Architect-Minecraft", "0.1.0-beta3"),
    "qz_architect-0.1.0-beta2.jar": ("QuanhuZeYu/Qz-Architect-Minecraft", "0.1.0-beta2"),
    "+unimixins-all-1.7.10-0.3.1.jar": ("LegacyModdingMC/UniMixins", "0.3.1"),
    ARCHIVE: ("QuanhuZeYu/Qz-UILib", "5.0.0-beta7"),
    "qz_uilib_compat-1.0.0-beta4.jar": ("QuanhuZeYu/Qz-UILib-Compat", "1.0.0-beta4"),
    "qz_architect_gtnh-0.1.0-beta2.jar": ("QuanhuZeYu/Qz-Architect-GTNH", "0.1.0-beta2"),
    "qz_architect_building-0.1.0-beta2.jar": ("QuanhuZeYu/Qz-Architect-GTNH", "0.1.0-beta2"),
}
LIMIT = 96 * 1024**2


def verify_bytes(name, data, digest):
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Bad size or SHA-256 for {name}")


def download(name, digest):
    repo, tag = RELEASE[name]
    url = f"https://github.com/{repo}/releases/download/{tag}/{quote(name)}"
    with urlopen(Request(url, headers={"User-Agent": "MineTestBridge-Qz"}), timeout=120) as stream:
        data = stream.read(LIMIT + 1)
    verify_bytes(name, data, digest)
    return data


def fetch_missing(folder, *, lwjgl3=False, extensions=False, historical=False):
    """Cache only the required release artifacts. Never install to a running mods directory."""
    wanted = dict(LOCK["base"])
    for selected, key in ((lwjgl3, "lwjgl3"), (extensions, "extensions"), (historical, "historicalReader")):
        if selected:
            wanted.update(LOCK[key])
    archive = None
    for rel, digest in wanted.items():
        file = folder / rel
        if file.exists():
            verify_bytes(rel, file.read_bytes(), digest)
            continue
        if rel.startswith("uilib/"):
            if archive is None:
                cached = folder / ARCHIVE
                digest_zip = LOCK["archives"][ARCHIVE]
                archive = cached.read_bytes() if cached.is_file() else download(ARCHIVE, digest_zip)
                verify_bytes(ARCHIVE, archive, digest_zip)
            with zipfile.ZipFile(io.BytesIO(archive)) as bundle, bundle.open(file.name) as src:
                data = src.read(LIMIT + 1)
        else:
            data = download(rel, digest)
        verify_bytes(rel, data, digest)
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("xb") as out:
            out.write(data)


def compile_paths():
    """Only vetted Qz and UILib classes belong on the optional adapter's compile classpath."""
    for name, digest in LOCK["base"].items():
        if name.startswith("+"):
            continue
        path = CACHE / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing {name}. Run python adapters/qz/check_deps.py --fetch")
        verify_bytes(name, path.read_bytes(), digest)
        yield path


def check(folder, *, installed=False, lwjgl3=False, extensions=False, historical=False):
    expected = dict(LOCK["base"])
    if installed:
        # Optional components that are already installed also need a verified identity,
        # even if the current test does not require the entire extension group.
        for group in ("lwjgl3", "extensions"):
            expected.update({rel: wanted for rel, wanted in LOCK[group].items()
                             if (folder / Path(rel).name).is_file()})
    if lwjgl3:
        expected.update(LOCK["lwjgl3"])
    if extensions:
        expected.update(LOCK["extensions"])
    if historical:
        if installed:
            raise ValueError("The historical host belongs outside the live mods folder")
        expected.update(LOCK["historicalReader"])
    report = {}
    for rel, wanted in expected.items():
        name = Path(rel).name
        candidate = folder / (name if installed else rel)
        if not candidate.is_file():
            raise ValueError(f"Missing dependency {name}")
        with candidate.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != wanted:
            raise ValueError(f"Wrong SHA-256 for {name} ({actual})")
        report[name] = actual
    if installed:
        for path in folder.glob("*.jar"):
            if path.name.lower().startswith(("qz_architect-", "qz_uilib-", "+unimixins-all-",
                                             "qz_architect_gtnh-", "qz_architect_building-", "qz_uilib_compat-")):
                if path.name not in report:
                    raise ValueError(f"Unexpected or duplicate Qz runtime {path.name}")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--cache", type=Path, default=CACHE)
    source.add_argument("--installed", type=Path, help="Check all base JARs in one isolated mods folder")
    parser.add_argument("--fetch", action="store_true", help="Download missing release files to .local/qz")
    parser.add_argument("--lwjgl3", action="store_true", help="Also require Compat, e.g. for GTNH")
    parser.add_argument("--extensions", action="store_true", help="Also require both optional beta2 extensions")
    parser.add_argument("--historical", action="store_true", help="Also require the historical offline beta2 reader")
    args = parser.parse_args()
    if args.fetch:
        if args.installed or args.cache.resolve() != CACHE.resolve():
            parser.error("--fetch writes only to the project-local .local/qz dependency cache")
        fetch_missing(CACHE, lwjgl3=args.lwjgl3, extensions=args.extensions, historical=args.historical)
    print(json.dumps(check(args.installed or args.cache, installed=bool(args.installed), lwjgl3=args.lwjgl3,
                           extensions=args.extensions, historical=args.historical), indent=2))
