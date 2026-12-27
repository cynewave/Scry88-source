"""Earlier versions of a schedule and its dashboards, kept on this computer.

A version holds the exact text of the files and the private links to wallpapers and
videos, never the media itself, settings, passwords, terminal output or anything from
the running panel. An archive is a version in one file, with media only on request."""

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from . import clips, devices, media, portable, profile, safety, sensors, store, styles, theme

ERRORS = safety.ERRORS
RECENT = 10  # Newest automatic versions kept
DAYS = 14  # Then the last one of each day
NAMED = 20
VERSION_LIMIT = 8 << 20
TOTAL = 64 << 20
LINK_LIMIT = 1 << 20
WHY = {
    "save": "Before saving",
    "restore": "Before restoring",
    "swap": "Before swapping sensors",
    "name": "Saved by you",
    "import": "From a backup file",
}
KEPT = ("name", "import")
# Archives
MEDIA_LIMIT = 2000 << 20  # All media of an archive. Larger needs another ZIP format
MEDIA_FILES = 200
DIRECTORY_LIMIT = 128 << 10
guard = threading.Lock()


def folder(root=None):
    base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "scry88/backups"
    if root is None:
        return base
    return base / hashlib.sha256(os.fsencode(Path(root).resolve())).hexdigest()[:24]


@dataclass(frozen=True)
class Version:
    when: int
    why: str
    name: str
    root: str
    files: dict
    links: dict
    path: Path = None

    @property
    def title(self):
        return self.name or WHY.get(self.why, "Now")

    @property
    def stamp(self):
        return datetime.fromtimestamp(self.when).strftime("%d %b %Y, %H:%M")


def parse(text):
    return yaml.load(text, Loader=theme.Loader)


def names(root, text):
    """The dashboards a schedule names. None for a dashboard on its own."""
    if Path(root).suffix != ".scryprofile":
        return []
    plan = parse(text)
    profile.validate(plan)
    return profile.layouts(plan)


def root_for(layout):
    """The schedule a dashboard belongs to, or the dashboard itself."""
    layout = Path(layout).resolve()
    for file in (devices.preferences()["profile"], devices.config() / "scry88/dashboard.scryprofile"):
        try:
            file = Path(file).resolve()
            if file.parent == layout.parent and layout.name in profile.layouts(profile.read(file)):
                return file
        except ERRORS:
            continue
    return layout


def text_of(path, limit):
    """Read a regular file whole, or None if there is none."""
    try:
        # A pipe in place of the file must not stop the program.
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"{path.name} is not a regular file")
            data = f.read(limit + 1)
    except FileNotFoundError:
        return None
    if len(data) > limit:
        raise ValueError(f"{path.name} is too large to back up")
    return data.decode()


def current(root):
    """What is on disk now, as a version that is not stored."""
    root = Path(root).resolve()
    text = text_of(root, theme.LIMIT)
    if text is None:
        return None
    files = {root.name: text}
    try:
        found = names(root, text)
    except ERRORS:
        # A damaged schedule is still worth keeping.
        found = []
    links = {}
    for name in found:
        text = text_of(root.parent / name, theme.LIMIT)
        if text is not None:
            files[name] = text
    for name in files:
        if name.endswith(".scryprofile"):
            continue
        pair = {
            kind: text_of(place(root.parent / name), LINK_LIMIT)
            for kind, place in (("wallpaper", media.binding), ("clips", clips.binding))
        }
        if pair := {k: v for k, v in pair.items() if v is not None}:
            links[name] = pair
    return Version(int(time.time()), "", "", root.name, files, links)


def packed(v):
    body = dict(when=v.when, why=v.why, name=v.name, root=v.root, files=v.files, links=v.links)
    text = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return json.dumps({"version": 1, "sum": store.digest(text.encode()), "body": text}, ensure_ascii=False)


def unpacked(path):
    """Read a stored version. Anything damaged or odd raises an error."""
    data = json.loads(text_of(Path(path), 2 * VERSION_LIMIT))
    body = data["body"]
    if data["version"] != 1 or store.digest(body.encode()) != data["sum"]:
        raise ValueError("Damaged backup")
    body = json.loads(body)
    v = Version(path=Path(path), **body)
    if not (
        type(v.when) is int
        and v.why in WHY
        and isinstance(v.name, str)
        and v.root in v.files
        and all(isinstance(t, str) and safe_name(n) for n, t in v.files.items())
        and all(n in v.files and set(pair) <= {"wallpaper", "clips"} for n, pair in v.links.items())
        and all(isinstance(t, str) for pair in v.links.values() for t in pair.values())
    ):
        raise ValueError("Damaged backup")
    return v


def safe_name(name):
    return (
        isinstance(name, str)
        and 0 < len(name) <= 255
        and name not in (".", "..")
        and not re.search(r"[/\0]", name)
        and name.endswith((".yaml", ".yml", ".scryprofile"))
    )


def versions(root):
    """All readable versions, newest first, and how many are damaged."""
    found, damaged = [], 0
    for path in folder(root).glob("*.json"):
        try:
            found.append(unpacked(path))
        except ERRORS:
            damaged += 1
    return sorted(found, key=lambda v: (v.when, v.path.name), reverse=True), damaged


def same(a, b):
    return a.files == b.files and a.links == b.links


def keep(root, why, name="", version=None):
    """Store what is on disk now. Return the version, or None if there is nothing yet.

    Nothing is stored twice in a row, unless the user gives it a name."""
    with guard:
        v = version or current(root)
        if v is None:
            return None
        found, _ = versions(root)
        if why not in KEPT and found and same(found[0], v):
            return found[0]
        if why in KEPT and sum(f.why in KEPT for f in found) >= NAMED:
            raise ValueError(f"You already have {NAMED} named versions. Delete one first.")
        name = " ".join("".join(c for c in name if c.isprintable()).split())[:60]
        when = max(int(time.time()), found[0].when + 1 if found else 0)
        v = Version(when, why, name, v.root, v.files, v.links)
        text = packed(v)
        if len(text.encode()) > VERSION_LIMIT:
            raise ValueError("This schedule is too large to back up.")
        path = folder(root) / f"{when:012d}-{uuid.uuid4().hex[:8]}.json"
        folder().mkdir(parents=True, exist_ok=True, mode=0o700)
        devices.save(path, text)
        thin(root)
        return unpacked(path)


def thin(root):
    """Drop automatic versions beyond the limits. The newest always stays."""
    found, _ = versions(root)
    automatic = [v for v in found if v.why not in KEPT]
    days = {}
    for v in automatic[RECENT:]:
        days.setdefault(datetime.fromtimestamp(v.when).date(), v)
    stay = {v.path for v in automatic[:RECENT] + list(days.values())[:DAYS]}
    for v in automatic:
        if v.path not in stay:
            v.path.unlink(missing_ok=True)
    # Altogether, the oldest automatic ones of any schedule go first.
    rows = sorted(folder().glob("*/*.json"), key=lambda p: p.name)
    size = sum(p.stat().st_size for p in rows)
    for path in rows:
        if size <= TOTAL:
            break
        if found and path == found[0].path:
            continue
        try:
            if unpacked(path).why in KEPT:
                continue
        except ERRORS:
            pass
        size -= path.stat().st_size
        path.unlink(missing_ok=True)


def before_saving(layout):
    """Keep the version a save is about to replace. Return a problem, or "".

    A save must not fail only because no backup could be made."""
    try:
        keep(root_for(layout), "save")
        return ""
    except ERRORS as exc:
        return f"No backup was made: {exc}"


def delete(version):
    if version.path.parent.parent != folder():
        raise ValueError("Not a backup")
    version.path.unlink(missing_ok=True)


# Comparing


def label(w):
    return w["label"] or sensors.caption(w["source"], {}).title()


PLACES = {"x": "moved", "y": "moved", "width": "resized", "height": "resized"}
WORDS = PLACES | {
    "label": "renamed", "source": "shows something else", "accent": "color", "opacity": "opacity",
    "background_opacity": "opacity", "style": "style", "hidden": "hidden or shown", "locked": "locked or unlocked",
    "visible": "when it shows", "private": "privacy", "clip": "media", "paper": "widget background",
    "paper_crop": "background framing", "clock": "time format",
    "player": "player", "group": "group", "lock_ratio": "proportions",
    "refresh": "pace", "other": "place on the other side", "linked": "linked size", "uses": "dashboard colors", "typeface": "font",
}


def pair_up(old, new):
    """Match widgets of two versions, which have no names of their own."""
    old, new = list(old), list(new)
    pairs = []
    for close in (
        lambda a, b: a == b,
        lambda a, b: (a["source"], a["label"], a["x"], a["y"]) == (b["source"], b["label"], b["x"], b["y"]),
        lambda a, b: (a["source"], a["label"]) == (b["source"], b["label"]),
        lambda a, b: a["source"] == b["source"],
        lambda a, b: all(a[k] == b[k] for k in PLACES),
    ):
        for a in old[:]:
            near = [b for b in new if close(a, b)]
            if near:
                b = min(near, key=lambda b: abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))
                pairs.append((a, b))
                old.remove(a)
                new.remove(b)
    return pairs, old, new


def dashboard_changes(old, new, links=({}, {})):
    """What changes when the first dashboard becomes the second, in words."""
    out = []
    if old["rotation"] != new["rotation"]:
        out.append("Orientation")
    if old["background"] != new["background"]:
        out.append("Background color")
    if old.get("colors") != new.get("colors"):
        out.append("Dashboard colors")
    if old.get("typeface") != new.get("typeface"):
        out.append("Dashboard font")
    if old.get("other") != new.get("other"):
        out.append("Wallpaper framing on the other side")
    if old.get("wallpaper_opacity", 1) != new.get("wallpaper_opacity", 1):
        out.append("Wallpaper opacity")
    if links[0].get("wallpaper") != links[1].get("wallpaper"):
        out.append("Wallpaper")
    pairs, gone, extra = pair_up(old["widgets"], new["widgets"])
    out += [f"Adds {label(w)}" for w in extra] + [f"Removes {label(w)}" for w in gone]
    for a, b in pairs:
        said = dict.fromkeys(WORDS.get(k, k) for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k))
        if said:
            out.append(f"{label(a)}: {', '.join(said)}")
    if links[0].get("clips") != links[1].get("clips"):
        out.append("Chosen pictures or videos")
    if not out and old != new:
        out.append("Order of widgets")
    return out


PARTS = {
    "pages": "Dashboards in rotation", "schedule": "Set times", "remap": "Swapped sensors",
    "brightness": "Brightness", "power": "Brightness times", "alerts": "Alerts", "switch": "Switching rules",
    "transition": "Change between dashboards",
}


def schedule_changes(old, new):
    return [
        words for key, words in PARTS.items() if (old.get(key) or None) != (new.get(key) or None)
    ]


@dataclass(frozen=True)
class Difference:
    name: str
    # "same", "changed", "missing" (would be created) or "damaged"
    state: str
    changes: tuple = ()


def compare(now, version):
    """What restoring each file of a version would change."""
    out = []
    for name, text in version.files.items():
        links = (now.links.get(name, {}) if now else {}, version.links.get(name, {}))
        have = now.files.get(name) if now else None
        try:
            new = parse(text)
            (profile if name.endswith(".scryprofile") else theme).validate(new)
        except ERRORS:
            out.append(Difference(name, "damaged"))
            continue
        if have is None:
            out.append(Difference(name, "missing"))
        elif have == text and links[0] == links[1]:
            out.append(Difference(name, "same"))
        else:
            try:
                old = parse(have)
                if name.endswith(".scryprofile"):
                    profile.validate(old)
                    said = schedule_changes(old, new)
                else:
                    theme.validate(old)
                    said = dashboard_changes(old, new, links)
            except ERRORS:
                said = ["The current file is damaged"]
            out.append(Difference(name, "changed", tuple(said or ["Only how the file is written"])))
    return out


# Restoring


def restore(root, version, chosen):
    """Put chosen files back in one step. Return the version kept from before."""
    root = Path(root).resolve()
    chosen = [n for n in version.files if n in set(chosen)]
    if not chosen:
        raise ValueError("Choose at least one file to restore.")
    now = current(root)
    rehearse(root, now, version, chosen)
    # Without a way back, nothing is changed.
    kept = keep(root, "restore") if now else None
    files = {}
    for name in chosen:
        path = root.parent / name
        if path.is_symlink():
            raise ValueError(f"{name} is a link to another file. It was left alone.")
        files[path] = version.files[name].encode()
        if not name.endswith(".scryprofile"):
            links = version.links.get(name, {})
            for kind, place in (("wallpaper", media.binding), ("clips", clips.binding)):
                files[place(path)] = links[kind].encode() if kind in links else None
    store.commit(files)
    return kept


def rehearse(root, now, version, chosen):
    """Try the result in a private folder before touching anything."""
    files = dict(now.files if now else {}) | {n: version.files[n] for n in chosen}
    with tempfile.TemporaryDirectory(prefix="scry88-restore-") as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(text)
        try:
            for name in chosen:
                (profile if name.endswith(".scryprofile") else theme).read(Path(tmp, name))
            if root.suffix == ".scryprofile":
                wanted = names(root, files[root.name])
                gone = [n for n in wanted if n not in files]
                if gone:
                    raise ValueError(f"This schedule also needs {', '.join(gone)}. Check that too.")
                profile.Playlist(Path(tmp, root.name))
        except yaml.YAMLError as exc:
            raise ValueError("This version is damaged.") from exc


# Archives


@dataclass(frozen=True)
class Asset:
    """One wallpaper, video or playlist that an archive can include."""

    layout: str
    # "wallpaper" or the clip's identifier
    key: str
    files: tuple
    size: int
    problem: str = ""

    @property
    def title(self):
        first = Path(self.files[0]).name if self.files else "Missing file"
        return first if len(self.files) < 2 else f"{first} and {len(self.files) - 1} more"


def linked(version, name):
    """Local files a dashboard uses: wallpaper (path, crop) and clips {id: value}."""
    pair = version.links.get(name, {})
    wall, found = None, {}
    try:
        data = json.loads(pair["wallpaper"])
        wall = data["path"], media.Crop(**data["crop"])
    except ERRORS:
        pass
    try:
        data = json.loads(pair["clips"])
        for key, kind in clips.ids(parse(version.files[name])).items():
            if value := clips.decode(data.get(key), kind):
                found[key] = value
    except ERRORS:
        pass
    return wall, found


def assets(version):
    """Media a version refers to, with sizes, so that including any is a clear choice."""
    out = []

    def add(layout, key, files):
        size, problem = 0, "" if files else "Not found"
        for file in files:
            try:
                info = Path(file).stat()
                if not stat.S_ISREG(info.st_mode) or Path(file).suffix.lower() not in portable.SUFFIXES:
                    problem = "Not a supported file"
                size += info.st_size
            except OSError:
                problem = "Not found"
        if not problem and (size > MEDIA_LIMIT or len(files) > MEDIA_FILES):
            problem = "Too large for a backup file"
        out.append(Asset(layout, key, tuple(files), size, problem))

    for name in version.files:
        if name.endswith(".scryprofile"):
            continue
        wall, found = linked(version, name)
        if wall:
            add(name, "wallpaper", [wall[0]])
        for key, value in found.items():
            add(name, key, value.list() if isinstance(value, clips.Reel) else [value])
    return out


def total(chosen):
    """Bytes of all chosen media. A file used twice counts once."""
    sizes = {}
    for file in {f for a in chosen for f in a.files}:
        try:
            sizes[file] = os.stat(file).st_size
        except OSError:
            continue
    return sum(sizes.values()), len(sizes)


def redacted(version):
    """Without texts, and the names of apps, players, files, drives, fonts and data programs."""
    renamed = {}
    for name in version.files:
        renamed[name] = "dashboard.scryprofile" if name == version.root and name.endswith(".scryprofile") else f"dashboard-{len(renamed) + 1}.yaml"
    private = {}

    def source(key):
        """Drive, network and program names can be personal."""
        if key.startswith("data."):
            _, program, name, *part = key.split(".")
            return ".".join([
                "data", f"program-{private.setdefault(('data', program), len(private) + 1)}",
                f"value-{private.setdefault(('data', program, name), len(private) + 1)}", *part,
            ])
        for head in ("disk.", "free.", "net."):
            if key.startswith(head):
                tail = "." + key.rsplit(".", 1)[1] if head == "net." else ""
                n = private.setdefault(key.removesuffix(tail), len(private) + 1)
                return f"{head}{n}{tail}"
        return key

    files = {}
    for name, text in version.files.items():
        doc = parse(text)
        if name.endswith(".scryprofile"):
            for row in doc["pages"] + doc.get("schedule", []) + doc.get("switch", []):
                # A dashboard that is missing has a name too.
                row["layout"] = renamed.setdefault(row["layout"], f"dashboard-{len(renamed) + 1}.yaml")
            doc["remap"] = {source(k): source(v) for k, v in doc.get("remap", {}).items()}
            doc["alerts"] = [r for r in doc.get("alerts", []) if "app" not in r]
            doc["switch"] = [r for r in doc.get("switch", []) if "app" not in r["while"]]
            for i, rule in enumerate(doc["alerts"], 1):
                rule["name"] = f"Alert {i}"
            for rule in doc["alerts"] + [r["while"] for r in doc["switch"]]:
                if "source" in rule:
                    rule["source"] = source(rule["source"])
            profile.validate(doc)
        else:
            doc = portable.shared(doc)
            for w in (doc, *doc["widgets"]):
                w.pop("typeface", None)
            for w in doc["widgets"]:
                usual = sensors.CAPTIONS.get(w["source"], ())
                if w["source"] == "text":
                    w["label"] = "Text"
                elif w["label"] and w["label"] not in usual:
                    w["label"] = (
                        "" if w["source"] in styles.SPECIAL else sensors.caption(source(w["source"]), {})
                    )
                w["source"] = source(w["source"])
                if "source" in w.get("visible", {}):
                    w["visible"]["source"] = source(w["visible"]["source"])
            theme.validate(doc)
        files[renamed[name]] = theme.encode(doc).decode()
    return Version(version.when, version.why, "", renamed[version.root], files, {})


class Stopped(Exception):
    """The user cancelled."""


def export(dest, version, chosen=(), redact=False, stop=lambda: False):
    """Write a version to one file. No path on this computer goes into it."""
    dest = Path(dest)
    if redact:
        if chosen:
            raise ValueError("A backup without personal details cannot contain media.")
        version = redacted(version)
    if any(a.problem for a in chosen):
        raise ValueError("Some of the chosen media cannot be included.")
    size, amount = total(chosen)
    if size > MEDIA_LIMIT or amount > MEDIA_FILES:
        raise ValueError(f"Include at most {MEDIA_LIMIT >> 20:,} MB and {MEDIA_FILES} files.")
    if any(dest.resolve() == Path(f).resolve() for a in chosen for f in a.files):
        raise ValueError("Choose a separate file.")
    room = shutil.disk_usage(dest.parent).free
    if size + VERSION_LIMIT > room:
        raise ValueError(f"Not enough space. This needs {size >> 20:,} MB, and {room >> 20:,} MB is free.")
    members, links = {}, {}
    for a in chosen:
        for file in a.files:
            if file not in members:
                members[file] = f"media/{len(members) + 1}{Path(file).suffix.lower()}"
        wall, found = linked(version, a.layout)
        row = links.setdefault(a.layout, {"wallpaper": None, "clips": {}})
        if a.key == "wallpaper":
            crop = wall[1]
            row["wallpaper"] = {"file": members[a.files[0]], "crop": [crop.zoom, crop.x, crop.y]}
        else:
            value = found[a.key]
            many = isinstance(value, clips.Reel)
            row["clips"][a.key] = {
                "files": [members[f] for f in a.files],
                "shuffle": many and value.shuffle,
                "seconds": value.seconds if many else 0,
            }
    order = list(version.files)
    manifest = dict(
        format="scry88-backup", version=1, when=version.when, name="" if redact else version.title,
        root=version.root, files=order, links=links,
    )
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=store.PREFIX, delete=False) as output:
        tmp = Path(output.name)
        try:
            with zipfile.ZipFile(output, "w", allowZip64=False) as z:
                z.writestr("manifest.json", json.dumps(manifest))
                for i, name in enumerate(order):
                    z.writestr(f"files/{i}", version.files[name])
                for file, member in members.items():
                    with open(file, "rb") as src, z.open(member, "w") as out:
                        portable.transfer(Watched(src, stop), out, MEDIA_LIMIT)
            output.flush()
            os.fsync(output.fileno())
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)


class Watched:
    """A file that stops being read when the user cancels."""

    def __init__(self, file, stop):
        self.file, self.stop = file, stop

    def read(self, count):
        if self.stop():
            raise Stopped
        return self.file.read(count)


def check_directory(f, largest=0, most=0, words="backup"):
    """Bound the list of entries before zipfile reads it into memory."""
    size = os.fstat(f.fileno()).st_size
    if not 42 <= size <= (largest or MEDIA_LIMIT + VERSION_LIMIT):
        raise ValueError(f"Not a Scry88 {words}")
    f.seek(-22, 2)
    tail = f.read(22)
    entries = int.from_bytes(tail[10:12], "little")
    length = int.from_bytes(tail[12:16], "little")
    start = int.from_bytes(tail[16:20], "little")
    if (
        tail[:4] != b"PK\x05\x06"
        or tail[4:8] != b"\0" * 4
        or tail[8:10] != tail[10:12]
        or tail[20:] != b"\0\0"
        or not 2 <= entries <= (most or MEDIA_FILES + 100)
        or length > DIRECTORY_LIMIT
        or start + length != size - 22
    ):
        raise ValueError(f"Damaged or unknown {words} file")


def read_archive(path, folder, approve=lambda count, size: True, stop=lambda: False):
    """Check everything in an archive and return a version whose media is in folder.

    Returns None if the user does not want the media stored."""
    made = []
    try:
        with Path(path).open("rb") as f:
            check_directory(f)
            with zipfile.ZipFile(f) as z:
                return unpack(z, Path(folder), approve, stop, made)
    except (
        zipfile.BadZipFile, EOFError, OverflowError, RuntimeError, IndexError, KeyError, TypeError,
        AttributeError, RecursionError, yaml.YAMLError, UnicodeError, json.JSONDecodeError,
    ) as exc:
        clear(made)
        raise ValueError("Damaged or unknown backup file") from exc
    except BaseException:
        clear(made)
        raise


def clear(made):
    for file in made:
        file.unlink(missing_ok=True)


def unpack(z, folder, approve, stop, made):
    entries = {i.filename: i for i in z.infolist()}
    if len(entries) != len(z.infolist()):
        raise ValueError("Damaged or unknown backup file")
    for name, i in entries.items():
        kind = "media" if re.fullmatch(r"media/[1-9][0-9]{0,3}\.[a-z0-9]{2,5}", name) else name
        limit = MEDIA_LIMIT if kind == "media" else theme.LIMIT
        if kind not in ("media", "manifest.json") and not re.fullmatch(r"files/[0-9]{1,2}", name):
            raise ValueError("Unexpected entry in backup file")
        if (
            i.orig_filename != name
            or i.flag_bits
            or i.compress_type != zipfile.ZIP_STORED
            or i.compress_size != i.file_size
            or not 0 < i.file_size <= limit
            or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)
        ):
            raise ValueError("Unexpected entry in backup file")
    data = json.loads(z.read("manifest.json"))
    if (
        set(data) != {"format", "version", "when", "name", "root", "files", "links"}
        or data["format"] != "scry88-backup"
        or type(data["version"]) is not int
        or type(data["when"]) is not int
        or not isinstance(data["name"], str)
    ):
        raise ValueError("Not a Scry88 backup")
    if data["version"] != 1:
        raise ValueError("This backup was made by a newer version of Scry88.")
    order, root = data["files"], data["root"]
    if not (
        isinstance(order, list) and 1 <= len(order) <= 97 and len(set(order)) == len(order)
        and all(map(safe_name, order)) and root in order
        and sum(n.endswith(".scryprofile") for n in order) == root.endswith(".scryprofile")
        and {f"files/{i}" for i in range(len(order))} == {n for n in entries if n.startswith("files/")}
    ):
        raise ValueError("Damaged or unknown backup file")
    files = {name: z.read(f"files/{i}").decode() for i, name in enumerate(order)}
    docs = {}
    for name, text in files.items():
        docs[name] = parse(text)
        if name.endswith(".scryprofile"):
            profile.validate(docs[name])
        else:
            profile.sibling(name)
            theme.validate(docs[name])
    links = checked_links(data["links"], docs, entries)
    used = {f for row in links.values() for f in row["used"]}
    if used != {n for n in entries if n.startswith("media/")}:
        raise ValueError("Damaged or unknown backup file")
    placed = {}
    if used:
        size = sum(entries[n].file_size for n in used)
        if not approve(len(used), size):
            return None
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        room = shutil.disk_usage(folder).free
        if size + (16 << 20) > room:
            raise ValueError(f"Not enough space. This needs {size >> 20:,} MB, and {room >> 20:,} MB is free.")
        for name in sorted(used):
            placed[name] = store_media(z, name, folder, stop, made)
    out = {}
    for layout, row in links.items():
        pair = {}
        if row["wallpaper"]:
            file, crop = row["wallpaper"]
            pair["wallpaper"] = media.packed(placed[file], crop).decode()
        if row["clips"]:
            found = {}
            for key, (kind, members, shuffle, seconds) in row["clips"].items():
                paths = tuple(str(placed[m]) for m in members)
                found[key] = (
                    {"still": clips.encode(paths[0])} if kind == "paper" else
                    clips.encode(clips.Reel(paths, shuffle=shuffle, seconds=seconds, kind=kind))
                    if seconds else clips.encode(paths[0])
                )
            pair["clips"] = json.dumps(found)
        out[layout] = pair
    return Version(data["when"], "import", data["name"], root, files, out)


def checked_links(data, docs, entries):
    """Media may only fill places its dashboard really has."""
    if not isinstance(data, dict) or not data.keys() <= docs.keys():
        raise ValueError("Damaged or unknown backup file")
    out = {}

    def member(name):
        if not (isinstance(name, str) and name.startswith("media/") and name in entries):
            raise ValueError("Damaged or unknown backup file")
        if Path(name).suffix not in portable.SUFFIXES:
            raise ValueError("Unsupported media in backup file")
        return name

    for layout, row in data.items():
        if layout.endswith(".scryprofile") or set(row) != {"wallpaper", "clips"}:
            raise ValueError("Damaged or unknown backup file")
        used, wall, found = set(), None, {}
        if row["wallpaper"] is not None:
            zoom, x, y = row["wallpaper"]["crop"]
            if any(type(v) not in (int, float) for v in (zoom, x, y)):
                raise ValueError("Damaged or unknown backup file")
            wall = member(row["wallpaper"]["file"]), media.Crop(zoom=zoom, x=x, y=y)
            used.add(wall[0])
        kinds = clips.ids(docs[layout])
        for key, value in row["clips"].items():
            members, shuffle, seconds = value["files"], value["shuffle"], value["seconds"]
            if (
                key not in kinds or not isinstance(members, list) or not 1 <= len(members) <= MEDIA_FILES
                or type(shuffle) is not bool or type(seconds) is not int or not 0 <= seconds <= 86400
                or kinds[key] == "paper" and seconds
                or not seconds and len(members) != 1
            ):
                raise ValueError("Damaged or unknown backup file")
            found[key] = kinds[key], [member(m) for m in members], shuffle, seconds
            used.update(members)
        out[layout] = dict(used=used, wallpaper=wall, clips=found)
    return out


def store_media(z, name, folder, stop, made):
    """Copy one media file out, and use it only if the confined decoder accepts it."""
    ext = Path(name).suffix
    with tempfile.NamedTemporaryFile(dir=folder, suffix=ext, delete=False) as output:
        tmp = Path(output.name)
        try:
            with z.open(name) as src:
                digest = portable.transfer(Watched(src, stop), output, MEDIA_LIMIT)
            output.flush()
            os.fsync(output.fileno())
            portable.check_asset(tmp)
            target = folder / (digest + ext)
            if not target.exists():
                made.append(target)
                os.replace(tmp, target)
            return target
        finally:
            tmp.unlink(missing_ok=True)


def adopt(root, version):
    """List an archive with the versions of a schedule, under that schedule's own name."""
    root = Path(root).resolve()
    if root.suffix != Path(version.root).suffix and ".scryprofile" in (root.suffix, Path(version.root).suffix):
        raise ValueError(
            "This file holds a whole schedule. Open the backups of a schedule to import it."
            if version.root.endswith(".scryprofile")
            else "This file holds a single dashboard, not a schedule."
        )
    rename = {version.root: root.name}
    files = {rename.get(n, n): t for n, t in version.files.items()}
    links = {rename.get(n, n): t for n, t in version.links.items()}
    if len(files) != len(version.files):
        raise ValueError("A dashboard in this file has the same name as your schedule.")
    return keep(root, "import", version.name or "Imported backup", Version(version.when, "import", "", root.name, files, links))
