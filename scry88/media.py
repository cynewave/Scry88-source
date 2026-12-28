"""Local wallpapers. Layout YAML never chooses a file or a decoder."""

import fcntl
import hashlib
import json
import math
import os
import select
import struct
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image

from . import resources, sound, store

FPS = 12
FORMATS = ["JPEG", "PNG", "WEBP", "GIF"]
VIDEO = {
    ".avi": "avi",
    ".mp4": "mov",
    ".mov": "mov",
    ".m4v": "mov",
    ".mkv": "matroska",
    ".webm": "matroska",
}


@dataclass(frozen=True)
class Crop:
    zoom: float = 1
    x: float = 0.5
    y: float = 0.5

    def __post_init__(self):
        if not (0.01 <= self.zoom <= 8 and 0 <= self.x <= 1 and 0 <= self.y <= 1):
            raise ValueError("Invalid wallpaper framing")


def paper_crop(widget):
    return Crop(**widget.get("paper_crop", {}))


def geometry(src, dst, crop, fit="cover"):
    sw, sh = src
    w, h = dst
    if fit == "stretch":
        a, b = w * crop.zoom, h * crop.zoom
    else:
        scale = (min if fit == "contain" else max)(w / sw, h / sh) * crop.zoom
        a, b = sw * scale, sh * scale
    return (w - a) * crop.x, (h - b) * crop.y, a, b


def sample(frame, size, affine, fill=None):
    """Draw a part of a picture at another size."""
    sx, _, x, _, sy, y = affine
    right, bottom = x + sx * size[0], y + sy * size[1]
    if (
        0 < sx <= 1 and 0 < sy <= 1 and frame.mode == "RGB"
        and x > -0.001 and y > -0.001 and right < frame.width + 0.001 and bottom < frame.height + 0.001
    ):
        # Enlarging this way gives the same picture in about a third of the time.
        box = max(0, x), max(0, y), min(frame.width, right), min(frame.height, bottom)
        return frame.resize(size, Image.Resampling.BILINEAR, box=box)
    return frame.transform(
        size, Image.Transform.AFFINE, affine, resample=Image.Resampling.BILINEAR, fillcolor=fill
    )


def compose(frame, size, crop):
    x, y, a, b = geometry(frame.size, size, crop)
    scale = frame.width / a
    return sample(frame, size, (scale, 0, -x * scale, 0, scale, -y * scale), "#080e18")


def behind(frame, size, crop, doc):
    """The wallpaper as a dashboard shows it, faded toward the background color."""
    wall = compose(frame, size, crop)
    seen = doc.get("wallpaper_opacity", 1)
    return wall if seen == 1 else Image.blend(Image.new("RGB", size, doc["background"]), wall.convert("RGB"), seen)


def binding(layout):
    root = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "scry88"
        / "wallpapers"
    )
    digest = hashlib.sha256(os.fsencode(Path(layout).resolve())).hexdigest()
    return root / (digest + ".json")


def packed(path, crop):
    if path:
        data = {"path": str(Path(path).resolve()), "crop": asdict(crop)}
        return json.dumps(data).encode()


def save_binding(layout, path, crop):
    store.commit({binding(layout): packed(path, crop)})


def load_binding(layout):
    try:
        obj = json.loads(binding(layout).read_text())
        if isinstance(obj["path"], str) and Path(obj["path"]).is_absolute():
            return obj["path"], Crop(**obj["crop"])
    except (OSError, TypeError, KeyError, ValueError):
        pass
    return None, Crop()


def check_size(w, h):
    if not (0 < w <= 16384 and 0 < h <= 16384 and w * h <= 32000000):
        raise ValueError("Wallpaper exceeds 32 MP or 16,384 pixels on one side")


def isolated(path, args, *, probe=False, extra=()):
    # A single read-only regular file on stdin. No inherited USB, GUI or home environment.
    import stat

    path = Path(path)
    if not path.is_file():
        raise ValueError("Expected a local media file")
    command = [
        sys.executable,
        "-I",
        "-B",
        str(Path(__file__).with_name("_decoder.py")),
        *args,
    ]
    with path.open("rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("Expected a regular file")
        opts = dict(
            stdin=f,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={
                "LC_ALL": "C",
                "OPENBLAS_NUM_THREADS": "1",
                # Return each frame's memory to Linux instead of pooling it per thread.
                "MALLOC_ARENA_MAX": "1",
                "MALLOC_MMAP_THRESHOLD_": "131072",
            },
            cwd="/",
            pass_fds=extra,
        )
        if probe:
            try:
                with subprocess.Popen(command, **opts) as proc:
                    try:
                        # Bound both probe output and time, even for a broken decoder.
                        deadline = time.monotonic() + 6
                        result = bytearray()
                        while True:
                            wait = max(0, deadline - time.monotonic())
                            if not select.select([proc.stdout], [], [], wait)[0]:
                                raise ValueError("Media probe timed out")
                            chunk = os.read(proc.stdout.fileno(), 4096)
                            if not chunk:
                                break
                            result.extend(chunk)
                            if len(result) > 16384:
                                raise ValueError("Excessive media metadata")
                        if proc.wait(timeout=max(0, deadline - time.monotonic())):
                            raise ValueError(
                                "Isolated media check failed. Check format, Landlock and libseccomp."
                            )
                        return result
                    finally:
                        if proc.poll() is None:
                            proc.kill()
            except subprocess.SubprocessError as exc:
                raise ValueError(
                    "Isolated media check failed. Check format, Landlock and libseccomp."
                ) from exc
        return subprocess.Popen(command, **opts)


def window(source, view):
    """The part of a picture that shows, in its own pixels, or None if it does not fill the view."""
    size, crop = view
    x, y, a, b = geometry(source, size, crop)
    if x > 0 or y > 0 or x + a < size[0] - 0.01 or y + b < size[1] - 0.01:
        return None
    scale = source[0] / a
    return tuple(max(low, round(n * scale)) for n, low in ((size[0], 1), (size[1], 1), (-x, 0), (-y, 0)))


def video_args(path, *, widget=False, box=None, loop=True, audio=None, mode=None, view=None):
    """audio is where to write samples. Return the size, the command and if it has sound."""
    args = [
        "-protocol_whitelist",
        "file",
        "-f",
        VIDEO[path.suffix.lower()],
        "-i",
        "/proc/self/fd/0",
    ]
    try:
        data = isolated(
            path,
            [
                "/usr/bin/ffprobe",
                "-v",
                "error",
                *([] if audio else ["-select_streams", "v:0"]),
                "-show_entries",
                "stream=codec_type,width,height:stream_side_data=rotation",
                "-of",
                "json",
                *args,
            ],
            probe=True,
        )
        streams = json.loads(data)["streams"]
        stream = next(s for s in streams if s.get("codec_type") == "video")
        audible = any(s.get("codec_type") == "audio" for s in streams)
        w, h = stream["width"], stream["height"]
        if type(w) is not int or type(h) is not int:
            raise ValueError("Invalid dimensions")
        check_size(w, h)
        if any(
            abs(s.get("rotation", 0)) % 180 == 90
            for s in stream.get("side_data_list", [])
        ):
            w, h = h, w
    except (
        StopIteration,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        subprocess.SubprocessError,
        OSError,
    ) as exc:
        raise ValueError(
            "Cannot read video. Check FFmpeg and the local video file."
        ) from exc
    ratio = min(1, 1920 / max(w, h), math.sqrt(2073600 / (w * h)))
    if widget:
        ratio = min(ratio, 960 / max(w, h), math.sqrt(518400 / (w * h)))
    if box:
        ratio = min(ratio, max(box[0] / w, box[1] / h))
    mode = mode or resources.mode
    ratio *= mode.detail
    size = tuple(max(1, math.ceil(n * ratio - 1e-6)) for n in (w, h))
    cut = ""
    if view and (part := window((w, h), view)):
        # Leave out what the panel would never show, before the costly steps. Also in Eco:
        # enlarging a smaller picture for every frame costs more than decoding this one.
        size = view[0]
        cut = "crop=%d:%d:%d:%d," % part
    return size, [
        "/usr/bin/ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-cpucount",
        "2",
        "-threads",
        "1",
        # Read at playback speed. Otherwise FFmpeg fills its queues with raw frames.
        "-re",
        *(["-stream_loop", "-1"] if loop else []),
        *args,
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-threads:v",
        "1",
        "-filter_threads",
        "1",
        "-vf",
        f"fps={mode.fps},{cut}scale={size[0]}:{size[1]}",
        "-pix_fmt",
        "rgb24",
        "-flush_packets",
        "1",
        "-f",
        "rawvideo",
        "pipe:1",
        *(sound.output_args(audio) if audio and audible else []),
    ], audible


class Missing:
    """Stands in for a wallpaper that cannot be opened now, so that saving never forgets it."""

    missing = True
    frame = None
    animated = paused = False

    def __init__(self, path, problem):
        self.path = Path(path).resolve()
        self.error = f"Wallpaper unavailable. {problem}"

    def close(self):
        pass


def wallpaper(path):
    """A dashboard's own wallpaper, or its stand-in."""
    try:
        return Background(path)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        return Missing(path, exc)


class Background:
    """Keep a single most recent frame. Decode independently of the GUI and USB.

    box is the largest area the picture must fill. Decoding never goes above it.
    Without loop, a video sets finished and keeps its last frame.
    A volume above 0 also plays the sound of a video."""

    missing = False

    def __init__(self, path, *, widget=False, box=None, loop=True, volume=0, still_only=False, view=None):
        self.path = Path(path).resolve()
        self.still_only = still_only
        if still_only and self.path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            raise ValueError("Choose a still JPEG, PNG, GIF or WebP image.")
        self.mode = resources.mode
        if not self.path.is_file():
            raise ValueError("Select a local file")
        self.stop = threading.Event()
        self.paused = False
        self.proc = None
        self.thread = None
        self.error = ""
        self.loop = loop
        self.finished = False
        self.animated = False
        self.frame = None
        # True if a video already comes cut to the view, so drawing it is only a copy.
        self.framed = False
        self.sink = None
        pipe = ()
        if self.path.suffix.lower() in VIDEO:
            if volume:
                pipe = os.pipe()
            try:
                size, args, audible = video_args(
                    self.path, widget=widget, box=box, loop=loop, audio=pipe and pipe[1], mode=self.mode, view=view
                )
            except BaseException:
                self.shut(pipe)
                raise
            if pipe and not audible:
                self.shut(pipe)
                pipe = ()
            self.animated = True
            self.framed = "crop=" in args[args.index("-vf") + 1]
        else:
            size = None
            mode = "widget" if widget else "image"
            args = [mode + (":%dx%d" % box if box else ""), *FORMATS]
        try:
            self.proc = isolated(self.path, args, extra=pipe[1:])
        except BaseException:
            self.shut(pipe)
            raise
        if pipe:
            os.close(pipe[1])
            self.sink = sound.Sink(pipe[0], volume)
        try:
            # Fewer wakeups per frame than the 64 KiB default. Linux may refuse it.
            fcntl.fcntl(self.proc.stdout, fcntl.F_SETPIPE_SZ, 262144)
        except OSError:
            pass
        try:
            self.start(lambda: self.video(size))
            deadline = time.monotonic() + 7
            while self.frame is None and not self.error and time.monotonic() < deadline:
                time.sleep(0.01)
            if self.frame is None:
                raise ValueError(self.error or "Decoder timed out")
        except BaseException:
            self.close()
            raise
        if not self.animated:
            self.close()

    @staticmethod
    def shut(pipe):
        for fd in pipe:
            os.close(fd)

    @property
    def volume(self):
        return self.sink.volume if self.sink else 0

    @volume.setter
    def volume(self, value):
        if self.sink:
            self.sink.volume = value

    def start(self, fn):
        def worker():
            try:
                fn()
            except Exception as exc:
                if not self.stop.is_set():
                    self.error = f"Playback stopped: {exc}"

        self.thread = threading.Thread(target=worker, daemon=True)
        self.thread.start()

    def video(self, size):
        while not self.stop.is_set():
            if self.paused:
                self.stop.wait(0.08)
                continue
            start = time.monotonic()
            if size is None:
                header = self.proc.stdout.read(9)
                if len(header) != 9:
                    raise ValueError(
                        "Isolated decoder failed. Check format, Landlock and libseccomp."
                    )
                width, height, motion = struct.unpack("!IIB", header)
                if not (
                    0 < width <= 4096
                    and 0 < height <= 4096
                    and width * height <= 4194304
                    and motion <= 1
                ):
                    raise ValueError("Invalid decoder frame")
                if motion and self.still_only:
                    raise ValueError("Animated backgrounds are only available for the panel. Choose a still image.")
                self.animated = bool(motion)
                dims = (width, height)
            else:
                dims = size
            count = math.prod(dims) * 3
            data = self.proc.stdout.read(count)
            if not data and not self.loop and self.frame is not None:
                self.finished = True
                return
            if len(data) != count:
                raise ValueError("Incomplete media frame")
            self.frame = Image.frombytes("RGB", dims, data)
            self.updated = time.monotonic()
            del data
            if not self.animated:
                return
            # Slightly faster than FFmpeg's own pace, so that its queues stay empty.
            self.stop.wait(max(0, 0.97 / self.mode.fps - (time.monotonic() - start)))

    def close(self):
        self.stop.set()
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=0.35)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
        if self.sink:
            self.sink.close()
        if self.thread:
            self.thread.join(timeout=1)
        if self.proc:
            self.proc.stdout.close()
