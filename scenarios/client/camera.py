"""Print an MTB camera scenario for existing stations. This command never contacts a game."""

import argparse
import sys
from pathlib import Path

source = Path(__file__).resolve().parents[2] / "sdk-python"
if source.is_dir():
    sys.path.insert(0, str(source))

from mtb import BridgeError, camera_scenario, canonical
from mtb.protocol import DEVICE
from mtb.store import _new_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--target", nargs=3, type=int, metavar=("X", "Y", "Z"), help="target block")
    group.add_argument("--gt-stage", action="store_true", help="use prepared gt-client/stage.json stations")
    parser.add_argument("--view", action="append", nargs=4, metavar=("NAME", "X", "Y", "Z"),
                        help="repeat for each existing, supported foot location")
    parser.add_argument("--fov", nargs="+", type=int, default=[70], help="integer FOVs in capture order")
    parser.add_argument("--settle-ticks", type=int, default=40)
    parser.add_argument("--frames", type=int, default=20)
    parser.add_argument("--session", default="offline-plan", help="world session, defaults to a placeholder")
    parser.add_argument("--run-id", default="camera")
    parser.add_argument("--request-id", default="views")
    parser.add_argument("--actor", default="viewer")
    parser.add_argument("--out", type=Path, help="new .json file, default UTF-8 stdout")
    args = parser.parse_args()
    if args.gt_stage:
        if args.view:
            parser.error("--gt-stage already supplies the three foot positions")
        target = [100, 120, 100]
        views = {"north": [100, 120, 97], "west": [97, 120, 100], "corner": [98, 120, 98]}
    else:
        if not args.view:
            parser.error("--target requires at least one --view NAME X Y Z")
        target, views = args.target, {}
        for name, *feet in args.view:
            if name in views:
                parser.error("duplicate --view name")
            try:
                views[name] = [int(value) for value in feet]
            except ValueError:
                parser.error("each foot position must contain three integers")
    try:
        scene = camera_scenario(args.session, args.run_id, args.request_id, target, views,
                                actor_id=args.actor, fovs=args.fov, settle_ticks=args.settle_ticks,
                                frames=args.frames)
        data = canonical(scene) + b"\n"
        if args.out:
            path = args.out.absolute()
            if path.suffix.lower() != ".json" or ":" in path.name or DEVICE.fullmatch(path.name.split(".")[0]):
                parser.error("--out requires a new .json file")
            if not _new_file(path, data):
                parser.error("--out already exists")
        else:
            sys.stdout.buffer.write(data)
    except BridgeError as exc:
        parser.error(f"{exc.code} - {exc}")
    except OSError:
        parser.error("cannot write the scenario")


if __name__ == "__main__":
    main()
