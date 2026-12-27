"""Optional same-user channel for the systemd USB runtime. No file or shell commands."""

import json
import os
import stat
import subprocess
import time
from pathlib import Path

from . import devices
from .control import RELOAD, Messages, choice, preview


SEARCHING = "Looking for a panel"
# A panel that works says so every BEAT seconds, by dating its record.
BEAT = 5
STALE = 20
COUNTERS = (
    "clock", "began", "pictures", "sent", "bytes", "late", "reconnects", "sensors", "target",
)
STATES = ("starting", "showing", "sleeping", "retrying")


def folder():
    root = Path(os.environ["XDG_RUNTIME_DIR"]) / "scry88"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022 and info.st_mode & 0o077:
        # Another program made it first, readable for others. Nobody else could write to it.
        root.chmod(0o700)
        info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("Unsafe Scry88 runtime directory")
    return root


def draft():
    """Where a design waits for its preview on the panel."""
    return folder() / "preview.yaml"


def endpoint(pid):
    return folder() / f"display-{int(pid)}.fifo"


def record(pid):
    return folder() / f"display-{int(pid)}.json"


def check(data):
    """Accept only a known, small set of plain values."""
    if not (
        isinstance(data, dict)
        and data.get("state") in STATES
        and all(isinstance(data.get(k), str) for k in ("page", "detail", "problem"))
        and type(data.get("scheduled")) is bool
        and isinstance(data.get("request", ""), str)
        and data.get("reason", "") in ("", "schedule", "rule", "manual")
        and isinstance(data.get("why", ""), str)
        and data.get("private", "") in ("", "chosen", "locked", "unknown")
        and data.get("safe", "") in ("", "damaged", "stopped")
        and type(data.get("reloads")) is int
        and type(data.get("level")) in (int, type(None))
    ):
        raise ValueError("Invalid panel status")
    alerts = data.get("alerts", [])
    if not (
        isinstance(alerts, list)
        and len(alerts) <= 4
        and all(
            isinstance(a, dict)
            and isinstance(a.get("name"), str)
            and len(a["name"]) <= 40
            and a.get("level") in ("info", "warning", "critical")
            and type(a.get("dismissed")) is bool
            for a in alerts
        )
    ):
        raise ValueError("Invalid panel alerts")
    counters = data.get("counters")
    if counters is not None and not (
        isinstance(counters, dict)
        and set(counters) == set(COUNTERS)
        and all(type(v) in (int, float) and 0 <= v < 1e18 for v in counters.values())
    ):
        raise ValueError("Invalid panel counters")
    return data


def report(pid):
    """What a runtime last said it was doing, or None if it does not say."""
    try:
        if not Path(f"/proc/{int(pid)}").exists():
            return None
        fd = os.open(record(pid), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
            ):
                return None
            # Dated with the clock that stops during sleep. See Channel.beat.
            age = time.monotonic() - info.st_mtime
            return check(json.loads(f.read(16384))) | {"stale": age > STALE}
    except (OSError, ValueError, KeyError, RecursionError):
        return None


def channels():
    """Runtimes that are alive now. Cheap enough to check every second."""
    try:
        return {
            path.name
            for path in folder().glob("display-*.fifo")
            if Path("/proc", path.stem.partition("-")[2]).exists()
        }
    except (OSError, ValueError, KeyError):
        return set()


def valid(info):
    return (
        stat.S_ISFIFO(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
    )


class Channel(Messages):
    def __init__(self):
        self.path = endpoint(os.getpid())
        os.mkfifo(self.path, 0o600)
        self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
        self.record = record(os.getpid())
        self.record.unlink(missing_ok=True)

    def poll(self):
        try:
            data = os.read(self.fd, 256)
        except BlockingIOError:
            return
        if not self.take(data):
            self.pending = b""

    def status(self, record):
        try:
            devices.save(self.record, json.dumps(record))
            self.beat()
        except OSError:
            # The display matters more than reporting on it.
            self.record.unlink(missing_ok=True)

    def beat(self):
        """Say the panel still works, without writing the record again."""
        now = time.monotonic_ns()
        try:
            os.utime(self.record, ns=(now, now))
        except OSError:
            pass

    def close(self):
        os.close(self.fd)
        self.record.unlink(missing_ok=True)
        self.path.unlink(missing_ok=True)


def connect():
    if not os.getenv("INVOCATION_ID") or not os.getenv("XDG_RUNTIME_DIR"):
        return None
    try:
        return Channel()
    except (OSError, ValueError):
        return None


def port(pid):
    """Find which panel a runtime holds open. It chooses one by itself at start."""
    nodes = {node: key for key, node, _ in devices.discover()}
    for link in Path(f"/proc/{pid}/fd").iterdir():
        try:
            key = nodes.get(os.readlink(link))
        except OSError:
            continue
        if key:
            return key
    return SEARCHING


def active(unit="scry88.service"):
    """Only attach to the running, named user service with a private channel."""
    if not os.getenv("XDG_RUNTIME_DIR"):
        return None
    try:
        pid = int(
            subprocess.check_output(
                [
                    "/usr/bin/systemctl",
                    "--user",
                    "show",
                    unit,
                    "-p",
                    "MainPID",
                    "--value",
                ],
                timeout=1,
                stderr=subprocess.DEVNULL,
            )
        )
        if pid <= 0 or not valid(endpoint(pid).lstat()):
            return None
        args = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
        if "--usb" in args and "--display" in args:
            return pid, args[args.index("--display") + 1], port(pid)
        if "--usb" in args:
            return pid, args[args.index("run") + 1], port(pid)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def send(pid, value):
    if (
        value not in ("auto", "measure", "dismiss")
        and value not in {str(n) for n in range(101)}
        and not RELOAD.fullmatch(value.encode())
        and choice(value.encode()) is None
        and preview(value.encode()) is None
    ):
        raise ValueError("Invalid display control")
    path = endpoint(pid)
    if not valid(path.lstat()):
        raise ValueError("The panel restarted. Choose Check again on the Panel page.")
    fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if not valid(os.fstat(fd)):
            raise ValueError("Invalid display channel")
        os.write(fd, (value + "\n").encode("ascii"))
    finally:
        os.close(fd)
