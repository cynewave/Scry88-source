"""Time-limited, explicitly requested handover with service-manager rollback."""

import os
import subprocess
import sys
from pathlib import Path

from . import devices, profile
from .lianli import jpeg
from .render import Sensors
from .runtime import Page

SYSTEMCTL = "/usr/bin/systemctl"
UNIT = "scry88-trial.service"
SERVICE = "scry88.service"


def serving():
    """True while the normal background display is running."""
    result = subprocess.run(
        [SYSTEMCTL, "--user", "is-active", SERVICE],
        capture_output=True,
        text=True,
        timeout=5,
    )
    return result.stdout.strip() in ("active", "activating", "reloading")


def preflight(path):
    # Validate cumulative cost one page at a time. No USB access.
    plan = profile.Playlist(path)
    sensors = Sensors()
    for file, doc in plan.docs.values():
        page = Page(file, doc)
        try:
            jpeg(page.frame(sensors, 0), doc["rotation"])
        finally:
            page.close()
    return len(plan.docs)


def trial(path, port, seconds, usb=False):
    if not 5 <= seconds <= 300:
        raise ValueError("Trial duration must be 5–300 seconds")
    path = Path(path).resolve()
    count = preflight(path)
    if not usb:
        print(f"Preflight passed for {count} layouts. No USB or service changes.")
        return 0
    if not port or not devices.PORT.fullmatch(port):
        raise ValueError("Choose an explicit topology port for handover")
    if os.geteuid() == 0:
        raise ValueError("Run as the desktop user")
    if not any(
        p == port and os.access(node, os.R_OK | os.W_OK)
        for p, node, _ in devices.discover()
    ):
        raise ValueError("Panel missing or inaccessible on this port")
    paused = serving()
    # The user manager owns cleanup even if our CLI or the runtime dies.
    cmd = [
        "/usr/bin/systemd-run",
        "--user",
        "--wait",
        "--collect",
        "--unit=" + UNIT,
        "--property=Type=exec",
        "--property=RuntimeMaxSec=" + str(seconds + 8),
        "--property=TimeoutStopSec=8s",
        "--property=KillMode=control-group",
        *(
            [
                f"--property=ExecStartPre={SYSTEMCTL} --user stop {SERVICE}",
                f"--property=ExecStopPost={SYSTEMCTL} --user start {SERVICE}",
            ]
            if paused
            else []
        ),
        "--",
        sys.executable,
        "-I",
        str(devices.LAUNCH),
        "run",
        str(path),
        "--usb",
        "--port",
        port,
        "--fail-fast",
        "--seconds",
        str(seconds),
    ]
    try:
        result = subprocess.run(cmd)
    except KeyboardInterrupt:
        subprocess.run([SYSTEMCTL, "--user", "stop", UNIT], timeout=25, check=False)
        raise
    finally:
        if paused and not serving():
            raise RuntimeError(
                "The normal display did not come back. Check systemctl --user status scry88.service"
            )
    print("Trial finished." + (" The normal display is back." if paused else ""))
    return result.returncode
