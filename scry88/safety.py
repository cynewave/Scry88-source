"""Safe mode for the background display, and the last dashboard that worked.

A dashboard that cannot be opened, or that ends the display program several times in
a row, is replaced on the panel by a simple built-in one. The user's files are never
changed here, except by restore(), which only runs when the user asks for it."""

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

import yaml

from . import devices, orient, profile, store, theme, version

LIMIT = 3  # Failed starts in a row before safe mode
PROVEN = 60  # Seconds on the panel before a dashboard counts as working
LONGEST = 600  # Enough even if some pages were not shown yet
RETRY = 10  # Seconds between checks for a repaired file
KEEP = 5
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError, yaml.YAMLError)
NAME = "safe mode.yaml"
KEPT = re.compile(r"[0-9]{8}-[0-9]{6}(?:-[0-9]+)?")


def folder():
    root = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return root / "scry88/safety"


def slot(path, kind):
    path = str(Path(path).resolve())
    return folder() / f"{hashlib.sha256(path.encode()).hexdigest()[:24]}-{kind}.json"


def widget(source, label, x, y, width, height, accent, **style):
    return dict(
        source=source, label=label, x=x, y=y, width=width, height=height,
        accent=accent, opacity=1, background_opacity=0.8,
        **({"style": style} if style else {}),
    )


def layout(rotation=90):
    """Needs no media, no terminal, no graphics card and no files of its own."""
    doc = dict(
        version=1,
        rotation=90,
        background="#1a2230",
        widgets=[
            widget("time", "SAFE MODE", 20, 20, 440, 440, "#ffbd63"),
            widget("text", "Dashboard not shown", 480, 20, 960, 210, "#ffbd63", kind="text"),
            widget("text", "Open Scry88 to fix it", 480, 250, 960, 210, "#93b8ff", kind="text"),
            widget("cpu", "PROCESSOR", 1460, 20, 440, 210, "#53ead6"),
            widget("memory", "MEMORY", 1460, 250, 440, 210, "#53ead6"),
        ],
    )
    doc = orient.turn(doc, rotation)
    theme.validate(doc)
    return doc


class Safe(profile.Playlist):
    """The built-in dashboard, with the user's brightness times where known."""

    def __init__(self, path):
        self.plan = {"version": 1, "pages": [{"layout": NAME, "seconds": 60}]}
        self.plan["brightness"] = 70
        self.power, self.spans = [], []
        rotation = 90
        for source in (lambda: self.current(path), lambda: self.earlier(path)):
            try:
                plan, first = source()
                if "brightness" in plan:
                    self.plan["brightness"] = plan["brightness"]
                    self.power = []
                    for row in plan.get("power", []):
                        profile.window(self.power, row, row["level"])
                rotation = first()["rotation"]
                break
            except ERRORS:
                continue
        self.docs = {NAME: (Path(__file__).with_name("templates") / NAME, layout(rotation))}
        self.epoch = None
        self.scheduled = False

    @staticmethod
    def current(path):
        plan = profile.read(path)
        return plan, lambda: theme.read(Path(path).parent / plan["pages"][0]["layout"])

    @staticmethod
    def earlier(path):
        files = saved(path)["files"]
        plan = parse(files[Path(path).name])
        profile.validate(plan)
        doc = parse(files[plan["pages"][0]["layout"]])
        theme.validate(doc)
        return plan, lambda: doc


def parse(text):
    return yaml.load(text, Loader=theme.Loader)


def capture(path):
    """The exact text of a schedule and every dashboard it names."""
    path = Path(path)

    def read(file):
        with file.open("rb") as f:
            return f.read(theme.LIMIT + 1).decode()

    files = {path.name: read(path)}
    plan = parse(files[path.name])
    for name in profile.layouts(plan):
        files[name] = read(path.parent / name)
    return files


class Guard:
    """Counts starts that never got as far as showing the dashboard for a while."""

    def __init__(self, path, tag=""):
        self.path = Path(path).resolve()
        # Displays that show the same schedule count their starts separately.
        self.starts = slot(self.path.with_name(self.path.name + tag), "starts")
        self.files = None
        self.key = ""
        self.count = 0
        self.trying = self.proven = False
        self.since = None
        self.pages = set()

    def load(self, again=False):
        """Read the user's dashboard. again gives a failing one a single new try."""
        if self.trying:
            # Reading the files again is not a failed start.
            self.pause()
        for _ in range(3):
            plan = profile.Playlist(self.path)
            files = capture(self.path)
            if files == capture(self.path):
                break
        self.files = files
        text = json.dumps([version(), files], sort_keys=True)
        self.key = hashlib.sha256(text.encode()).hexdigest()
        self.count = 0
        try:
            data = json.loads(self.starts.read_text())
            if data["key"] == self.key and type(data["count"]) is int:
                self.count = min(LIMIT, max(0, data["count"]))
        except ERRORS:
            pass
        if again:
            self.count = min(self.count, LIMIT - 1)
        self.trying = self.proven = False
        self.since = None
        self.pages = set()
        return plan

    @property
    def blocked(self):
        return self.count >= LIMIT

    def write(self, count):
        try:
            devices.save(
                self.starts, json.dumps({"key": self.key, "count": count})
            )
        except OSError:
            # The display matters more than counting its problems.
            pass

    def attempt(self):
        """Note a start before drawing, so a crash cannot go unnoticed."""
        if not self.trying and not self.proven:
            self.trying = True
            self.write(self.count + 1)

    def pause(self):
        """A normal stop, a sleeping screen or a lost panel says nothing about it."""
        self.since = None
        if self.trying:
            self.trying = False
            self.write(self.count)

    def shown(self, page, now):
        if self.proven:
            return
        if self.since is None:
            self.since = now
        self.pages.add(page)
        length = now - self.since
        if length >= LONGEST or length >= PROVEN and len(self.pages) == len(self.files) - 1:
            self.proven = True
            self.trying = False
            self.count = 0
            self.write(0)
            self.promote()

    def promote(self):
        try:
            known = saved(self.path)
            if not known or known["files"] != self.files:
                data = {"version": 1, "when": int(time.time()), "files": self.files}
                devices.save(slot(self.path, "good"), json.dumps(data))
        except OSError:
            pass


def saved(path):
    """The last version that worked, fully checked, or None."""
    path = Path(path).resolve()
    try:
        data = json.loads(slot(path, "good").read_text())
        files = data["files"]
        if type(data["when"]) is not int or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in files.items()
        ):
            return None
        plan = parse(files[path.name])
        profile.validate(plan)
        if {path.name, *profile.layouts(plan)} != set(files):
            return None
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            profile.Playlist(Path(tmp, path.name))
        return {"when": data["when"], "files": files}
    except ERRORS:
        return None


def changes(path):
    """Names of files that differ from the last version that worked."""
    path = Path(path).resolve()
    good = saved(path)
    if not good:
        return []
    return [
        name
        for name, text in good["files"].items()
        if store.fingerprint(path.parent / name) != store.digest(text.encode())
    ]


def restore(path):
    """Put the last working version back. Return the folder with replaced files."""
    path = Path(path).resolve()
    good = saved(path)
    if not good:
        raise ValueError("No working version of this dashboard has been saved yet.")
    names = changes(path)
    if not names:
        return None
    root = folder() / "replaced"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    kept, n = root / stamp, 1
    while kept.exists():
        n += 1
        kept = root / f"{stamp}-{n}"
    kept.mkdir(mode=0o700)
    for name in names:
        try:
            shutil.copy2(path.parent / name, kept / name)
        except FileNotFoundError:
            continue
    store.commit({path.parent / name: good["files"][name].encode() for name in names})
    older = sorted(p for p in root.iterdir() if p.is_dir() and KEPT.fullmatch(p.name))
    for old in older[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)
    return kept


def command(path):
    """Text version of restoring, for terminals and headless machines."""
    good = saved(path)
    kept = restore(path)
    when = datetime.fromtimestamp(good["when"]).strftime("%Y-%m-%d %H:%M")
    if not kept:
        print(f"Nothing to restore. Your files already match the version from {when}.")
        return 0
    print(f"Restored the version that worked on {when}.")
    print("The replaced files are in", kept)
    print("The panel shows it within about 10 seconds, or choose Refresh panel.")
    return 0
