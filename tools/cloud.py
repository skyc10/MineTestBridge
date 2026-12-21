"""Run a bounded Linux lab job under an existing shared flock and a private local display.
Pass lab.py options directly. No network service, remote login or package installation.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import shutil
import sys

import lab
from instance import BASE, require, safe


def command(argv, lock, wait, preset):
    if preset == "quick":
        argv = ["--quick", *argv]
    cfg = lab.arguments(argv)
    require(0 <= wait <= 7200, "Lock wait must be 0..7200 seconds")
    require(safe(lock.absolute()).is_file(), "Point --lock at the existing scheduler lock")
    require(not cfg.game or cfg.software or (cfg.vglrun and cfg.renderer),
            "Use --vglrun PATH --renderer MODEL for EGL, or explicitly select --software")
    if cfg.game and cfg.vglrun:
        require(cfg.vglrun.is_file() and os.access(cfg.vglrun,os.X_OK), "VirtualGL wrapper unavailable")
    require(not cfg.peer_game or cfg.game and cfg.peer_game.resolve() != cfg.game.resolve(),
            "Use two independent game directories")
    require(not cfg.peer_game or not cfg.allow_capture, "Use a separate single-user visual job")
    extra = []
    require(not cfg.reconnect or preset == "custom", "Reconnect runs in a separate custom job")
    if preset == "server":
        require(not cfg.game and cfg.writes and not cfg.restore_from, "Fresh server regression requires --writes")
        extra = ["--check-server"]
    elif preset == "visual":
        require(cfg.game and not cfg.peer_game and cfg.allow_capture and cfg.allow_actions and cfg.writes,
                "Visual preset needs one game, --writes, --allow-actions and --allow-capture")
        if lab.instance(cfg.server)[1]["profile"] == "gtnh":
            extra.extend(["--case",str(BASE/"scenarios/client/empty-hand.json")])
        for name in ("chest.json","reject-gui.json,BLOCKED,CAPTURE_PRIVATE","capture.json"):
            extra.extend(["--case",str(BASE/"scenarios/client"/name)])
    elif preset == "duo":
        require(cfg.game and cfg.peer_game and cfg.writes and cfg.allow_actions,
                "Duo needs --game and --peer-game, --writes and --allow-actions")
        for name in ("parallel.json","reject-multiview.json,BLOCKED,CAPTURE_PRIVATE",
                     "parallel-empty.json,BLOCKED,STACK_MISMATCH","parallel-cleanup.json",
                     "parallel-chest.json","parallel-race.json"):
            extra.extend(["--case",str(BASE/"scenarios/client"/name)])
    cmd = ["flock","-w",str(wait),str(lock.absolute())]
    if cfg.game:
        cmd.extend(["xvfb-run","-a","-s","-screen 0 1280x720x24 -nolisten tcp"])
    cmd.extend([sys.executable,"-B","-u",str(BASE/"tools/lab.py"),*extra,*argv])
    return cmd


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False,
                                     epilog="See python3 tools/lab.py --help for the other arguments.")
    parser.add_argument("--lock",type=Path,required=True,help="Existing shared job lock")
    parser.add_argument("--lock-wait",type=int,default=1200)
    parser.add_argument("--preset",choices=["quick","server","visual","duo","custom"],default="custom")
    cfg, argv = parser.parse_known_args()
    require(sys.platform.startswith("linux") and platform.machine()=="x86_64" and os.geteuid()!=0,
            "Run in an unprivileged x86_64 Linux session")
    os.umask(0o077)
    cmd = command(argv, cfg.lock, cfg.lock_wait, cfg.preset)
    for name in ("flock","xvfb-run","Xvfb","xauth") if "xvfb-run" in cmd else ("flock",):
        require(shutil.which(name), "Missing "+name)
    os.execvp(cmd[0],cmd)


if __name__=="__main__":
    main()
