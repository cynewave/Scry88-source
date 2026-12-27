"""Discovery only maps IDs to trusted local providers, never to user-supplied paths."""

import fcntl
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import clocks, extras, feeds, levels, playing, styles, terminal, units

BASE = {
    "cpu": "CPU · total usage",
    "memory": "RAM · usage",
    "disk": "Storage · root usage",
    "time": "Local clock",
    "date": "Calendar date",
    "datetime": "Date and time",
    "text": "Custom text",
    "uptime": "System uptime",
}
# Labels widgets start with. The first is used, the others appear in older themes.
CAPTIONS = {
    "cpu": ("CPU LOAD", "CPU", "PROCESSOR", "CPU HISTORY", "CPU TRACE", "TOTAL USAGE"),
    "memory": ("MEMORY", "USAGE"),
    "disk": ("STORAGE", "DISK", "ROOT DISK", "ROOT USAGE"),
    "time": ("TIME", "LOCAL TIME", "LOCAL CLOCK"),
    "date": ("TODAY", "CALENDAR DATE"),
    "datetime": ("NOW",),
    "text": ("Your text", "New widget"),
    "uptime": ("UPTIME", "SYSTEM UPTIME"),
    "playing": ("NOW PLAYING",),
    "levels": ("SOUND",),
    "calendar": ("",),
    "reminders": ("REMINDERS",),
    "cores": ("CORES",),
    "top": ("BUSY PROGRAMS",),
    "power.measured": ("MEASURED POWER",),
    "gpu0.load": ("GPU LOAD", "GPU", "GPU HISTORY", "GPU TRACE"),
}
SOURCE_PATTERN = r"(?:cpu[0-9]{1,4}|disk\.[a-zA-Z0-9_-]{1,48}|gpu[0-9]{1,2}\.(?:load|temperature|vram|power|fan)|hw\.[a-z0-9_-]{1,48}\.[0-9]{1,3}\.(?:temp|fan|power)[0-9]{1,4}|net\.[a-zA-Z0-9_-]{1,32}\.(?:rx|tx)|" + clocks.PATTERN + "|" + extras.PATTERN + "|" + feeds.PATTERN + ")"
NVIDIA = Path("/usr/bin/nvidia-smi")
# Starting nvidia-smi is the costliest reading. Loading its library instead would
# hold about 25 MB for as long as the panel runs.
NVIDIA_SECONDS = 3
# How long drawing may wait for it, and how old its last answer may get.
NVIDIA_WAIT = 0.3
NVIDIA_STALE = 6
PCI = Path("/sys/bus/pci/drivers/nvidia")
DRM = Path("/sys/class/drm")
MOUNTS = Path("/proc/self/mountinfo")
FILESYSTEMS = set("bcachefs btrfs exfat ext2 ext3 ext4 f2fs fuseblk ntfs ntfs3 vfat xfs zfs".split())


def failure(exc):
    if isinstance(exc, PermissionError):
        return "Access denied"
    if isinstance(exc, FileNotFoundError):
        return "Missing"
    if isinstance(exc, ValueError):
        return "Invalid"
    return "Unavailable"


def text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


# Set by a display that shares the computer with others: a file they all read.
SHARED = None


def nvidia():
    """Readings of all NVIDIA cards. Several displays start the tool once for all of them."""
    if not NVIDIA.is_file():
        return []
    if not SHARED:
        return ask_nvidia()
    fd = os.open(SHARED, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "r+") as f:
        # Whoever comes second waits for the first, at most as long as the tool may take.
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            data = json.loads(f.read(65536))
            if 0 <= time.monotonic() - data["when"] < NVIDIA_SECONDS - 0.5:
                return [[str(v) for v in row] for row in data["rows"] if len(row) == 8]
        except (ValueError, TypeError, KeyError):
            pass
        rows = ask_nvidia()
        f.seek(0)
        f.truncate()
        json.dump({"when": time.monotonic(), "rows": rows}, f)
        return rows


def ask_nvidia():
    try:
        rows = subprocess.check_output(
            [
                str(NVIDIA),
                "--query-gpu=index,name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,fan.speed",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
            stderr=subprocess.DEVNULL,
        )
        return [r.split(", ") for r in rows.splitlines() if len(r.split(", ")) == 8]
    except PermissionError:
        raise
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return []


def asleep():
    """True if every NVIDIA card has switched itself off, as in many laptops. Asking would wake it."""
    states = [text(d / "power/runtime_status") for d in PCI.glob("[0-9a-f]*:*")]
    return bool(states) and all(s == "suspended" for s in states)


class Query:
    """One nvidia-smi run in its own thread, so a stuck driver cannot stop the panel.

    At most one runs in the whole program, even if it never ends."""

    running = threading.Lock()

    def __init__(self, now):
        self.began = now
        self.rows, self.error, self.ended = [], None, None
        self.done = threading.Event()
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            self.rows = nvidia()
        except PermissionError:
            self.error = "Access denied"
        finally:
            self.ended = time.monotonic()
            Query.running.release()
            self.done.set()


def cards():
    """AMD and Intel graphics, from files every user can read."""
    found = []
    for card in sorted(DRM.glob("card[0-9]*")):
        if not card.name[4:].isdecimal():
            continue
        device = card / "device"
        brand = {"0x1002": "AMD", "0x8086": "Intel"}.get(text(device / "vendor"))
        if not brand:
            continue
        files = {}
        for key, choices in {
            "busy": ["device/gpu_busy_percent"],
            "idle": [
                "gt/gt0/rc6_residency_ms",
                "device/tile0/gt0/gtidle/idle_residency_ms",
            ],
            "used": ["device/mem_info_vram_used"],
            "total": ["device/mem_info_vram_total"],
            "temperature": ["device/hwmon/hwmon*/temp1_input"],
            "power": [
                "device/hwmon/hwmon*/power1_average",
                "device/hwmon/hwmon*/power1_input",
            ],
            "fan": ["device/hwmon/hwmon*/pwm1"],
        }.items():
            path = next((p for c in choices for p in sorted(card.glob(c))), None)
            if path and text(path):
                files[key] = path
        found.append((brand, files))
    return found


def drives():
    """Mounted local drives other than the root. IDs use only the folder's own name."""
    found = {}
    seen = set()
    for line in text(MOUNTS).splitlines():
        left, _, right = line.partition(" - ")
        fields, source = left.split(), right.split()
        if len(fields) < 5 or len(source) < 2 or source[0] not in FILESYSTEMS:
            continue
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
        if mount == "/":
            seen.add(source[1])
            continue
        if source[1] in seen or mount.startswith(("/boot", "/efi", "/snap/", "/var/")):
            continue
        seen.add(source[1])
        name = re.sub("[^a-zA-Z0-9_-]", "_", Path(mount).name)[:44]
        key, n = name, 1
        while key in found:
            n += 1
            key = f"{name}_{n}"
        found[key] = mount
    return found


def usage(path):
    stats = os.statvfs(path)
    used = stats.f_blocks - stats.f_bfree
    return round(100 * used / max(1, used + stats.f_bavail))


def cpus():
    result = {}
    for line in text(Path("/proc/stat")).splitlines():
        if not line.startswith("cpu"):
            break
        key, *v = line.split()
        nums = list(map(int, v[:8]))
        result[key] = (sum(nums), nums[3] + nums[4])
    return result


def caption(source, names):
    """A short label that says what a reading is."""
    if source in CAPTIONS:
        return CAPTIONS[source][0]
    name = names.get(source, source)
    if clocks.known(source):
        # A city, or what is counted.
        first, _, rest = clocks.title(source).partition(" · ")
        name = rest if first == "World clock" else first if first == "Countdown" else f"{first} {rest}".strip()
    elif m := re.fullmatch(r"cpu(\d+)", source):
        name = f"core {m[1]}"
    elif m := re.fullmatch(r"gpu(\d+)\.(\w+)", source):
        card = "GPU" if m[1] == "0" else f"GPU {m[1]}"
        what = {"temperature": "temp"}.get(m[2], m[2])
        name = "VRAM" if source == "gpu0.vram" else f"{card} {what}"
    elif m := re.fullmatch(r"hw\.([^.]+)\.(\d+)\.(temp|fan|power)(\d+)", source):
        what = name.partition(" · ")[2].removesuffix(f" ({m[3]}{m[4]})")
        if what in ("", m[3] + m[4]):
            what = m[3] if m[4] == "1" else f"{m[3]} {m[4]}"
        elif m[3] not in what.lower():
            what += " " + m[3]
        name = m[1] + (f" {int(m[2]) + 1}" if m[2] != "0" else "") + " " + what
    else:
        name = name.removesuffix(" usage").replace(" · ", " ")
    name = "".join(c for c in name.replace("_", " ") if c.isprintable())
    return name.upper()[:64]


def connected(source):
    """Whether this is a real network connection that is in use, not a virtual one."""
    folder = Path("/sys/class/net", source.split(".")[1])
    try:
        return (folder / "device").exists() and (folder / "operstate").read_text().strip() == "up"
    except OSError:
        return False


def automatic(label, source, names):
    """Whether a label is still a default, not something the user typed."""
    old = names.get(source, source).split(" · ")[-1].upper()[:64]
    return label in (caption(source, names), old, *CAPTIONS.get(source, ()))


class Names(dict):
    """What this computer can show. World clocks and countdowns are endless, so they are not all listed."""

    def __contains__(self, key):
        return dict.__contains__(self, key) or clocks.known(key)

    def __missing__(self, key):
        if clocks.known(key):
            return clocks.title(key)
        raise KeyError(key)


class Sensors:
    def __init__(self, basic=False, graphics=True):
        """basic leaves out graphics cards, drives and hardware monitors.

        Without graphics, NVIDIA cards are left alone until prepare() finds a use for them."""
        self.basic = basic
        self.graphics = graphics
        self.previous = cpus()
        self.rates = {}
        self.gpus = []
        self.rows = []
        self.next_gpu = 0
        self.gpu_sampled = self.gpu_error = self.query = None
        self.gpu_wait = 2.5
        self.terminal = terminal.Feed()
        self.playing = playing.Feed()
        self.levels = levels.Feed()
        self.clocks = clocks.Feed()
        self.extras = extras.Extras()
        self.feeds = feeds.Feed()
        self.discover()

    def prepare(self, needs):
        """Look for NVIDIA cards once something that shows one needs it."""
        if not self.graphics and any(n.startswith("gpu") or n == "power.measured" for n in needs):
            self.graphics = True
            self.discover()

    def discover(self):
        self.names = Names(BASE)
        self.names.update(clocks.names())
        self.files = {}
        self.cards = {}
        self.units = units.load()
        self.drives = {} if self.basic else drives()
        for key, mount in self.drives.items():
            self.names["disk." + key] = f"Storage · {mount} usage"
        if not self.basic:
            self.names.update(self.extras.names(self.drives))
            self.names.update(self.feeds.names())
        for key in self.previous:
            if key != "cpu":
                self.names[key] = f"CPU · core {key[3:]} usage"
        if self.basic:
            return
        counts = {}
        for folder in sorted(
            Path("/sys/class/hwmon").glob("hwmon*"), key=lambda d: str(d.resolve())
        ):
            device = re.sub("[^a-z0-9_-]", "_", text(folder / "name").lower())[:48]
            if not device:
                continue
            index = counts.get(device, 0)
            counts[device] = index + 1
            for path in sorted(folder.glob("*_input")):
                attr = path.name[:-6]
                if not re.fullmatch("(temp|fan|power)[0-9]{1,4}", attr):
                    continue
                key = f"hw.{device}.{index}.{attr}"
                label = text(folder / (attr + "_label")) or attr
                self.names[key] = f"{device} #{index + 1} · {label} ({attr})"
                self.files[key] = path
        for interface in sorted(Path("/sys/class/net").glob("*")):
            if interface.name == "lo" or not re.fullmatch(
                "[a-zA-Z0-9_-]{1,32}", interface.name
            ):
                continue
            for side, name in [("rx", "download"), ("tx", "upload")]:
                key = f"net.{interface.name}.{side}"
                self.files[key] = interface / "statistics" / (side + "_bytes")
                self.names[key] = f"{interface.name} · {name}"
        if self.graphics:
            self.poll_nvidia(time.monotonic())
        # Keep known cards if one query fails, so that numbering stays stable.
        self.gpus = [r[:2] for r in self.rows if r[0].isdecimal()] or self.gpus
        for index, name in self.gpus:
            for kind in ["load", "temperature", "vram", "power", "fan"]:
                self.names[f"gpu{index}.{kind}"] = (
                    f"GPU {index} · {name} · {kind.upper()}"
                )
        first = max((int(index) for index, _ in self.gpus), default=-1) + 1
        for index, (brand, files) in enumerate(cards(), first):
            self.cards[index] = files
            for kind, needed in [
                ("load", {"busy"}),
                ("load", {"idle"}),
                ("temperature", {"temperature"}),
                ("vram", {"used", "total"}),
                ("power", {"power"}),
                ("fan", {"fan"}),
            ]:
                if needed <= files.keys():
                    self.names[f"gpu{index}.{kind}"] = (
                        f"GPU {index} · {brand} · {kind.upper()}"
                    )
        if any(".power" in k and not k.startswith("battery") for k in self.names):
            self.names["power.measured"] = "Power · sum of measured parts, not the whole computer"

    def poll_nvidia(self, now):
        # The first look may wake a sleeping card, to learn its name. Later ones let it sleep.
        if self.query is None and now >= self.next_gpu and not (self.gpus and asleep()):
            if Query.running.acquire(blocking=False):
                self.query = Query(now)
                self.query.done.wait(self.gpu_wait)
        query = self.query
        if query and query.done.is_set():
            self.rows, self.gpu_error = query.rows, query.error
            self.gpu_sampled = query.ended
            self.next_gpu = query.began + NVIDIA_SECONDS
            self.query = None
            # Wait again only for a tool that answers quickly.
            quick = query.ended - query.began < NVIDIA_WAIT
            self.gpu_wait = NVIDIA_WAIT if quick else 0
        elif query:
            self.gpu_wait = 0
        if self.gpu_sampled is None or now - self.gpu_sampled > NVIDIA_STALE:
            self.rows = []

    def card(self, index, wanted, now, health=None):
        """Readings for one AMD or Intel card, in the same form as NVIDIA ones."""
        files = self.cards[index]

        def read(key):
            return int(files[key].read_text().strip())

        def load():
            if "busy" in files:
                return read("busy")
            idle = read("idle")
            last = self.rates.get(files["idle"])
            self.rates[files["idle"]] = (idle, now)
            if not last or now <= last[1]:
                raise ValueError("A second reading is needed")
            return max(0, min(100, round(100 - (idle - last[0]) / (now - last[1]) / 10)))

        readings = {
            "load": load,
            "vram": lambda: round(100 * read("used") / read("total")),
            "temperature": lambda: units.temperature(
                read("temperature") / 1000, self.units["fahrenheit"], 0
            ),
            "power": lambda: f"{round(read('power') / 1e6)} W",
            "fan": lambda: round(read("fan") / 2.55),
        }
        for kind, reading in readings.items():
            key = f"gpu{index}.{kind}"
            if key in wanted and key in self.names:
                try:
                    yield key, reading()
                except (OSError, ValueError, ZeroDivisionError, OverflowError) as exc:
                    if kind == "load" and "idle" in files and isinstance(exc, OSError):
                        self.rates.pop(files["idle"], None)
                    if health is not None:
                        health[key] = failure(exc)

    def browser_sample(self):
        """Attach diagnostics only to the editor's all-sensor request."""
        health = {}
        started = time.monotonic()
        values = self.sample(health=health)
        values["_health"] = health
        values["_sampled"] = started
        # A cached NVIDIA result can predate the current editor batch.
        values["_provider_times"] = {
            f"gpu{index}": self.gpu_sampled for index, _ in self.gpus
        }
        return values

    def sample(self, wanted=None, *, health=None):
        wanted = set(self.names if wanted is None else wanted)
        if "cores" in wanted:
            wanted |= {k for k in self.previous if k != "cpu"}
        if "power.measured" in wanted:
            parts = [k for k in self.names if re.fullmatch(r"gpu\d+\.power|hw\.(?!amdgpu|i915|xe\.|nouveau).+\.power\d+", k)]
            wanted |= set(parts)
        current = cpus() if any(k.startswith("cpu") for k in wanted) else {}
        now = datetime.now()
        values = dict(time=units.clock(now, self.units["clock"]), date=now.strftime("%a %d %b"))
        values["datetime"] = units.SPLIT.join((values["time"], values["date"]))
        for key in current.keys() & self.previous.keys() & wanted:
            total, idle = current[key]
            old, rest = self.previous[key]
            if total > old:
                values[key] = max(
                    0, min(100, round(100 * (1 - (idle - rest) / (total - old))))
                )
        if current:
            self.previous = current
        if "memory" in wanted:
            mem = {
                s.split(":")[0]: int(s.split()[1])
                for s in text(Path("/proc/meminfo")).splitlines()
            }
            if mem.get("MemTotal") and "MemAvailable" in mem:
                values["memory"] = round(
                    100 * (1 - mem["MemAvailable"] / mem["MemTotal"])
                )
        if "disk" in wanted:
            try:
                disk = shutil.disk_usage("/")
                values["disk"] = round(100 * disk.used / disk.total)
            except (OSError, ZeroDivisionError) as exc:
                if health is not None:
                    health["disk"] = failure(exc)
        for key, mount in self.drives.items():
            if "disk." + key in wanted:
                try:
                    values["disk." + key] = usage(mount)
                except OSError as exc:
                    if health is not None:
                        health["disk." + key] = failure(exc)
        if "uptime" in wanted:
            uptime = text(Path("/proc/uptime"))
            if uptime:
                minutes = int(float(uptime.split()[0]) // 60)
                values["uptime"] = f"{minutes // 60}h {minutes % 60:02d}m"
        if "terminal" in wanted:
            values["terminal"] = self.terminal.read()
        t = time.monotonic()
        for key in wanted & self.files.keys():
            try:
                value = int(self.files[key].read_text().strip())
                if key.startswith("net."):
                    last = self.rates.get(key)
                    self.rates[key] = (value, t)
                    if last and value >= last[0] and t > last[1]:
                        values[key] = (
                            f"{(value - last[0]) / (t - last[1]) / 1e6:.2f} MB/s"
                        )
                    elif health is not None:
                        health[key] = "Sampling"
                elif ".temp" in key:
                    values[key] = units.temperature(
                        value / 1000, self.units["fahrenheit"]
                    )
                elif ".fan" in key:
                    values[key] = f"{value} RPM"
                else:
                    values[key] = f"{value / 1e6:.1f} W"
            except (OSError, ValueError, OverflowError) as exc:
                self.rates.pop(key, None)
                if health is not None:
                    health[key] = failure(exc)
        for index in self.cards:
            values.update(self.card(index, wanted, t, health))
        if any(s.startswith(f"gpu{index}.") for index, _ in self.gpus for s in wanted):
            self.poll_nvidia(t)
            if health is not None and self.gpu_error:
                for index, _ in self.gpus:
                    for source in wanted:
                        if source.startswith(f"gpu{index}."):
                            health[source] = self.gpu_error
            for idx, _, load, temp, used, total, power, fan in self.rows:
                for key, raw, unit in [
                    ("load", load, ""),
                    ("temperature", temp, "°C"),
                    ("power", power, " W"),
                    ("fan", fan, ""),
                    ("vram", used, ""),
                ]:
                    try:
                        val = round(
                            100 * float(raw) / float(total)
                            if key == "vram"
                            else float(raw)
                        )
                        if key == "temperature":
                            val = units.temperature(val, self.units["fahrenheit"], 0)
                            unit = ""
                        values[f"gpu{idx}.{key}"] = f"{val}{unit}" if unit else val
                    except (ValueError, OverflowError, ZeroDivisionError):
                        if health is not None:
                            reason = raw.strip("[] ").casefold()
                            if key == "vram" and not total.isdecimal():
                                reason = total.strip("[] ").casefold()
                            health[f"gpu{idx}.{key}"] = {
                                "not supported": "Unsupported",
                                "n/a": "Unavailable",
                                "no permission": "Access denied",
                                "insufficient permissions": "Access denied",
                            }.get(reason, "Invalid")
        if "power.measured" in wanted:
            watts = [styles.number(k, values.get(k)) for k in parts]
            if any(w is not None for w in watts):
                values["power.measured"] = f"{sum(w or 0 for w in watts):.0f} W"
        values.update(self.clocks.sample(wanted, self.units["clock"]))
        values.update(self.extras.sample(wanted, values))
        values.update(self.feeds.sample(wanted))
        return values
