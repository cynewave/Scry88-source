"""Exercise alternating 16-widget pages, sleep, wake and reload without USB."""

import argparse
import json
import os
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from scry88 import media, theme


def rss(pid):
    try:
        for row in Path(f"/proc/{pid}/status").read_text().splitlines():
            if row.startswith("VmRSS:"):
                return int(row.split()[1]) / 1024
    except FileNotFoundError:
        pass
    return 0


def soak(seconds, movie):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        os.environ["XDG_CONFIG_HOME"] = directory
        names = ["static.yaml", "motion.yaml"]
        for name in names:
            theme.write(root / name, theme.read("examples/styled-16.yaml"))
        if movie:
            media.save_binding(root / names[1], movie, media.Crop())
        path = root / "test.scryprofile"
        theme.write_yaml(
            path,
            dict(
                version=1,
                pages=[dict(layout=n, seconds=4) for n in names],
                brightness=75,
            ),
        )
        proc = subprocess.Popen(
            [sys.executable, "-m", "scry88", "run", str(path), "--managed"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        start = time.monotonic()
        last = start
        peak = decoder = cycles = pages = 0
        baseline = late = 0
        sleeps = reloads = children = descriptors = 0
        seen = set()
        longest = 0
        tree_peak = 0
        sleeping = False
        actions = iter([(10, b"0"), (13, b"auto"), (16, b"reload")])
        due, command = next(actions)
        try:
            while (elapsed := time.monotonic() - start) < seconds:
                if proc.poll() is not None or time.monotonic() - last > 15:
                    raise RuntimeError("Runtime stopped or stalled")
                if elapsed >= due:
                    if command == b"auto":
                        sleeping = False
                    proc.stdin.write(command + b"\n")
                    due, command = next(actions, (0, b"0"))
                    if command == b"0":
                        cycles += 1
                        due = cycles * 20 + 10
                        actions = iter([(due + 3, b"auto"), (due + 6, b"reload")])
                if select.select([proc.stdout], [], [], 0.2)[0]:
                    record = json.loads(proc.stdout.readline())
                    received = time.monotonic()
                    longest = max(longest, received - last)
                    last = received
                    state = record["state"]
                    if record.get("problem"):
                        raise RuntimeError("Runtime rejected profile reload")
                    reloads = record["reloads"]
                    if state == "sleeping" and not sleeping:
                        sleeps += 1
                    sleeping = state == "sleeping"
                    if state == "showing" and record["page"] in names:
                        seen.add(record["page"])
                        pages += 1
                current = rss(proc.pid)
                peak = max(peak, current)
                if elapsed < 25:
                    baseline = max(baseline, current)
                if elapsed > seconds - 25:
                    late = max(late, current)
                kids = (
                    Path(f"/proc/{proc.pid}/task/{proc.pid}/children")
                    .read_text()
                    .split()
                )
                children = max(children, len(kids))
                descriptors = max(descriptors, len(list(Path(f"/proc/{proc.pid}/fd").iterdir())))
                child = sum(rss(pid) for pid in kids)
                tree_peak = max(tree_peak, child + current)
                decoder = max(decoder, child)
                if sleeping and child:
                    raise RuntimeError("Child still running during sleep")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
        result = dict(
            seconds=seconds,
            pages=pages,
            cycles=cycles,
            sleep_transitions=sleeps,
            confirmed_reloads=reloads,
            pages_seen=sorted(seen),
            max_status_gap_s=round(longest, 2),
            peak_direct_children=children,
            peak_runtime_fds=descriptors,
            combined_peak_RSS_MiB=round(tree_peak, 1),
            runtime_peak_MiB=round(peak, 1),
            decoder_peak_MiB=round(decoder, 1),
            early_peak_MiB=round(baseline, 1),
            late_peak_MiB=round(late, 1),
        )
        print(json.dumps(result))
        if (
            proc.returncode not in (0, 130)
            or sleeps < cycles
            or reloads < cycles
            or seen != set(names)
            or longest > 15
            or late > baseline + 24
            or (movie and decoder == 0)
        ):
            raise RuntimeError("Stability check failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--movie")
    args = parser.parse_args()
    soak(args.seconds, args.movie)
