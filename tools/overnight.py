"""Sample an existing Scry88 service without opening or changing its device."""

import argparse
import csv
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path


def sample(port):
    fields = subprocess.check_output(
        [
            "systemctl",
            "--user",
            "show",
            "scry88.service",
            "--property=MainPID,ActiveState,NRestarts,MemoryCurrent",
        ],
        text=True,
        timeout=5,
    )
    props = dict(line.split("=", 1) for line in fields.splitlines())
    pid = int(props["MainPID"])
    if not pid or props["ActiveState"] != "active":
        raise ValueError("Runtime inactive")
    proc = Path("/proc") / str(pid)
    dev = Path("/sys/bus/usb/devices") / port
    node = "/dev/bus/usb/%03d/%03d" % (
        int((dev / "busnum").read_text()),
        int((dev / "devnum").read_text()),
    )
    fds = list((proc / "fd").iterdir())
    if not any(os.path.realpath(fd) == node for fd in fds):
        raise ValueError("USB handle missing")
    rss = int((proc / "status").read_text().split("VmRSS:")[1].split()[0])
    return pid, int(props["NRestarts"]), rss, len(fds), int(props["MemoryCurrent"])


def monitor(folder, port, seconds, interval):
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    start = time.monotonic()
    report = dict(
        started=datetime.now().astimezone().isoformat(),
        status="running",
        duration_s=seconds,
        samples=0,
        errors=0,
        peak_rss_kib=0,
        peak_group_bytes=0,
        max_fds=0,
    )
    with (folder / "samples.csv").open("x") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["elapsed_s", "pid", "restarts", "rss_kib", "fds", "group_bytes"]
        )
        while True:
            elapsed = time.monotonic() - start
            report["elapsed_s"] = round(elapsed, 1)
            try:
                pid, restarts, rss, fds, group = sample(port)
                writer.writerow([round(elapsed, 1), pid, restarts, rss, fds, group])
                stream.flush()
                report["samples"] += 1
                report["peak_rss_kib"] = max(report["peak_rss_kib"], rss)
                report["peak_group_bytes"] = max(report["peak_group_bytes"], group)
                report["max_fds"] = max(report["max_fds"], fds)
                report["rss_delta_kib"] = rss - report.setdefault(
                    "initial_rss_kib", rss
                )
                report["last_rss_kib"] = rss
                if [pid, restarts] != report.setdefault("instance", [pid, restarts]):
                    raise ValueError("Service restarted")
            except (
                OSError,
                ValueError,
                KeyError,
                IndexError,
                subprocess.SubprocessError,
            ) as exc:
                report["errors"] += 1
                report["last_error"] = str(exc)
            if elapsed >= seconds:
                report["status"] = (
                    "review"
                    if report["errors"] or report["rss_delta_kib"] > 24576
                    else "passed"
                )
            tmp = folder / "status.tmp"
            tmp.write_text(json.dumps(report, indent=2) + "\n")
            tmp.replace(folder / "status.json")
            if elapsed >= seconds:
                return int(report["status"] != "passed")
            time.sleep(min(interval, seconds - elapsed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", required=True)
    parser.add_argument("--seconds", type=int, default=28800)
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    if min(args.seconds, args.interval) < 1 or Path(args.port).name != args.port:
        parser.error("Use positive durations and a USB topology port")
    raise SystemExit(monitor(args.folder, args.port, args.seconds, args.interval))
