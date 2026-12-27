"""Remove personal metadata from media before it is shared.

Pictures keep their exact pixels: only the blocks that hold metadata are dropped.
Anything that cannot be cleaned is refused, never passed through."""

import struct
import subprocess
import zlib
from pathlib import Path

from . import media

LIMIT = 128 * 1024 * 1024
TIMEOUT = 120


class Unreadable(ValueError):
    def __init__(self):
        super().__init__(
            "Could not remove metadata from this file. Export the layout only, or convert the picture first."
        )


def orientation(exif):
    """Read the rotation tag. Without it a cleaned photo could appear sideways."""
    data = exif.removeprefix(b"Exif\0\0")
    order = {b"II": "<", b"MM": ">"}.get(data[:2])
    if not order:
        return 1
    try:
        (start,) = struct.unpack_from(order + "I", data, 4)
        (count,) = struct.unpack_from(order + "H", data, start)
        for i in range(min(count, 256)):
            tag, kind, n, value = struct.unpack_from(
                order + "HHIH", data, start + 2 + 12 * i
            )
            if tag == 0x112 and kind == 3 and n == 1 and 1 <= value <= 8:
                return value
    except struct.error:
        pass
    return 1


def rotation_only(value):
    """A minimal EXIF block that holds the rotation and nothing else."""
    return b"MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + bytes(
        [0, value, 0, 0, 0, 0, 0, 0]
    )


def jpeg(data):
    if data[:2] != b"\xff\xd8":
        raise Unreadable
    out = [b"\xff\xd8"]
    turn = 1
    i = 2
    while True:
        if data[i : i + 1] != b"\xff":
            raise Unreadable
        while data[i + 1 : i + 2] == b"\xff":
            i += 1
        marker = data[i + 1]
        if marker == 0xD9:
            out.append(b"\xff\xd9")
            break
        if marker == 1 or 0xD0 <= marker <= 0xD8:
            raise Unreadable
        (length,) = struct.unpack_from(">H", data, i + 2)
        end = i + 2 + length
        if length < 2 or end > len(data):
            raise Unreadable
        body = data[i + 4 : end]
        if marker == 0xE1 and body.startswith(b"Exif\0\0"):
            turn = orientation(body)
        # Keep only the segments that affect color or decoding.
        if (
            (marker == 0xE0 and body.startswith(b"JFIF\0"))
            or (marker == 0xE2 and body.startswith(b"ICC_PROFILE\0"))
            or (marker == 0xEE and body.startswith(b"Adobe"))
            or not (0xE0 <= marker <= 0xEF or marker == 0xFE)
        ):
            # A JFIF header may hold a thumbnail of the uncropped original.
            if marker == 0xE0:
                body = body[:12] + b"\0\0"
            out.append(struct.pack(">BBH", 0xFF, marker, len(body) + 2) + body)
        i = end
        if marker == 0xDA:
            # Copy compressed data up to the next real marker.
            start = i
            while True:
                i = data.find(b"\xff", i)
                if i < 0 or i + 1 >= len(data):
                    raise Unreadable
                if data[i + 1] == 0 or 0xD0 <= data[i + 1] <= 0xD7:
                    i += 2
                elif data[i + 1] == 0xFF:
                    i += 1
                else:
                    break
            out.append(data[start:i])
    if turn != 1:
        body = b"Exif\0\0" + rotation_only(turn)
        out.insert(1, struct.pack(">BBH", 0xFF, 0xE1, len(body) + 2) + body)
    return b"".join(out)


def png(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Unreadable
    out = [data[:8]]
    keep = b"IHDR PLTE IDAT IEND tRNS gAMA cHRM sRGB iCCP cICP sBIT bKGD pHYs acTL fcTL fdAT".split()
    i = 8
    while True:
        (length,) = struct.unpack_from(">I", data, i)
        kind = data[i + 4 : i + 8]
        end = i + 12 + length
        if end > len(data):
            raise Unreadable
        if kind in keep:
            out.append(data[i:end])
        elif kind == b"eXIf":
            turn = orientation(data[i + 8 : end - 4])
            if turn != 1:
                body = kind + rotation_only(turn)
                out.append(
                    struct.pack(">I", len(body) - 4)
                    + body
                    + struct.pack(">I", zlib.crc32(body))
                )
        elif not kind[:1].islower():
            raise Unreadable
        i = end
        if kind == b"IEND":
            return b"".join(out)


def webp(data):
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise Unreadable
    end = 8 + struct.unpack_from("<I", data, 4)[0]
    if end > len(data):
        raise Unreadable
    out = []
    turn = 1
    i = 12
    while i + 8 <= end:
        kind = data[i : i + 4]
        (length,) = struct.unpack_from("<I", data, i + 4)
        stop = i + 8 + length + length % 2
        if i + 8 + length > end:
            raise Unreadable
        body = data[i + 8 : i + 8 + length]
        if kind == b"EXIF":
            turn = orientation(body)
        elif kind in (b"VP8X", b"VP8 ", b"VP8L", b"ALPH", b"ANIM", b"ANMF", b"ICCP"):
            out.append([kind, body])
        i = stop
    for chunk in out:
        if chunk[0] == b"VP8X" and chunk[1]:
            # Clear the EXIF and XMP flags, then restore EXIF for rotation alone.
            flags = chunk[1][0] & ~0x0C | (0x08 if turn != 1 else 0)
            chunk[1] = bytes([flags]) + chunk[1][1:]
    if turn != 1:
        out.append([b"EXIF", rotation_only(turn)])
    body = b"WEBP" + b"".join(
        kind + struct.pack("<I", len(b)) + b + b"\0" * (len(b) % 2) for kind, b in out
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def gif(data):
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise Unreadable
    i = 13 + (3 * 2 ** ((data[10] & 7) + 1) if data[10] & 0x80 else 0)
    out = [data[:i]]

    def blocks(i):
        while data[i]:
            i += data[i] + 1
        return i + 1

    while True:
        kind = data[i]
        if kind == 0x3B:
            return b"".join([*out, b"\x3b"])
        start = i
        if kind == 0x21:
            label = data[i + 1]
            i = blocks(i + 2)
            # Timing and looping are needed. Comments, text and XMP are not.
            if label == 0xF9 or (
                label == 0xFF
                and data[start + 3 : start + 14] in (b"NETSCAPE2.0", b"ANIMEXTS1.0")
            ):
                out.append(data[start:i])
        elif kind == 0x2C:
            flags = data[i + 9]
            i += 10 + (3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0)
            i = blocks(i + 1)
            out.append(data[start:i])
        else:
            raise Unreadable


PICTURES = {
    ".jpg": jpeg,
    ".jpeg": jpeg,
    ".png": png,
    ".apng": png,
    ".webp": webp,
    ".gif": gif,
}


# Notes a camera or editor can put inside the picture stream itself, by codec. The
# numbers are what FFmpeg must leave out. Other codecs cannot be cleaned without loss.
NOTES = {"h264": "6", "hevc": "39|40", "av1": "5", "mpeg2video": "178", "vp8": "", "vp9": ""}


def codec(path):
    data = media.isolated(path, [
        "/usr/bin/ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0",
        "-protocol_whitelist", "file", "-f", media.VIDEO[path.suffix.lower()], "-i", "/proc/self/fd/0",
    ], probe=True)  # fmt: skip
    # A comma follows when the stream has more to tell, such as how a phone was held.
    return data.decode("ascii", "replace").strip().split(",")[0]


def video(path, output):
    """Copy the picture stream without audio, tags, chapters or notes inside it. Return a suffix."""
    notes = NOTES.get(codec(path))
    if notes is None:
        raise ValueError(
            "This kind of video can hold hidden details that cannot be removed. Export the layout only, or convert the video to H.264 first."
        )
    source = media.VIDEO[path.suffix.lower()]
    target, suffix = ("mp4", ".mp4") if source == "mov" else ("matroska", ".mkv")
    args = [
        "/usr/bin/ffmpeg", "-nostdin", "-v", "error",
        "-fflags", "+genpts",
        "-protocol_whitelist", "file", "-f", source, "-i", "/proc/self/fd/0",
        "-map", "0:v:0", "-c", "copy", *(["-bsf:v", "filter_units=remove_types=" + notes] if notes else []), "-an", "-sn", "-dn",
        "-map_metadata", "-1", "-map_metadata:s:v", "-1", "-map_chapters", "-1",
        "-fflags", "+bitexact",
        *(["-movflags", "frag_keyframe+empty_moov"] if target == "mp4" else []),
        "-f", target, "pipe:1",
    ]  # fmt: skip
    proc = media.isolated(path, args)
    try:
        total = 0
        while chunk := proc.stdout.read(131072):
            total += len(chunk)
            if total > LIMIT:
                raise ValueError("Wallpaper exceeds 128 MiB")
            output.write(chunk)
        if proc.wait(timeout=TIMEOUT) or not total:
            raise Unreadable
    except subprocess.TimeoutExpired as exc:
        raise Unreadable from exc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    return suffix


def clean(path, output):
    """Write a copy of path without metadata. Return the file suffix to use."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in media.VIDEO:
        return video(path, output)
    if ext not in PICTURES:
        raise ValueError("Unsupported wallpaper format")
    with path.open("rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Wallpaper exceeds 128 MiB")
    try:
        output.write(PICTURES[ext](data))
    except (struct.error, IndexError) as exc:
        raise Unreadable from exc
    return ext
