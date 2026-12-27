"""What local media players say they are playing (MPRIS). Read only, and nothing is
downloaded: a cover is shown only if the player offers it as a file."""

import math
import os
import re
import select
import stat
import struct
import subprocess
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageFont

from . import lock, media, styles

PREFIX = "org.mpris.MediaPlayer2."
PLAYER = "[A-Za-z0-9_-]{1,64}"
# Repeats another player, so it would always be there twice.
PROXIES = ("playerctld",)
PLAYERS = 16
EVERY = 1
# A player that does not answer is left alone for a while.
REST = 15
STALE = 5
# Without a reader for this long, everything stops.
UNUSED = 3
COVER = 480
COVERS = 3
COVER_BYTES = 32 << 20
COVER_SECONDS = 6
TEXT = 200
LONGEST = 100 * 3600
RANK = {"Playing": 0, "Paused": 1}


@dataclass(frozen=True)
class Cover:
    key: tuple
    image: object = field(compare=False, repr=False)


@dataclass(frozen=True)
class Track:
    title: str = ""
    artist: str = ""
    album: str = ""
    status: str = "Stopped"
    position: int = 0
    length: int = 0
    cover: object = None
    # A font file for text the usual fonts cannot show, and its index.
    face: object = None
    # Why there is nothing to show.
    problem: str = ""


NOTHING = Track(problem="Nothing playing")
MISSING = Track(problem="Open Setup to add what is missing")


def short(name):
    """The player's part of a bus name, without the number of this run."""
    part = name[len(PREFIX):].split(".")[0]
    return part if re.fullmatch(PLAYER, part) else ""


def clean(value):
    """One line of printable text. Direction marks and control characters go."""
    kept = "".join(c if c.isprintable() else " " for c in str(value)[: TEXT * 4])
    return " ".join(kept.split())[:TEXT]


def seconds(value):
    try:
        value = int(value) / 1e6
    except (TypeError, ValueError, OverflowError):
        return 0
    return value if 0 < value <= LONGEST else 0


@dataclass
class Player:
    name: str
    status: str = "Stopped"
    since: float = 0
    title: str = ""
    artist: str = ""
    album: str = ""
    art: str = ""
    position: float = 0
    length: float = 0
    rate: float = 1
    asked: float = 0
    rest: float = -math.inf

    def update(self, found, now):
        status = str(found.get("PlaybackStatus", ""))
        status = status if status in RANK else "Stopped"
        if status == "Playing" and self.status != "Playing":
            self.since = now
        self.status = status
        info = found.get("Metadata")
        info = info if isinstance(info, dict) else {}
        self.title = clean(info.get("xesam:title", ""))
        artist = info.get("xesam:artist", "")
        self.artist = clean(artist if isinstance(artist, str) else ", ".join(map(str, list(artist)[:4])))
        self.album = clean(info.get("xesam:album", ""))
        art = info.get("mpris:artUrl", "")
        self.art = str(art) if isinstance(art, str) and len(art) <= 4096 else ""
        self.length = seconds(info.get("mpris:length", 0))
        self.position = seconds(found.get("Position", 0))
        try:
            rate = float(found.get("Rate", 1))
        except (TypeError, ValueError):
            rate = 1
        self.rate = rate if 0 < rate <= 16 else 1
        self.asked = now

    def at(self, now):
        moved = max(0, now - self.asked) * self.rate if self.status == "Playing" else 0
        place = self.position + moved
        return int(min(place, self.length) if self.length else place)


def choose(players, wanted=""):
    """The player asked for, or else the one that began playing last. Paused ones follow.

    Equal ones go by name, so the choice never depends on their order."""
    fit = [
        p
        for p in players
        if p.status in RANK and p.title and (not wanted or short(p.name).lower() == wanted.lower())
    ]
    return min(fit, key=lambda p: (RANK[p.status], -p.since, p.name), default=None)


def local(url):
    """The file an address names, or None. Web addresses are never opened."""
    try:
        parts = urlsplit(url)
        if parts.scheme != "file" or parts.netloc not in ("", "localhost") or parts.query or parts.fragment:
            return None
        name = unquote(parts.path, errors="strict")
    except ValueError:
        return None
    return Path(name) if name.startswith("/") and "\0" not in name else None


def decode(path):
    """A square cover from the confined decoder, within fixed limits of size and time."""
    until = time.monotonic() + COVER_SECONDS
    proc = media.isolated(path, [f"widget:{COVER}x{COVER}", "JPEG", "PNG", "WEBP", "GIF"])

    def take(count):
        data = bytearray()
        while len(data) < count:
            if not select.select([proc.stdout], [], [], max(0, until - time.monotonic()))[0]:
                raise ValueError("Cover took too long")
            chunk = os.read(proc.stdout.fileno(), min(65536, count - len(data)))
            if not chunk:
                raise ValueError("Cover could not be read")
            data += chunk
        return bytes(data)

    try:
        width, height, _ = struct.unpack("!IIB", take(9))
        if not (0 < width <= 960 and 0 < height <= 960):
            raise ValueError("Cover has an unexpected size")
        image = Image.frombytes("RGB", (width, height), take(width * height * 3))
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
    side = min(image.size)
    left, top = (width - side) // 2, (height - side) // 2
    box = (left, top, left + side, top + side)
    return image.resize((min(side, COVER),) * 2, Image.Resampling.BILINEAR, box=box)


class Covers:
    """The last few covers, also remembering files that cannot be shown."""

    def __init__(self):
        self.kept = OrderedDict()

    def get(self, url):
        path = local(url)
        if path is None:
            return None
        try:
            info = path.stat()
        except (OSError, ValueError):
            return None
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= COVER_BYTES:
            return None
        key = (str(path), info.st_mtime_ns, info.st_size, info.st_ino)
        if key not in self.kept:
            try:
                self.kept[key] = Cover(key, decode(path))
            except (OSError, ValueError, struct.error, subprocess.SubprocessError):
                self.kept[key] = None
            while len(self.kept) > COVERS:
                self.kept.popitem(last=False)
        self.kept.move_to_end(key)
        return self.kept[key]


class Faces:
    """Find an installed font for letters the bundled choice does not have."""

    def __init__(self):
        self.font = None
        self.known = OrderedDict()

    def lacks(self, text):
        if self.font is None:
            self.font = ImageFont.truetype(styles.FONTS["Sans"] + ".ttf", 16)
            self.none = bytes(self.font.getmask("\U0010fffe"))
        return sorted({c for c in text if ord(c) > 0x24F and bytes(self.font.getmask(c)) == self.none})

    def get(self, text):
        try:
            gone = "".join(self.lacks(text)[:40])
        except (OSError, ValueError):
            return None
        if not gone:
            return None
        if gone not in self.known:
            self.known[gone] = self.find(gone)
            while len(self.known) > 32:
                self.known.popitem(last=False)
        return self.known[gone]

    @staticmethod
    def find(letters):
        try:
            out = subprocess.run(
                ["/usr/bin/fc-match", "-f", "%{file}|%{index}", "sans:charset=" + " ".join(f"{ord(c):x}" for c in letters)],
                capture_output=True, timeout=3, text=True,
                env={k: os.environ[k] for k in ("HOME", "XDG_CACHE_HOME") if k in os.environ},
            ).stdout
            name, _, index = out.partition("|")
            face = (name, int(index) & 0xFFFF)
            ImageFont.truetype(name, 16, index=face[1])
            return face
        except (OSError, ValueError, subprocess.SubprocessError):
            return None


class Feed:
    """Asks the players in a thread of its own, only while someone keeps reading."""

    def __init__(self, connect=lambda: lock.connect(False), clock=time.monotonic):
        self.connect = connect
        self.clock = clock
        self.guard = threading.Lock()
        self.thread = None
        # When each player was last asked for. Several widgets and windows may read.
        self.wishes = {}
        self.known = {}
        self.answer = {}
        self.asked = -math.inf
        self.bus = None
        self.covers = Covers()
        self.faces = Faces()

    def read(self, wanted=("",)):
        """Return a track for every player asked for. "" means choose one."""
        now = self.clock()
        with self.guard:
            wanted = frozenset(wanted)
            self.wishes |= dict.fromkeys(wanted, now)
            if self.thread is None:
                self.thread = threading.Thread(target=self.work, daemon=True)
                self.thread.start()
        fresh = now - self.asked <= STALE
        found = self.answer if fresh else {}
        out = {}
        for name in wanted:
            player, track = found.get(name, (None, NOTHING))
            out[name] = replace(track, position=player.at(now)) if player else track
        return out

    def work(self):
        try:
            while True:
                with self.guard:
                    now = self.clock()
                    self.wishes = {k: t for k, t in self.wishes.items() if now - t <= UNUSED}
                    if not self.wishes:
                        self.thread = None
                        return
                self.poll(self.clock())
                time.sleep(EVERY)
        finally:
            self.drop()
            self.known = {}
            self.answer = {}
            self.covers = Covers()

    def drop(self):
        bus, self.bus = self.bus, None
        try:
            if bus is not None:
                bus.close()
        except Exception:
            pass

    def poll(self, now):
        wanted = frozenset(self.wishes)
        try:
            if self.bus is None:
                self.bus = self.connect()
            names = sorted(
                str(n) for n in self.bus.list_names() if n.startswith(PREFIX) and short(n) not in ("", *PROXIES)
            )[:PLAYERS]
        except ImportError:
            self.answer, self.asked = dict.fromkeys(wanted, (None, MISSING)), self.clock()
            return
        except Exception:
            # The session bus may be gone.
            self.drop()
            return
        self.known = {n: self.known.get(n) or Player(n) for n in names}
        for name, player in self.known.items():
            if "" not in wanted and short(name).lower() not in {w.lower() for w in wanted}:
                continue
            if now < player.rest:
                continue
            try:
                player.update(self.ask(name), self.clock())
            except Exception:
                player.status, player.rest = "Stopped", now + REST
        answer = {}
        for name in wanted:
            p = choose(self.known.values(), name)
            answer[name] = (replace(p), self.track(p)) if p else (None, NOTHING)
        self.answer, self.asked = answer, self.clock()

    def track(self, p):
        return Track(
            p.title, p.artist, p.album, p.status, 0, int(p.length), self.covers.get(p.art),
            self.faces.get(p.title + p.artist + p.album),
        )

    def ask(self, name):
        player = self.bus.get_object(name, "/org/mpris/MediaPlayer2", introspect=False)
        return player.GetAll(
            PREFIX + "Player", dbus_interface="org.freedesktop.DBus.Properties", timeout=1
        )


def names(connect=lambda: lock.connect(False)):
    """Players open now, for the editor's list."""
    try:
        bus = connect()
    except Exception:
        return []
    try:
        found = {short(str(n)) for n in bus.list_names() if n.startswith(PREFIX)}
        return sorted(found - {"", *PROXIES}, key=str.lower)
    except Exception:
        return []
    finally:
        bus.close()
