"""Version 1 .scrytheme. Metadata is removed on export. Import stores media as received."""

import hashlib
import json
import os
import stat
import struct
import tempfile
import zipfile
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import yaml

from . import media, scrub, theme

MAX_ASSET = 128 * 1024 * 1024
CHUNK = 128 * 1024
IMAGES = {
    ".png": "PNG",
    ".apng": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
    ".gif": "GIF",
}
SUFFIXES = set(IMAGES) | set(media.VIDEO)


def check_asset(path):
    ext = path.suffix.lower()
    if ext in media.VIDEO:
        media.video_args(path)
    elif ext in IMAGES:
        media.isolated(path, ["verify", IMAGES[ext]], probe=True)
    else:
        raise ValueError("Unsupported wallpaper format")


def transfer(src, dst, limit=MAX_ASSET):
    digest = hashlib.sha256()
    total = 0
    while block := src.read(CHUNK):
        total += len(block)
        if total > limit:
            raise ValueError(f"A media file exceeds {limit >> 20} MiB")
        dst.write(block)
        digest.update(block)
    return digest.hexdigest()


def shared(doc):
    """A copy without the names of apps and players on this computer, and with videos silent."""
    doc = deepcopy(doc)
    for w in doc["widgets"]:
        if w.get("visible", {}).get("when") == "running":
            del w["visible"]
        w.get("style", {}).pop("sound", None)
        w.pop("player", None)
        w.pop("paper", None)
        w.pop("paper_crop", None)
    return doc


def export(dest, doc, wall=None, crop=media.Crop()):
    theme.validate(doc)
    data = yaml.safe_dump(shared(doc), allow_unicode=True, sort_keys=False).encode()
    if len(data) > theme.LIMIT:
        raise ValueError("Layout too large")
    dest = Path(dest)
    if wall:
        wall = Path(wall)
        if dest.resolve() == wall.resolve():
            raise ValueError("Choose a separate file")
        if not wall.is_file() or wall.stat().st_size > MAX_ASSET:
            raise ValueError("Choose a wallpaper file up to 128 MiB")
        check_asset(wall)
        with tempfile.TemporaryDirectory(prefix="scry88-share-") as folder:
            copy = Path(folder) / "wallpaper"
            with copy.open("xb") as f:
                ext = scrub.clean(wall, f)
            copy = copy.rename(copy.with_suffix(ext))
            check_asset(copy)
            bundle(dest, data, crop, copy)
        return
    bundle(dest, data, crop, None)


def bundle(dest, data, crop, wall):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as output:
        tmp = Path(output.name)
        try:
            with zipfile.ZipFile(output, "w", allowZip64=False) as z:
                z.writestr("layout.yaml", data)
                z.writestr(
                    "manifest.json",
                    json.dumps({"version": 1, "crop": asdict(crop)}, allow_nan=False),
                )
                if wall:
                    with (
                        wall.open("rb") as src,
                        z.open("wallpaper" + wall.suffix.lower(), "w") as dst,
                    ):
                        transfer(src, dst)
            output.flush()
            os.fsync(output.fileno())
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)


def check_directory(f):
    # Bound the directory before ZipFile builds its in-memory entry index.
    size = os.fstat(f.fileno()).st_size
    if not 42 <= size <= MAX_ASSET + theme.LIMIT + 8192:
        raise ValueError("Invalid bundle size")
    f.seek(-42, 2)
    tail = f.read(42)
    sig, disk, first, count, n, length, start, comment = struct.unpack(
        "<4s4H2LH", tail[20:]
    )
    if (
        sig != b"PK\x05\x06"
        or disk
        or first
        or count != n
        or n not in (2, 3)
        or comment
        or length > 4096
        or start + length != size - 22
        or tail[:4] == b"PK\x06\x07"
    ):
        raise ValueError("Invalid theme directory")


def unpack(path, assets, approve):
    try:
        with Path(path).open("rb") as f:
            check_directory(f)
            with zipfile.ZipFile(f) as z:
                entries = z.infolist()
                names = {i.filename for i in entries}
                required = {"layout.yaml", "manifest.json"}
                if (
                    not required <= names
                    or len(names) != len(entries)
                    or len(entries) > 3
                ):
                    raise ValueError("Invalid theme entries")
                for i in entries:
                    limit = {"layout.yaml": theme.LIMIT, "manifest.json": 1024}.get(
                        i.filename, MAX_ASSET
                    )
                    if (
                        i.orig_filename != i.filename
                        or i.flag_bits
                        or i.compress_type != zipfile.ZIP_STORED
                        or i.compress_size != i.file_size
                        or not 0 < i.file_size <= limit
                        or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)
                    ):
                        raise ValueError("Invalid theme member")
                doc = yaml.load(z.read("layout.yaml").decode(), Loader=theme.Loader)
                theme.validate(doc)
                meta = json.loads(z.read("manifest.json"))
                if (
                    not isinstance(meta, dict)
                    or set(meta) != {"version", "crop"}
                    or type(meta["version"]) is not int
                    or meta["version"] != 1
                ):
                    raise ValueError("Unsupported theme")
                fields = meta["crop"]
                if (
                    not isinstance(fields, dict)
                    or set(fields) != {"zoom", "x", "y"}
                    or any(type(v) not in (float, int) for v in fields.values())
                ):
                    raise ValueError("Invalid framing")
                crop = media.Crop(**fields)
                if names == required:
                    return doc, None, crop
                name = (names - required).pop()
                ext = Path(name).suffix
                if ext not in SUFFIXES or name != "wallpaper" + ext:
                    raise ValueError("Unexpected wallpaper entry")
                if not approve(ext, z.getinfo(name).file_size):
                    return None
                assets.mkdir(mode=0o700, parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    dir=assets, suffix=ext, delete=False
                ) as output:
                    tmp = Path(output.name)
                    try:
                        with z.open(name) as src:
                            digest = transfer(src, output)
                        output.flush()
                        os.fsync(output.fileno())
                        check_asset(tmp)
                        target = assets / (digest + ext)
                        os.replace(tmp, target)
                        return doc, target, crop
                    finally:
                        tmp.unlink(missing_ok=True)
    except (
        zipfile.BadZipFile,
        EOFError,
        OverflowError,
        struct.error,
        SyntaxError,
        RuntimeError,
        IndexError,
        KeyError,
    ) as exc:
        raise ValueError("Invalid portable theme") from exc
