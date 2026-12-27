"""Run Scry88 against made-up panels. bus.json lists them as {port: serial}, and tests edit it."""

import io
import json
import os
import sys
import time
from pathlib import Path

from PIL import Image

from scry88 import adapters, devices, lianli, sensors

ROOT = Path(os.environ["FAKE_BUS"])


def bus():
    return json.loads((ROOT / "bus.json").read_text())


class Panel:
    def __init__(self, port=None):
        found = bus()
        if port not in found and (port or len(found) != 1):
            raise RuntimeError(f"No panel found on USB port {port}")
        self.port = port or next(iter(found))
        self.serial = found[self.port] or None
        self.key = self.serial or self.port

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def start(self):
        self.log("start", self.port)

    def log(self, *words):
        with (ROOT / (self.key + ".log")).open("a") as f:
            f.write(" ".join(map(str, (time.monotonic(), *words))) + "\n")

    def here(self):
        if bus().get(self.port, "gone") != (self.serial or ""):
            raise RuntimeError("Unplugged")

    def brightness(self, level):
        self.here()
        self.log("level", level)

    def frame(self, data):
        self.here()
        self.log("frame", *Image.open(io.BytesIO(data)).convert("RGB").getpixel((3, 3)))


lianli.Panel = Panel
devices.discover = lambda: [(port, "/dev/null", "Access available") for port in sorted(bus())]
adapters.serial = lambda port: bus().get(port, "")
sensors.NVIDIA = Path("/nonexistent")

if __name__ == "__main__":
    from scry88.__main__ import main

    sys.exit(main())
