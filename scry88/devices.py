"""Read-only discovery, launch arguments and opt-in XDG login preferences."""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

PORT = re.compile(r"[0-9]+-[0-9]+(?:\.[0-9]+)*")
LAUNCH = Path(__file__).resolve().with_name("launch.py")
MARKER = "X-Scry88-Managed=true"


def discover(root=Path("/sys/bus/usb/devices")):
    devices = []
    for dev in sorted(root.glob("*")):
        if not PORT.fullmatch(dev.name):
            continue
        try:
            if (dev / "idVendor").read_text().strip() != "1cbe" or (
                dev / "idProduct"
            ).read_text().strip() != "a088":
                continue
            node = "/dev/bus/usb/%03d/%03d" % (
                int((dev / "busnum").read_text()),
                int((dev / "devnum").read_text()),
            )
            driver = Path(str(dev) + ":1.0") / "driver"
            state = (
                "Interface in use"
                if driver.exists()
                else "Access available"
                if os.access(node, os.R_OK | os.W_OK)
                else "Permission needed"
            )
            devices.append((dev.name, node, state))
        except (OSError, ValueError):
            continue
    return devices


def config():
    return Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")


def startup():
    return config() / "autostart/scry88.desktop"


def preferences():
    try:
        prefs = json.loads((config() / "scry88/manager.json").read_text())
        if (
            isinstance(prefs, dict)
            and type(prefs.get("resume", False)) is bool
            and all(isinstance(prefs.get(k), str) for k in ("profile", "port"))
        ):
            return prefs
    except (ValueError, OSError):
        pass
    return {"profile": "", "port": ""}


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def set_aside(path, read):
    """Before a save replaces a file that cannot be read, keep it beside the new one."""
    try:
        read()
    except FileNotFoundError:
        return
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        names = [path.with_name(f"{path.name}.unreadable{n}") for n in ("", *range(2, 10))]
        os.replace(path, next((n for n in names if not n.exists()), names[-1]))


def remember(path, port, resume=False):
    save(
        config() / "scry88/manager.json",
        json.dumps({"profile": str(path), "port": port, "resume": resume}),
    )


def login_enabled():
    path = startup()
    return (
        path.is_file()
        and not path.is_symlink()
        and MARKER in path.read_text().splitlines()
    )


def set_startup(enabled):
    path = startup()
    if path.is_symlink() or (
        path.exists() and MARKER not in path.read_text().splitlines()
    ):
        raise ValueError(
            "An unrelated login launcher already exists. It was left unchanged."
        )
    if not enabled:
        path.unlink(missing_ok=True)
        return
    args = [sys.executable, str(LAUNCH)]
    if any(any(c in arg for c in '\n\r"\\$`%') for arg in args):
        raise ValueError("Use a simple installation path for login startup.")
    save(
        path,
        f"""[Desktop Entry]
Type=Application
Name=Scry88
Exec="{args[0]}" -I "{args[1]}" tray
Icon=scry88
Terminal=false
{MARKER}
""",
    )
