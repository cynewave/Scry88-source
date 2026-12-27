"""Packs: several themes and widgets in one file, installed and removed as a whole.

A pack holds data only. Everything in it goes through the same checks as single themes,
widget files and wallpapers. Installing never changes a dashboard, the schedule or the panel.
A pack can say who made it, but only a catalog can say that somebody looked at it."""

import hashlib
import json
import os
import re
import stat
import struct
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from . import __version__, backup, library, media, portable, scrub, store, styles, theme, widgetfile

SUFFIX = ".scrypack"
VERSION = 1
LIMIT = 256 << 20
ITEMS = 24
MANIFEST = 64 * 1024
ID = re.compile(r"[a-z0-9][a-z0-9-]{2,47}")
RELEASE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}")
HASH = re.compile("[0-9a-f]{64}")
SCREENS = ("480x1920",)
# Works may be passed on under these. Anything else needs a look by a person first.
LICENSES = ("CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "MIT", "GPL-3.0-or-later")
STATUS = ("submitted", "reviewed", "rejected", "withdrawn")
PRIVATE = {
    "terminal": "your terminal, once you share it", "playing": "what your media players play", "levels": "the sound of an output you choose",
    "reminders": "your reminders", "top": "the names of running programs", "jobs": "jobs of other programs", "video": "videos you choose", "photo": "photos you choose",
}
BROKEN = (
    zipfile.BadZipFile, EOFError, OverflowError, RuntimeError, IndexError, KeyError, TypeError, AttributeError,
    RecursionError, yaml.YAMLError, UnicodeError, json.JSONDecodeError, struct.error, SyntaxError,
)


@dataclass
class Item:
    kind: str
    name: str
    data: dict  # A checked layout or widget
    wall: str = ""
    crop: media.Crop = field(default_factory=media.Crop)


@dataclass
class Pack:
    id: str
    name: str
    release: str
    author: str
    license: str
    about: str
    needs: str
    screens: tuple
    items: list
    media: dict  # Entry name to (size, digest)
    digest: str
    path: Path

    @property
    def sources(self):
        found = set()
        for item in self.items:
            if item.kind == "widget":
                found.add(item.data["sensor"])
                continue
            for w in item.data["widgets"]:
                found.add(w["source"])
                if "source" in w.get("visible", {}):
                    found.add(w["visible"]["source"])
        return found - {"text"}

    @property
    def private(self):
        return sorted(self.sources & set(PRIVATE))

    @property
    def outside(self):
        """Readings that other programs supply. A pack cannot turn one on."""
        return sorted(s for s in self.sources if s.startswith("data."))


def number(release):
    # A candidate can read what its final version can.
    return tuple(int(n) for n in release.partition("rc")[0].split("."))


def words(value, longest, empty=False):
    if not isinstance(value, str) or len(value) > longest or not value.isprintable() or not (empty or value.strip()):
        raise ValueError("Damaged or unknown pack file")
    return value


def checked(data):
    """The manifest, or ValueError."""
    if not isinstance(data, dict) or data.get("format") != "scry88-pack" or type(data.get("version")) is not int:
        raise ValueError("Not a Scry88 pack")
    if data["version"] != VERSION:
        raise ValueError("This pack needs a newer version of Scry88.")
    if set(data) != {"format", "version", "id", "name", "release", "author", "license", "about", "needs", "screens", "items", "files"}:
        raise ValueError("Damaged or unknown pack file")
    for key, longest in (("name", 48), ("author", 64)):
        if "<" in words(data[key], longest):
            raise ValueError("Damaged or unknown pack file")
    words(data["about"], 500, True)
    if not (
        isinstance(data["id"], str) and ID.fullmatch(data["id"])
        and all(isinstance(data[k], str) and RELEASE.fullmatch(data[k]) for k in ("release", "needs"))
        and data["license"] in LICENSES
        and isinstance(data["screens"], list) and data["screens"] and all(isinstance(s, str) and re.fullmatch("[0-9]{2,5}x[0-9]{2,5}", s) for s in data["screens"])
        and isinstance(data["items"], list) and 1 <= len(data["items"]) <= ITEMS
        and isinstance(data["files"], dict) and 1 <= len(data["files"]) <= 2 * ITEMS
    ):
        raise ValueError("Damaged or unknown pack file")
    if number(data["needs"]) > number(__version__):
        raise ValueError(f"This pack needs Scry88 {data['needs']} or newer.")
    if not set(data["screens"]) & set(SCREENS):
        raise ValueError("This pack is for screens of " + ", ".join(data["screens"]) + ".")
    for name, row in data["files"].items():
        if not (
            re.fullmatch(r"items/[1-9][0-9]?|media/[1-9][0-9]?\.[a-z0-9]{2,5}", name)
            and isinstance(row, dict) and set(row) == {"size", "sha256"}
            and type(row["size"]) is int and isinstance(row["sha256"], str) and HASH.fullmatch(row["sha256"])
        ):
            raise ValueError("Damaged or unknown pack file")
    return data


def read(path):
    """Check a whole pack without storing anything."""
    path = Path(path)
    try:
        with path.open("rb") as f:
            backup.check_directory(f, LIMIT, 2 * ITEMS + 1, "pack")
            digest = summed(f)
            with zipfile.ZipFile(f) as z:
                return parse(z, digest, path)
    except BROKEN as exc:
        raise ValueError("Damaged or unknown pack file") from exc


def summed(f):
    f.seek(0)
    found = hashlib.sha256()
    while block := f.read(1 << 20):
        found.update(block)
    return found.hexdigest()


def parse(z, digest, path):
    entries = {i.filename: i for i in z.infolist()}
    if len(entries) != len(z.infolist()):
        raise ValueError("Damaged or unknown pack file")
    for name, i in entries.items():
        limit = MANIFEST if name == "pack.json" else portable.MAX_ASSET if name.startswith("media/") else theme.LIMIT
        if (
            i.orig_filename != name or i.flag_bits or i.compress_type != zipfile.ZIP_STORED or i.compress_size != i.file_size
            or not 0 < i.file_size <= limit or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)
        ):
            raise ValueError("Unexpected entry in pack file")
    data = checked(json.loads(z.read("pack.json")))
    if set(data["files"]) != set(entries) - {"pack.json"}:
        raise ValueError("Unexpected entry in pack file")
    if sum(i.file_size for i in entries.values()) > LIMIT:
        raise ValueError("This pack is too large.")
    for name, row in data["files"].items():
        if row["size"] != entries[name].file_size or summed_entry(z, name) != row["sha256"]:
            raise ValueError("This pack was changed after it was made.")
    items, used, names = [], [], set()
    for row in data["items"]:
        if not isinstance(row, dict) or set(row) - {"wallpaper", "crop"} != {"kind", "name", "file"} or ("wallpaper" in row) != ("crop" in row):
            raise ValueError("Damaged or unknown pack file")
        if not isinstance(row["name"], str) or not library.NAME.fullmatch(row["name"]) or (row["kind"], row["name"]) in names:
            raise ValueError("Damaged or unknown pack file")
        names.add((row["kind"], row["name"]))
        if not isinstance(row["file"], str) or not row["file"].startswith("items/"):
            raise ValueError("Damaged or unknown pack file")
        used.append(row["file"])
        text = z.read(row["file"])
        if row["kind"] == "widget":
            if "wallpaper" in row:
                raise ValueError("Damaged or unknown pack file")
            items.append(Item("widget", row["name"], {**widgetfile.parse(text), "name": row["name"]}))
        elif row["kind"] == "theme":
            doc = yaml.load(text.decode(), Loader=theme.Loader)
            theme.validate(doc)
            item = Item("theme", row["name"], portable.shared(doc))
            if "wallpaper" in row:
                item.wall = row["wallpaper"]
                fields = row["crop"]
                if not item.wall.startswith("media/") or set(fields) != {"zoom", "x", "y"} or any(type(v) not in (int, float) for v in fields.values()):
                    raise ValueError("Damaged or unknown pack file")
                item.crop = media.Crop(**fields)
                if Path(item.wall).suffix not in portable.SUFFIXES:
                    raise ValueError("Unsupported wallpaper format")
                used.append(item.wall)
            items.append(item)
        else:
            raise ValueError("This pack needs a newer version of Scry88.")
    files = {n for n in data["files"] if n.startswith("items/")}
    if set(used) != set(data["files"]) or len([n for n in used if n in files]) != len(files):
        raise ValueError("Unexpected entry in pack file")
    return Pack(
        *(data[k] for k in ("id", "name", "release", "author", "license", "about", "needs")), tuple(data["screens"]), items,
        {n: (r["size"], r["sha256"]) for n, r in data["files"].items() if n.startswith("media/")}, digest, path,
    )


def summed_entry(z, name):
    with z.open(name) as f:
        found = hashlib.sha256()
        while block := f.read(1 << 20):
            found.update(block)
    return found.hexdigest()


# Making one


def build(dest, about, items):
    """about has id, name, release, author, license and about. items are Items whose media is a local path."""
    dest = Path(dest)
    files, rows = {}, []
    with tempfile.TemporaryDirectory(prefix="scry88-pack-") as folder:
        for i, item in enumerate(items, 1):
            data = widgetfile.dump(item.data) if item.kind == "widget" else yaml.safe_dump(portable.shared(item.data), allow_unicode=True, sort_keys=False)
            row = {"kind": item.kind, "name": item.name, "file": f"items/{i}"}
            files[row["file"]] = made = Path(folder) / f"item-{i}"
            made.write_text(data)
            if item.wall:
                portable.check_asset(Path(item.wall))
                copy = Path(folder) / f"media-{i}"
                with copy.open("xb") as f:
                    ext = scrub.clean(Path(item.wall), f)
                copy = copy.rename(copy.with_suffix(ext))
                portable.check_asset(copy)
                files[f"media/{i}{ext}"] = copy
                row |= {"wallpaper": f"media/{i}{ext}", "crop": asdict(item.crop)}
            rows.append(row)
        found = {}
        for name, file in files.items():
            with file.open("rb") as f:
                found[name] = {"size": file.stat().st_size, "sha256": summed(f)}
        manifest = {"format": "scry88-pack", "version": VERSION, "needs": "0.9", "screens": list(SCREENS), **about, "items": rows, "files": found}
        checked(json.loads(json.dumps(manifest)))
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
            tmp = Path(out.name)
        try:
            with zipfile.ZipFile(tmp, "w", allowZip64=False) as z:
                z.writestr("pack.json", json.dumps(manifest, ensure_ascii=False, indent=1))
                for name, file in files.items():
                    with file.open("rb") as src, z.open(name, "w") as out:
                        portable.transfer(src, out)
            result = read(tmp)
            os.replace(tmp, dest)
            result.path = dest
        finally:
            tmp.unlink(missing_ok=True)
    return result


# The catalog. It ships with the app or not at all, so a pack cannot bring its own.


def catalog(path=None):
    """What reviewers said about packs, by the digest of the exact file."""
    path = path or Path(__file__).with_name("catalog.json")
    try:
        with Path(path).open("rb") as f:
            return read_catalog(f.read(4 << 20))
    except (OSError, ValueError):
        return {}


def read_catalog(text):
    try:
        data = json.loads(text)
        if set(data) != {"format", "version", "packs"} or data["format"] != "scry88-catalog" or data["version"] != 1 or len(data["packs"]) > 5000:
            raise ValueError
        found = {}
        for row in data["packs"]:
            if set(row) != {"id", "release", "sha256", "size", "author", "license", "screens", "sensors", "private", "providers", "media", "review"}:
                raise ValueError
            if not (ID.fullmatch(row["id"]) and RELEASE.fullmatch(row["release"]) and HASH.fullmatch(row["sha256"]) and type(row["size"]) is int and row["license"] in LICENSES):
                raise ValueError
            if set(row["author"]) != {"name", "verified"} or type(row["author"]["verified"]) is not bool:
                raise ValueError
            words(row["author"]["name"], 64)
            review = row["review"]
            if set(review) != {"status", "date", "note"} or review["status"] not in STATUS or not re.fullmatch(r"\d{4}-\d\d-\d\d", review["date"]):
                raise ValueError
            words(review["note"], 300, True)
            if row["sha256"] in found:
                raise ValueError
            found[row["sha256"]] = row
        return found
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        raise ValueError("Damaged or unknown catalog") from exc


def opinion(digest, known=None):
    """(status, sentence) about exactly this file."""
    row = (catalog() if known is None else known).get(digest)
    if not row:
        return "", "Nobody has reviewed this file for Scry88."
    who = f"{row['author']['name']} is a confirmed publisher." if row["author"]["verified"] else "The publisher's name is not confirmed."
    review = row["review"]
    said = {
        "submitted": "Waiting for a review.", "reviewed": f"Reviewed on {review['date']}.",
        "rejected": "Did not pass its review.", "withdrawn": f"Withdrawn on {review['date']}.",
    }[review["status"]]
    return review["status"], " ".join(filter(None, (said, review["note"], who)))


# Installing


def records():
    return library.directory().parent / "packs"


def installed():
    """What is installed, by pack id. Damaged records are left out."""
    found = {}
    if records().is_dir():
        for file in sorted(records().glob("*.json"))[:500]:
            try:
                with file.open("rb") as f:
                    row = json.loads(f.read(1 << 20))
                if row["id"] == file.stem and isinstance(row["files"], dict) and isinstance(row["media"], list):
                    found[row["id"]] = row
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                continue
    return found


def free_name(name, taken):
    n, i = name, 2
    while n.casefold() in taken:
        n, i = f"{name[:44]} {i}", i + 1
    taken.add(n.casefold())
    return n


def install(pack, known=None):
    """Store everything or nothing. Return the new record."""
    if opinion(pack.digest, known)[0] in ("withdrawn", "rejected"):
        raise ValueError("This pack was withdrawn or did not pass its review.")
    old = installed().get(pack.id)
    changes, leaving = removal(old) if old else ({}, [])
    assets = library.directory().parent / "assets"
    placed, added = {}, []
    try:
        if pack.media:
            assets.mkdir(mode=0o700, parents=True, exist_ok=True)
            with pack.path.open("rb") as f, zipfile.ZipFile(f) as z:
                for name, (size, digest) in pack.media.items():
                    placed[name], new = place(z, name, digest, assets)
                    if new:
                        added.append(placed[name])
        gone = {p for p, data in changes.items() if data is None}
        have = {p.stem.casefold() for p in library.directory().glob("*.yaml") if p not in gone}
        presets = {n.casefold() for n, p in widgetfile.presets().items() if p not in gone}
        files, record = {}, {k: getattr(pack, k) for k in ("id", "name", "release", "author", "license")}
        for i, item in enumerate(pack.items, 1):
            if item.kind == "theme":
                dest = library.directory() / (free_name(item.name, have) + ".yaml")
                data = theme.encode(item.data)
                if item.wall:
                    changes[media.binding(dest)] = media.packed(placed[item.wall], item.crop)
            else:
                name = free_name(item.name, presets)
                dest = widgetfile.shelf() / f"{pack.id}-{i}{widgetfile.SUFFIX}"
                if dest.exists() and dest not in gone:
                    dest = widgetfile.shelf() / f"{pack.id}-{pack.release}-{pack.digest[:8]}-{i}{widgetfile.SUFFIX}"
                data = widgetfile.dump({**item.data, "name": name}).encode()
            changes[dest] = data
            files[str(dest)] = store.digest(data)
        kept = [str(p) for p in added] + [m for m in (old or {}).get("media", []) if Path(m) in placed.values()]
        record |= {"sha256": pack.digest, "sources": sorted(pack.sources), "files": files, "media": kept}
        changes[records() / (pack.id + ".json")] = json.dumps(record).encode()
        store.commit(changes)
    except BaseException:
        for file in added:
            file.unlink(missing_ok=True)
        raise
    if old:
        sweep(m for m in old["media"] if m not in kept)
    return record


def place(z, name, digest, assets):
    """Check one wallpaper and store it under its digest. Return the path and whether it is new."""
    target = assets / (digest + Path(name).suffix)
    if target.is_file() and not target.is_symlink():
        with target.open("rb") as f:
            if summed(f) == digest:
                return target, False
    with tempfile.NamedTemporaryFile(dir=assets, suffix=target.suffix, delete=False) as out:
        tmp = Path(out.name)
        try:
            with z.open(name) as src:
                if portable.transfer(src, out) != digest:
                    raise ValueError("This pack was changed after it was made.")
            out.flush()
            os.fsync(out.fileno())
            portable.check_asset(tmp)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
    return target, True


def removal(record):
    """Changes that take a pack away, and the names of files the user has changed, which stay."""
    changes, leaving = {}, []
    for name, digest in record["files"].items():
        file = Path(name)
        if file.parent not in (library.directory(), widgetfile.shelf()) or file.is_symlink():
            continue
        now = store.fingerprint(file)
        if now is None:
            continue
        if now != digest:
            leaving.append(file.stem)
            continue
        changes[file] = None
        if file.parent == library.directory():
            changes[media.binding(file)] = None
    return changes, leaving


def remove(id):
    """Take a pack away. Return the names of changed files that stayed."""
    record = installed().get(id)
    if not record:
        raise ValueError("This pack is not installed.")
    changes, leaving = removal(record)
    changes[records() / (id + ".json")] = None
    store.commit(changes)
    sweep(record["media"])
    return leaving


def sweep(files):
    """Delete a pack's wallpapers that no dashboard or theme uses."""
    files = {str(f) for f in files}
    if not files:
        return
    used = set()
    folder = media.binding("x").parent
    for link in folder.glob("*.json") if folder.is_dir() else ():
        try:
            used.add(json.loads(link.read_text())["path"])
        except (OSError, ValueError, KeyError, TypeError):
            # When in doubt, everything stays.
            return
    assets = library.directory().parent / "assets"
    for name in files - used:
        file = Path(name)
        if file.parent == assets and not file.is_symlink():
            file.unlink(missing_ok=True)


def summary(pack, names, known=None):
    """What the user should know before installing, as (heading, sentence) rows."""
    themes = [i.name for i in pack.items if i.kind == "theme"]
    widgets = [i.name for i in pack.items if i.kind == "widget"]
    rows = [("Contains", "; ".join(
        f"{len(found)} {word}{'s' if len(found) != 1 else ''}: {', '.join(found)}" for word, found in (("theme", themes), ("widget", widgets)) if found
    ))]
    rows.append(("Made by", f"{pack.author}, as the file says. License: {pack.license}"))
    rows.append(("Review", opinion(pack.digest, known)[1]))
    here, missing = [], []
    for s in sorted(pack.sources - set(styles.SPECIAL) - set(pack.outside)):
        source, found = widgetfile.resolve(s, names)
        (here if found else missing).append(names[source] if found else widgetfile.WORDS.get(s, s))
    if here:
        rows.append(("Reads", ", ".join(dict.fromkeys(here))))
    if missing:
        rows.append(("Not on this computer", ", ".join(missing)))
    if pack.private:
        rows.append(("Private", "It has places for " + ", ".join(PRIVATE[s] for s in pack.private) + "."))
    if pack.outside:
        rows.append(("Other programs", "Shows data from " + ", ".join(pack.outside) + ". You turn those on yourself."))
    if pack.media:
        size = sum(s for s, _ in pack.media.values())
        rows.append(("Pictures and video", f"{len(pack.media)} wallpaper{'s' if len(pack.media) > 1 else ''}, {size / 1048576:.1f} MB. They are checked and copied to this computer."))
    old = installed().get(pack.id)
    if old:
        new = set(pack.private) | set(pack.outside)
        new -= set(old.get("sources", ()))
        rows.append(("Replaces", f"{old['name']} {old['release']} by {old['author']}. Themes you changed stay." + (" New in this one: " + ", ".join(PRIVATE.get(s, s) for s in sorted(new)) + "." if new else "")))
    rows.append(("Afterwards", "Themes appear under Themes, widgets under Presets and files. Your dashboards and the panel stay as they are."))
    return rows
