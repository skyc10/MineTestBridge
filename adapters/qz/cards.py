"""Offline Qz PNG verification and isolated staging. Never starts Minecraft."""
from __future__ import annotations

import argparse
import base64
import collections
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DEFAULT_FIXTURES = PROJECT / "private/MTB-v1/fixtures"
DEFAULT_QZ = PROJECT / ".local/qz/qz_architect-0.1.0-beta3.jar"
DEFAULT_GSON = PROJECT / ".local/deps/gson-2.2.4.jar"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest_file(root, relative, hashes=None):
    """Only read bounded, regular fixture files matching the independent handoff manifest."""
    path = root / relative
    require(root.resolve() in path.resolve(strict=True).parents and path.is_file() and not redirected(path),
            f"Unsafe fixture {relative}")
    limit = (8 if relative.endswith(".png") else 16) * 1024**2
    require(0 < path.stat().st_size <= limit, f"Invalid size of {relative}")
    data = path.read_bytes()
    if hashes is not None:
        require(hashes.get(relative) == digest(data), f"SHA-256 mismatch for {relative}")
    return data if relative.endswith(".png") else json.loads(data.decode("utf-8-sig"))


def write_exclusive(path, data):
    if path.exists():
        require(path.is_file() and not redirected(path) and path.read_bytes() == data,
                f"Refusing to overwrite {path}")
        return
    with path.open("xb") as stream:
        stream.write(data)


def redirected(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def selected(root, names):
    cards = {}
    files = set()
    hashes = manifest_file(root, "hashes.json")
    for card in manifest_file(root, "index.json", hashes):
        code = card["id"]
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", code), f"Invalid ID {code!r}")
        require(code.casefold() not in cards, f"Duplicate ID {code}")
        name = card["filename"]
        require(re.fullmatch(r'[^/\\:<>|?"*\x00-\x1f]+\.png', name, re.IGNORECASE)
                and not PureWindowsPath(name).is_reserved() and not PureWindowsPath(code).is_reserved(),
                f"Unsafe card name {name}")
        require(name.casefold() not in files, f"Duplicate card filename {name}")
        files.add(name.casefold())
        cards[code.casefold()] = card
    if names:
        require(all(name.casefold() in cards for name in names), "Unknown card")
        cards = {name.casefold(): cards[name.casefold()] for name in names}
    require(cards, "No cards selected")
    for card in cards.values():
        name = f"{card['id']}/original.png"
        manifest_file(root, name, hashes)
        require(hashes[name] == card["sha256"], f"{card['id']} SHA-256 mismatch")
    return list(cards.values())


def compare(root, card, output):
    """Check every decoded position against independent Y,Z,X model runs and the per-card palette."""
    code = card["id"]
    hashes = manifest_file(root, "hashes.json")
    model = manifest_file(root, f"{code}/model.json", hashes)
    mapping = manifest_file(root, f"{code}/mapping.json", hashes)
    reference = manifest_file(root, f"{code}/verification.json", hashes)
    for key in ("sha256", "sizeXYZ", "solid", "preserve"):
        require(output[key] == card[key], f"{code} {key} mismatch")
    for key in ("sha256", "identity", "pages", "records", "preserve"):
        require(output[key] == reference[key], f"{code} reference {key} mismatch")
    require(output["sizeXYZ"] == model["sizeXYZ"], f"{code} model size")
    w, h, length = output["sizeXYZ"]
    decoded = base64.b64decode(output["grid"], validate=True)
    require(len(decoded) == w * h * length, f"{code} grid length")
    palette = [None] + [(t["block"], t["meta"]) for t in output["materials"]]
    require(len(set(palette)) == len(palette), f"{code} ambiguous decoded material")
    reverse = {value: i for i, value in enumerate(palette)}
    expected = bytearray(len(decoded))
    for y, z, x, n, key in model["runs"]:
        require(0 <= y < h and 0 <= z < length and 0 <= x < x+n <= w, f"{code} invalid run")
        entry = mapping[key]
        token = reverse.get((entry["block"], entry["meta"]))
        require(token is not None, f"{code} missing material {key}")
        i = (y * length + z) * w + x
        require(not any(expected[i:i+n]), f"{code} overlapping runs")
        expected[i:i+n] = bytes([token]) * n
    if expected != decoded:
        i = next(i for i, (a, b) in enumerate(zip(expected, decoded)) if a != b)
        xyz = (i % w, i // (w*length), i // w % length)
        raise ValueError(f"{code} first difference {xyz} expected {palette[expected[i]]}"
                         f" actual {palette[decoded[i]]}")
    counts = collections.Counter(decoded)
    require(counts[0] == card["preserve"], f"{code} preserve")
    for token, row in enumerate(output["materials"], start=1):
        require(row["count"] == counts[token], f"{code} material total {token}")
    return {"id": code, "cellsCompared": len(decoded), "verdict": "PASS",
            **{name: value for name, value in output.items() if name != "grid"}}


def verify(root, cards, jar, gson):
    require(jar.is_file() and gson.is_file(), "Provide --jar and --gson")
    cp = os.pathsep.join(map(str, (jar.resolve(), gson.resolve())))
    with tempfile.TemporaryDirectory(prefix="mtb-card-") as work:
        sources = [HERE / "src/main/java/mtb/qz/CardData.java", HERE / "offline/ReadCards.java"]
        subprocess.run(["javac", "--release", "8", "-proc:none", "-encoding", "UTF-8", "-cp", cp,
                        "-d", work, *sources], check=True, timeout=90)
        inputs = [value for card in cards for value in (root / card["id"] / "original.png", card["sha256"])]
        data = subprocess.check_output(["java", "-Xmx384m", "-Dfile.encoding=UTF-8", "-cp", cp + os.pathsep + work,
                                        "mtb.qz.ReadCards", *inputs], timeout=300)
    results = [compare(root, card, json.loads(line))
               for card, line in zip(cards, data.splitlines(), strict=True)]
    return {"mode": "offline_qz_decode", "qzJarSha256": digest(jar.read_bytes()),
            "gsonSha256": digest(gson.read_bytes()), "cards": results,
            "cellsCompared": sum(r["cellsCompared"] for r in results),
            "solid": sum(r["solid"] for r in results),
            "preserve": sum(r["preserve"] for r in results)}


def stage_directory(base, kind):
    base = Path(os.path.abspath(base))
    require(base.is_dir() and not any(redirected(p) for p in (base, *base.parents)),
            "Expected an isolated instance directory with no redirected ancestors")
    marker = base / ".mtb-isolated"
    require(marker.is_file() and not redirected(marker) and marker.stat().st_size <= 48, "Missing .mtb-isolated")
    value = marker.read_text(encoding="ascii").strip()
    identity = uuid.UUID(value)
    require(str(identity) == value and identity.int, "Invalid .mtb-isolated UUID")
    folder = base
    for part in ("mtb-qz" if kind == "server" else "qz-architect", "cards"):
        folder /= part
        folder.mkdir(exist_ok=True)
        require(folder.is_dir() and not redirected(folder), f"Redirected directory {folder}")
    return folder


def stage(root, cards, server, client):
    require(server or client, "Choose --server, --client or both")
    if server and client:
        require(server.resolve() != client.resolve(), "Use separate server and client instances")
    folders = {kind: stage_directory(path, kind)
               for kind, path in (("server", server), ("client", client)) if path}
    hashes = manifest_file(root, "hashes.json")
    for card in cards:
        raw = manifest_file(root, f"{card['id']}/original.png", hashes)
        require(digest(raw) == card["sha256"], "Card changed")
        for kind, directory in folders.items():
            name = card["id"] + ".png" if kind == "server" else card["filename"]
            write_exclusive(directory / name, raw)
    return {"mode": "stage", "sides": list(folders), "cards": [card["id"] for card in cards]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    check = commands.add_parser("verify", help="Compare actual Qz PNG body to model and preserve cells")
    check.add_argument("--jar", type=Path, default=DEFAULT_QZ)
    check.add_argument("--gson", type=Path, default=DEFAULT_GSON)
    check.add_argument("--out", type=Path)
    install = commands.add_parser("stage", help="Copy original cards to stopped MTB instances")
    install.add_argument("--server", type=Path)
    install.add_argument("--client", type=Path)
    for command in (check, install):
        command.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
        command.add_argument("--cards", nargs="+")
    args = parser.parse_args()
    cards = selected(args.fixtures, args.cards)
    if args.action == "verify":
        result = verify(args.fixtures, cards, args.jar, args.gson)
        if args.out:
            write_exclusive(args.out, (json.dumps(result, indent=2) + "\n").encode())
        result["cards"] = len(result["cards"])
    else:
        result = stage(args.fixtures, cards, args.server, args.client)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
