"""Measure the headless renderer and JPEG output without opening a USB device."""

import os
import sys
import tempfile
import time
from pathlib import Path

from scry88 import media, runtime, theme
from scry88.lianli import jpeg


def rss(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0


with tempfile.TemporaryDirectory() as folder:
    os.environ["XDG_CONFIG_HOME"] = folder
    path = Path(folder) / "sample.yaml"
    doc = theme.read("examples/styled-16.yaml")
    theme.write(path, doc)
    if len(sys.argv) > 1:
        media.save_binding(path, sys.argv[1], media.Crop())
    sensors = runtime.render.Sensors()
    page = runtime.Page(path, doc)
    try:
        if len(sys.argv) > 1 and not page.source:
            raise ValueError("Animated wallpaper required")
        peak = decoder = frames = 0
        start = time.monotonic()
        while time.monotonic() - start < float(os.getenv("SCRY_BENCH_SECONDS", 10)):
            now = time.monotonic()
            image = page.frame(sensors, now)
            if image is not None:
                jpeg(image, doc["rotation"])
                frames += 1
            del image
            peak = max(peak, rss(os.getpid()))
            if page.source:
                decoder = max(decoder, rss(page.source.proc.pid))
            time.sleep(
                max(0, (1 / media.FPS if page.source else 1) - (time.monotonic() - now))
            )
        print(
            f"{frames} JPEG frames. Sampled RSS peaks: runtime {peak:.1f} MiB, decoder {decoder:.1f} MiB."
        )
    finally:
        page.close()
