"""First-time setup: device access, a starting dashboard and the login service.

Nothing here runs without a request. Existing layouts, profiles and services that
Scry88 did not write are never replaced."""

import importlib.util
from functools import lru_cache
import platform
import shutil
import subprocess
import sys
from pathlib import Path


from . import devices, orient, profile, safety, theme

TEMPLATES = Path(__file__).with_name("templates")
RULE = "70-scry88.rules"
RULES = ("/etc/udev/rules.d", "/usr/lib/udev/rules.d", "/lib/udev/rules.d")
UNIT = "scry88.service"
PACKAGED = Path("/usr/lib/systemd/user") / UNIT
INSTALLED = Path("/usr/lib/scry88/scry88/launch.py")
MARKER = "X-Scry88-Managed"
SYSTEMCTL = "/usr/bin/systemctl"
THEMES = {
    "simple": "Simple",
    "minimal": "Minimal",
    "glass": "Glass",
    "daylight": "Daylight",
    "pastel": "Pastel",
    "neon": "Neon",
    "hud": "HUD",
    "racing": "Racing",
    "retro": "Retro",
    "detailed": "Detailed, 16 widgets",
}
SCENES = {"breakwater": "Breakwater", "stillwater": "Stillwater", "meridian": "Meridian"}
STARTERS = THEMES | SCENES


def starting_layout(name, rotation):
    if name not in STARTERS:
        raise ValueError("Unknown starting theme")
    return orient.turn(theme.read(TEMPLATES / (name + ".yaml")), rotation)


def artwork(name, rotation):
    if name in SCENES:
        side = "landscape" if orient.landscape(rotation) else "portrait"
        return TEMPLATES / f"{name}-{side}.jpg"


@lru_cache(maxsize=6)
def preview_art(name, wide):
    """Decode packaged stills through the normal sandbox, once per gallery size."""
    from . import media

    path = artwork(name, 90 if wide else 0)
    if path:
        try:
            source = media.Background(path, box=(640, 160) if wide else (160, 640), still_only=True)
        except (OSError, ValueError):
            return None
        try:
            return source.frame.copy()
        finally:
            source.close()


# A fixed script. The rule itself arrives on standard input.
GRANT = f"""set -e
umask 022
cat > /etc/udev/rules.d/{RULE}
udevadm control --reload
udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=1cbe --attr-match=idProduct=a088
"""


def dashboard():
    return devices.config() / "scry88/dashboard.scryprofile"


def needed():
    return not dashboard().exists() and not devices.preferences()["profile"]


def rule_installed():
    return any((Path(folder) / RULE).is_file() for folder in RULES)


# What is missing, what it is for, and its package names.
EXTRAS = (
    (
        lambda: Path("/usr/bin/ffmpeg").is_file(),
        "Videos and moving wallpapers",
        {"debian": "ffmpeg", "fedora": "ffmpeg-free", "arch": "ffmpeg"},
    ),
    (
        lambda: found("dbus") and found("gi"),
        "Noticing when your screen turns off or locks, music, and keys for online sources",
        {
            "debian": "python3-dbus python3-gi",
            "fedora": "python3-dbus python3-gobject-base",
            "arch": "python-dbus python-gobject",
        },
    ),
    (
        lambda: found("pyte"),
        "The terminal widget",
        {"debian": "python3-pyte", "fedora": "python3-pyte", "arch": "python-pyte"},
    ),
)
INSTALLERS = {
    "debian": "sudo apt install ",
    "fedora": "sudo dnf install ",
    "arch": "sudo pacman -S ",
}


def found(module):
    return importlib.util.find_spec(module) is not None


def family():
    """Which package names apply here, or "" for other systems."""
    try:
        info = platform.freedesktop_os_release()
    except OSError:
        return ""
    names = [info.get("ID", ""), *info.get("ID_LIKE", "").split()]
    aliases = {"ubuntu": "debian", "rhel": "fedora", "archlinux": "arch"}
    names = [aliases.get(name, name) for name in names]
    return next((name for name in names if name in INSTALLERS), "")


def missing():
    """Optional features that cannot work yet, and a command that adds them."""
    absent = [(use, names) for ready, use, names in EXTRAS if not ready()]
    kind = family()
    # Python packages from the system are invisible inside a virtual environment.
    known = kind and sys.prefix == sys.base_prefix
    command = INSTALLERS[kind] + " ".join(n[kind] for _, n in absent) if absent and known else ""
    return [use for use, _ in absent], command


def grant_access():
    """Install the USB rule through the desktop's own administrator prompt."""
    tool = shutil.which("pkexec")
    if not tool:
        raise ValueError(
            "Administrator prompt unavailable. Copy "
            f"{TEMPLATES / RULE} to /etc/udev/rules.d as root, then reconnect the panel."
        )
    result = subprocess.run(
        [tool, "/bin/sh", "-c", GRANT],
        input=(TEMPLATES / RULE).read_bytes(),
        capture_output=True,
        timeout=180,
    )
    if result.returncode in (126, 127):
        raise ValueError("Permission was not granted. Nothing was changed.")
    if result.returncode:
        raise ValueError(
            "Could not install the USB rule. " + result.stderr.decode(errors="replace")[-200:]
        )


def create(name, rotation, brightness=70):
    """Write a first dashboard. Keep an existing one. Return the profile path."""
    dest = dashboard()
    if dest.exists():
        return dest
    doc = starting_layout(name, rotation)
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    layout = dest.with_name("dashboard.yaml")
    n = 1
    while layout.exists():
        n += 1
        layout = dest.with_name(f"dashboard-{n}.yaml")
    wall = artwork(name, rotation)
    if wall:
        from . import clips, media
        clips.save_all(layout, doc, {}, wall, media.Crop())
    else:
        theme.write(layout, doc)
    theme.write_yaml(
        dest,
        {
            "version": 1,
            "pages": [{"layout": layout.name, "seconds": 60}],
            "brightness": brightness,
        },
    )
    return dest


def control(*args, check=True):
    try:
        result = subprocess.run(
            [SYSTEMCTL, "--user", *args], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(
            "The background service needs systemd. Use Start on the Panel page instead."
        ) from exc
    if check and result.returncode:
        raise ValueError(result.stderr.strip()[-300:] or "The service did not respond.")
    return result.stdout.strip()


def available():
    return Path("/run/systemd/system").is_dir() and Path(SYSTEMCTL).is_file()


def user_unit():
    return devices.config() / "systemd/user" / UNIT


def unit_text(launcher, unit=UNIT):
    args = [sys.executable, str(launcher)]
    if any(c in arg for arg in args for c in "\n\r\"'\\$%"):
        raise ValueError("Use a simple installation path for the background service.")
    return (
        (TEMPLATES / unit)
        .read_text()
        .replace("@EXEC@", f'"{args[0]}" -I "{args[1]}"')
    )


def install_unit(launcher=None):
    """Write a per-user service, unless the system package already provides one."""
    dest = user_unit()
    launcher = Path(launcher or devices.LAUNCH)
    if dest.is_symlink() or (dest.exists() and MARKER not in dest.read_text()):
        raise ValueError(
            f"{dest} was not created by this setup. Rename or remove it, then try again."
        )
    if launcher == INSTALLED and PACKAGED.is_file():
        dest.unlink(missing_ok=True)
    else:
        devices.save(dest, unit_text(launcher))
    control("daemon-reload")


def enable(launcher=None):
    profile.Playlist(dashboard())
    install_unit(launcher)
    control("enable", UNIT)
    control("restart", UNIT)


def disable():
    control("disable", "--now", UNIT)


def state():
    """Return enabled and active flags without raising on other systems."""
    if not available():
        return False, False
    try:
        return (
            control("is-enabled", UNIT, check=False) == "enabled",
            control("is-active", UNIT, check=False) == "active",
        )
    except ValueError:
        return False, False


def command(off=False):
    """Text version of setup for terminals and headless machines."""
    if off:
        disable()
        print("Background display stopped and removed from login.")
        return 0
    panels = devices.discover()
    if not panels:
        print("No supported panel found. Connect it, then run this again.")
    elif all(status == "Permission needed" for _, _, status in panels):
        if rule_installed():
            print("Unplug the panel and connect it again to apply its USB permission.")
        else:
            print("Asking for administrator permission to use the panel…")
            grant_access()
    elif all(status == "Interface in use" for _, _, status in panels) and not state()[1]:
        print("Another program is using the panel. Close it, or the display cannot start.")
    path = create("simple", 90)
    print("Dashboard:", path)
    uses, install = missing()
    for use in uses:
        print("Not available yet:", use)
    if install:
        print("To add:", install)
    try:
        enable()
    except safety.ERRORS as exc:
        print("Background display not started:", exc)
        return 1
    print("The display now starts at login. To undo: scry88 setup --off")
    return 0
