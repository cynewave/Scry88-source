"""Exercise the continuous video, sensor, compositor and JPEG path without USB."""

import argparse
import csv
import json
import os
import tempfile
import time
import zlib
from datetime import datetime
from pathlib import Path

from scry88 import media, render, runtime, theme
from scry88.lianli import jpeg


def memory(pid):
    proc = Path("/proc") / str(pid)
    return int((proc / "status").read_text().split("VmRSS:")[1].split()[0]), len(
        list((proc / "fd").iterdir())
    )


def exercise(folder, movie, seconds):
    folder.mkdir(mode=0o700, exist_ok=False)
    status = dict(
        started=datetime.now().astimezone().isoformat(),
        status="running",
        duration_s=seconds,
        frames=0,
        changes=0,
        samples=0,
        max_gap_s=0,
        peak_combined_kib=0,
        peak_decoder_kib=0,
        peak_runtime_kib=0,
    )

    def save():
        temp = folder / "status.tmp"
        temp.write_text(json.dumps(status, indent=2) + "\n")
        temp.replace(folder / "status.json")

    save()
    try:
        with (
            tempfile.TemporaryDirectory() as cfg,
            (folder / "samples.csv").open("x") as f,
        ):
            os.environ["XDG_CONFIG_HOME"] = cfg
            layout = Path(cfg) / "panel.yaml"
            doc = theme.read(
                Path(__file__).resolve().parents[1] / "examples/portrait-16.yaml"
            )
            theme.write(layout, doc)
            media.save_binding(layout, movie, media.Crop())
            writer = csv.writer(f)
            writer.writerow(
                [
                    "elapsed_s",
                    "frames",
                    "changes",
                    "runtime_kib",
                    "decoder_kib",
                    "runtime_fds",
                    "decoder_fds",
                ]
            )
            page = runtime.Page(layout, doc)
            try:
                if not page.source or not page.source.animated:
                    raise RuntimeError("Expected an active animated decoder")
                decoder = page.source.proc
                status.update(
                    runtime_pid=os.getpid(),
                    decoder_pid=decoder.pid,
                    widgets=len(doc["widgets"]),
                )
                start = last = changed = sample = refresh = time.monotonic()
                previous = None
                while True:
                    now = time.monotonic()
                    elapsed = now - start
                    if now >= refresh:
                        sensors = render.Sensors()
                        refresh = now + 60
                    image = page.frame(sensors, now)
                    if not page.source or decoder.poll() is not None:
                        raise RuntimeError("Lost decoder or motion output")
                    # None means that no new frame or reading has arrived.
                    checksum = previous
                    if image is not None:
                        checksum = zlib.crc32(jpeg(image, doc["rotation"]))
                        status["frames"] += 1
                    del image
                    if previous != checksum:
                        status["changes"] += 1
                        changed = now
                        previous = checksum
                    status["max_gap_s"] = max(status["max_gap_s"], round(now - last, 3))
                    if (
                        now - last > 10
                        or now - changed > 10
                        or now - page.source.updated > 10
                    ):
                        raise RuntimeError("Video output stalled")
                    last = now
                    if now >= sample or elapsed >= seconds:
                        main, fd = memory(os.getpid())
                        child, cfd = memory(decoder.pid)
                        writer.writerow(
                            [
                                round(elapsed, 2),
                                status["frames"],
                                status["changes"],
                                main,
                                child,
                                fd,
                                cfd,
                            ]
                        )
                        f.flush()
                        status["samples"] += 1
                        status.update(
                            elapsed_s=round(elapsed, 2),
                            runtime_kib=main,
                            decoder_kib=child,
                            runtime_fds=fd,
                            decoder_fds=cfd,
                        )
                        for label, value in (
                            ("runtime", main),
                            ("decoder", child),
                            ("combined", main + child),
                        ):
                            key = "peak_" + label + "_kib"
                            status[key] = max(status[key], value)
                            if elapsed < 120:
                                status["baseline_" + label + "_kib"] = status[key]
                            status[label + "_growth_kib"] = (
                                value - status["baseline_" + label + "_kib"]
                            )
                        sample = now + 30
                        save()
                    if elapsed >= seconds:
                        break
                    time.sleep(max(0, now + 1 / media.FPS - time.monotonic()))
            finally:
                page.close()
            status["decoder_stopped"] = decoder.poll() is not None
            status["mean_fps"] = round(status["frames"] / elapsed, 2)
            if (
                not status["decoder_stopped"]
                or status["changes"] < seconds * 4
                or status["mean_fps"] < 8
                or max(
                    status[k + "_growth_kib"]
                    for k in ("runtime", "decoder", "combined")
                )
                > 24576
            ):
                raise RuntimeError(
                    "Frame rate, decoder shutdown or memory threshold failed"
                )
            status["status"] = "passed"
    except BaseException as exc:
        status.update(status="failed", error=str(exc))
        raise
    finally:
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("movie", type=Path)
    parser.add_argument("--seconds", type=int, default=28800)
    args = parser.parse_args()
    if args.seconds < 5:
        parser.error("Run for at least five seconds")
    exercise(args.folder, args.movie.resolve(strict=True), args.seconds)
