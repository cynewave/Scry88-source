"""Layout-scoped local media permissions and shared widget decoders."""

from collections import OrderedDict
import json
import math
import os
import random
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageDraw

from . import media, render, store, styles, theme

FILES = 500
RETRY = 30
SUFFIXES = {
    "video": {*media.VIDEO, ".gif", ".webp", ".apng"},
    "photo": {".jpg", ".jpeg", ".png", ".webp", ".gif"},
}


@dataclass(frozen=True)
class Reel:
    """Several local files, or everything in a folder, shown one after another."""

    files: tuple = ()
    folder: str = ""
    shuffle: bool = False
    seconds: int = 10
    kind: str = "video"

    def __post_init__(self):
        if not (
            bool(self.files) != bool(self.folder)
            and len(self.files) <= FILES
            and all(
                isinstance(f, str) and Path(f).is_absolute()
                for f in (*self.files, self.folder or "/")
            )
            and type(self.shuffle) is bool
            and type(self.seconds) is int
            and 1 <= self.seconds <= 86400
            and self.kind in SUFFIXES
        ):
            raise ValueError("Invalid playlist")

    @property
    def title(self):
        name = Path(self.folder or self.files[0]).name
        if self.folder or len(self.files) == 1:
            return name
        return f"{name} and {len(self.files) - 1} more"

    def list(self):
        """Files available now, in playing order. A folder is read again each time."""
        if not self.folder:
            return [f for f in self.files if Path(f).is_file()]
        found = []
        try:
            with os.scandir(self.folder) as entries:
                for entry in entries:
                    if (
                        not entry.name.startswith(".")
                        and Path(entry.name).suffix.lower() in SUFFIXES[self.kind]
                        and entry.is_file()
                    ):
                        found.append(entry.path)
        except OSError:
            return []
        # Put "clip 2" before "clip 10".
        found.sort(
            key=lambda f: [
                (0, int(part), "") if part.isdecimal() else (1, 0, part)
                for part in re.split(r"([0-9]+)", Path(f).name.lower())
            ]
        )
        return found[:FILES]


def encode(value):
    if isinstance(value, Reel):
        return dict(
            files=list(value.files),
            folder=value.folder,
            shuffle=value.shuffle,
            seconds=value.seconds,
        )
    return str(Path(value).resolve())


def decode(value, kind):
    """Return a single looping file, a Reel, or None if the entry is not valid."""
    try:
        if kind == "paper":
            path = value.get("still") if isinstance(value, dict) else None
            return path if isinstance(path, str) and Path(path).is_absolute() else None
        if isinstance(value, str):
            if not Path(value).is_absolute():
                return None
            return Reel((value,), kind=kind) if kind == "photo" else value
        return Reel(
            tuple(value["files"]),
            value["folder"],
            value["shuffle"],
            value["seconds"],
            kind,
        )
    except (TypeError, KeyError, ValueError):
        return None


class Show:
    """Play a Reel with one file open at a time. Skip files that cannot be shown.

    Stands in for media.Background."""

    error = ""

    def __init__(self, reel, box=None, volume=0):
        self.reel = reel
        self.loud = volume
        self.path = Path(reel.title)
        self.box = box
        self.current = None
        self.hold = False
        self.last = None
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()
        # Normally well under a second. A slow drive appears when it is ready.
        self.ready.wait(7)

    @property
    def frame(self):
        clip = self.current
        return clip.frame if clip else None

    @property
    def animated(self):
        clip = self.current
        return self.reel.kind == "video" or bool(clip and clip.animated)

    @property
    def updated(self):
        # Stalls are handled here, by moving on.
        return time.monotonic()

    @property
    def paused(self):
        return self.hold

    @paused.setter
    def paused(self, value):
        self.hold = value
        if self.current:
            self.current.paused = value

    @property
    def volume(self):
        return self.loud

    @volume.setter
    def volume(self, value):
        self.loud = value
        if self.current:
            self.current.volume = value

    def work(self):
        while not self.stop.is_set():
            files = self.reel.list()
            if self.reel.shuffle and len(files) > 1:
                random.shuffle(files)
                if files[0] == self.last:
                    files.append(files.pop(0))
            shown = False
            for file in files:
                if self.stop.is_set():
                    return
                if self.play(file, len(files) == 1):
                    shown = True
                    self.last = file
            if not shown:
                self.ready.set()
                self.stop.wait(RETRY)

    def play(self, file, alone):
        if self.current:
            # Keeps its last frame on screen until the next file is ready.
            self.current.close()
        photo = self.reel.kind == "photo"
        try:
            clip = media.Background(
                file, widget=not (photo and self.box), box=self.box, loop=alone, volume=self.loud
            )
        except (ValueError, OSError) as exc:
            print(f"Skipped {Path(file).name}: {exc}", file=sys.stderr, flush=True)
            return False
        with self.lock:
            if self.stop.is_set():
                clip.close()
                return True
            clip.paused = self.hold
            clip.volume = self.loud
            self.current = clip
        self.ready.set()
        video = clip.path.suffix.lower() in media.VIDEO
        now = checked = time.monotonic()
        left = self.reel.seconds
        while not self.stop.wait(0.2 if video and not alone else max(0.05, min(1, left))):
            before, now = now, time.monotonic()
            if clip.error:
                # Never hurry through files that fail right after starting.
                self.stop.wait(1)
                return True
            if self.hold:
                continue
            if clip.finished:
                return True
            if video and now - clip.updated > 65:
                return True
            if alone:
                if self.reel.folder and now - checked > RETRY:
                    checked = now
                    if self.reel.list() != [file]:
                        return True
            elif not video:
                left -= now - before
                if left <= 0:
                    return True
        return True

    def close(self):
        with self.lock:
            self.stop.set()
        if self.current:
            self.current.close()
        self.thread.join(timeout=1)


def player(source, box=None, volume=0):
    if isinstance(source, Reel):
        return Show(source, box, volume)
    return media.Background(source, widget=True, box=box, volume=volume)


def binding(layout):
    key = media.binding(layout)
    return key.parent.parent / "clips" / key.name


def ids(doc):
    return {w["clip"]: w["source"] for w in doc["widgets"] if "clip" in w} | {
        w["paper"]: "paper" for w in doc["widgets"] if "paper" in w
    }


def load(layout, doc):
    if not layout or not ids(doc):
        return {}
    try:
        with binding(layout).open("rb") as f:
            data = json.loads(f.read(16 << 20))
        if isinstance(data, dict):
            found = {k: decode(data.get(k), kind) for k, kind in ids(doc).items()}
            return {k: v for k, v in found.items() if v}
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def packed(doc, paths):
    data = {k: ({"still": encode(paths[k])} if kind == "paper" else encode(paths[k]))
            for k, kind in ids(doc).items() if k in paths}
    return json.dumps(data).encode() if data else None


def save(layout, doc, paths):
    store.commit({binding(layout): packed(doc, paths)})


def save_all(layout, doc, paths, wall, crop):
    """A dashboard is its layout and its private links to pictures and videos."""
    theme.validate(doc)
    store.commit(
        {
            binding(layout): packed(doc, paths),
            media.binding(layout): media.packed(wall, crop),
            Path(layout): theme.encode(doc),
        }
    )


class Paper:
    """One isolated still decode with a bounded cache shared by different framings."""

    def __init__(self, path):
        self.path = path
        self.image = media.Background(path, widget=True, still_only=True).frame
        self.prepared = None
        self.cached = OrderedDict()
        self.pixels = 0
        self.limit = 262144

    def trim(self, space):
        while self.pixels > space:
            _, old = self.cached.popitem(last=False)
            self.pixels -= math.prod(old.size)

    def fit(self, size, rect, radius, alpha, crop=media.Crop()):
        key = size, rect, radius, alpha, crop
        if key in self.cached:
            self.cached.move_to_end(key)
            return self.cached[key]
        if self.prepared == (size, crop) or (self.image.size == size and crop == media.Crop()):
            fitted = self.image.copy()
        else:
            fitted = media.compose(self.image, size, crop)
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).rounded_rectangle(rect, radius, fill=alpha)
        fitted.putalpha(mask)
        pixels = math.prod(size)
        if pixels <= self.limit:
            self.trim(self.limit - pixels)
            self.cached[key] = fitted
            self.pixels += pixels
        return fitted


def stamp(file):
    """How a file or playlist looks from outside, to notice when it appears or changes."""
    if isinstance(file, Reel):
        file = file.folder or file.files[0]
    try:
        info = os.stat(file)
        return info.st_mtime_ns, info.st_size, info.st_ino
    except OSError:
        return None


class Players:
    """With fit, decode at the largest size shown. Use only for fixed layouts.
    Without audible, videos are silent whatever the layout says."""

    def __init__(self, fit=False, audible=False):
        self.fit = fit
        self.audible = audible
        self.preview_ids = set()
        self.papers = {}
        self.bad_papers = {}
        self.paths = {}
        self.active = {}
        self.errors = {}
        self.lost = {}  # What failed: the file, how it looked, and if it played before
        self.levels = {}

    def merge(self, layout, doc):
        # Preserve undo bindings without letting an imported ID claim a local file.
        incoming = load(layout, doc)
        for key in ids(doc):
            target = key
            if key in self.paths and self.paths[key] != incoming.get(key):
                target = uuid4().hex
                for w in doc["widgets"]:
                    if w.get("paper") == key:
                        w["paper"] = target
                    if w.get("clip") == key:
                        w["clip"] = target
            if key in incoming:
                self.paths[target] = incoming[key]

    def sync(self, doc, whole=None):
        """whole has every widget that may appear later, so a shared video fits them all."""
        self.sync_papers(doc, whole)
        wanted = {
            self.paths[w["clip"]]
            for w in doc["widgets"]
            if not w.get("hidden") and w.get("clip") in self.paths
        }
        for path in self.active.keys() - wanted:
            self.active.pop(path).close()
        for path in self.errors.keys() - wanted:
            del self.errors[path]
            self.lost.pop(path, None)
        loud = {path: self.volume(path, doc) for path in wanted}
        for path in wanted & self.active.keys():
            # Sound is decoded only on request, so turning it on opens the file again.
            if loud[path] and not self.levels.get(path):
                self.active.pop(path).close()
            else:
                self.active[path].volume = loud[path]
        self.levels = loud
        for path in wanted - self.active.keys() - self.errors.keys():
            try:
                self.active[path] = player(
                    path, self.box(path, whole or doc) if self.fit else None, loud[path]
                )
            except (ValueError, OSError) as exc:
                self.fail(path, str(exc))

    def sync_papers(self, doc, whole=None):
        wanted = {w["paper"] for w in doc["widgets"] if w.get("paper") in self.paths
                  and not w.get("hidden") and w.get("background_opacity")}
        for cache in (self.papers, self.bad_papers):
            for key in cache.keys() - wanted:
                del cache[key]
                self.lost.pop(key, None)
        for key in wanted:
            path = self.paths[key]
            if self.bad_papers.get(key) == path and key not in self.papers:
                continue
            if key in self.papers and self.papers[key].path == path:
                continue
            self.papers.pop(key, None)
            self.bad_papers.pop(key, None)
            self.lost.pop(key, None)
            try:
                paper = Paper(path)
                if self.fit:
                    # A fixed layout can discard pixels outside a single shared crop.
                    frames = {((w["width"], w["height"]), media.paper_crop(w))
                              for w in (whole or doc)["widgets"] if w.get("paper") == key}
                    if len(frames) == 1:
                        size, crop = frames.pop()
                        if math.prod(size) < math.prod(paper.image.size):
                            paper.image = media.compose(paper.image, size, crop)
                            paper.prepared = size, crop
                self.papers[key] = paper
            except (OSError, ValueError):
                self.bad_papers[key] = path
                self.lost[key] = path, stamp(path), False
                print("Widget background unavailable. Using fill color.", file=sys.stderr)

        # Split the existing 16 MiB fitted-image budget across visible images.
        # Allow a shared picture to cache up to one full panel of different crops.
        for paper in self.papers.values():
            paper.limit = min(480 * 1920, 262144 * theme.MAX_PAPERS // len(self.papers))
            paper.trim(paper.limit)

    def volume(self, path, doc):
        """A video shown twice plays once, at the louder setting."""
        if not self.audible and not self.preview_ids:
            return 0
        found = [0]
        for w in doc["widgets"]:
            if w.get("hidden") or not (self.audible or w.get("clip") in self.preview_ids):
                continue
            s = styles.DEFAULTS | w.get("style", {})
            if w["source"] == "video" and s["sound"] and self.paths.get(w.get("clip")) == path:
                found.append(s["volume"])
        return max(found)

    def box(self, path, doc):
        width = height = 1
        for w in doc["widgets"]:
            if w.get("hidden") or self.paths.get(w.get("clip")) != path:
                continue
            s = styles.DEFAULTS | w["style"]
            _, _, a, b = render.content_box(w, s)
            zoom = s["zoom"] / 100
            width = max(width, math.ceil(a * zoom))
            height = max(height, math.ceil(b * zoom))
        return width, height

    def fail(self, path, message):
        self.errors[path] = message
        played = path in self.active
        # What played is simply tried again later. Its drive may be gone, and asking about it could take forever.
        self.lost[path] = path, None if played else stamp(path), played
        print("Video widget unavailable:", message, file=sys.stderr, flush=True)
        if path in self.active:
            self.active.pop(path).close()

    def frames(self):
        for path, source in list(self.active.items()):
            if source.error or (
                source.animated and time.monotonic() - source.updated > 65
            ):
                self.fail(path, source.error or "Decoder stalled")
        shown = {
            key: self.active[path].frame
            for key, path in self.paths.items()
            if path in self.active
        }
        return {key: frame for key, frame in shown.items() if frame is not None}

    @property
    def animated(self):
        return any(source.animated for source in self.active.values())

    @property
    def changing(self):
        """True if a picture can be replaced without being an animation."""
        return any(isinstance(source, Show) for source in self.active.values())

    def close(self):
        for source in self.active.values():
            source.close()
        self.active.clear()
        self.papers.clear()
        self.bad_papers.clear()
        self.errors.clear()
        self.lost.clear()
