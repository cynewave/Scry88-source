"""Display models. Everything that differs between them is here and in their drivers.

A dashboard is drawn the same way for every model: 480×1920, or 1920×480 when turned.
The adapter fits that picture to its display, encodes and sends it. docs/adapters.md
says what a new model needs before it may be added."""

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from . import devices

VERSION = 1
CANVAS = (480, 1920)
TURNS = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


@dataclass(frozen=True)
class Found:
    model: str
    port: str
    node: str
    state: str
    serial: str = ""


@dataclass(frozen=True)
class Adapter:
    id: str
    name: str
    size: tuple  # Pixels, upright
    fps: int  # The most pictures a second it takes without falling behind
    brightness: bool  # Whether its light can be set
    refresh: int  # Seconds after which the same picture is sent again
    fades: bool  # Whether its pictures can be blended and sent again quickly
    tested: str  # Hardware and firmware seen working, or "" for none

    def find(self):
        return []

    def open(self, port):
        raise NotImplementedError

    def encode(self, image, rotation):
        raise NotImplementedError

    def limits(self):
        """Why a control is off for this model, in plain words."""
        return {} if self.brightness else {"brightness": f"{self.name} has no adjustable light."}


class LianLi(Adapter):
    def find(self):
        return [Found(self.id, port, node, state, serial(port)) for port, node, state in devices.discover()]

    def open(self, port):
        from . import lianli

        return lianli.Panel(port)

    def encode(self, image, rotation):
        from . import lianli

        return lianli.jpeg(image, rotation)


def serial(port, root=Path("/sys/bus/usb/devices")):
    """What a USB device calls itself, or "" if that is missing or only zeros."""
    try:
        text = (root / port / "serial").read_text().strip()
    except (OSError, UnicodeError):
        return ""
    return text if text.strip("0") and text.isprintable() and len(text) <= 64 else ""


@dataclass(frozen=True)
class Simulated(Adapter):
    """A stand-in with another size and pixel format. It writes a PNG instead of using USB."""

    folder: str = field(default="", compare=False)

    def open(self, port):
        return Picture(self, self.folder)

    def encode(self, image, rotation):
        if rotation:
            image = image.transpose(TURNS[rotation])
        image = ImageOps.pad(image.convert("RGB"), self.size, color="black")
        # Two bytes for each pixel: 5 bits red, 6 green, 5 blue. Small displays often use this.
        r, g, b = (band.tobytes() for band in image.split())
        out = bytearray(2 * len(r))
        out[0::2] = bytes(x & 0xF8 | y >> 5 for x, y in zip(r, g))
        out[1::2] = bytes((y & 0x1C) << 3 | z >> 3 for y, z in zip(g, b))
        return bytes(out)


class Picture:
    port, serial = "simulated", None

    def __init__(self, adapter, folder):
        self.adapter = adapter
        self.folder = Path(folder)

    def __enter__(self):
        if not self.folder.is_dir():
            raise ValueError("Choose an existing folder for the simulated display")
        return self

    def __exit__(self, *_):
        pass

    def start(self):
        pass

    def frame(self, data):
        width, height = self.adapter.size
        if len(data) != 2 * width * height:
            raise ValueError("Wrong picture size for this display")
        high, low = data[0::2], data[1::2]
        bands = (
            bytes(a & 0xF8 for a in high),
            bytes((a & 7) << 5 | (b & 0xE0) >> 3 for a, b in zip(high, low)),
            bytes((b & 0x1F) << 3 for b in low),
        )
        image = Image.merge("RGB", [Image.frombytes("L", (width, height), band) for band in bands])
        fd, new = tempfile.mkstemp(dir=self.folder, prefix=".")
        with os.fdopen(fd, "wb") as f:
            image.save(f, "PNG")
        os.replace(new, self.folder / "display.png")


ADAPTERS = {
    a.id: a
    for a in (
        LianLi("lianli88", "Lian Li 8.8", (480, 1920), 30, True, 10, True, "Lian Li 8.8-inch Universal Screen, USB 1cbe:a088"),
    )
}


def simulated(folder):
    return Simulated("simulated", "Simulated small display", (320, 480), 5, False, 10, False, "", folder=str(folder))


def discover():
    """Every display of a known model. Nothing else on the USB bus is opened or changed."""
    return [found for adapter in ADAPTERS.values() for found in adapter.find()]
