"""Observe one real Linux suspend and verify panel traffic after wake. Never initiate sleep."""

import argparse
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

if __package__:
    from .overnight import sample
else:
    from overnight import sample


def counter(name):
    return int((Path("/sys/power/suspend_stats") / name).read_text())


def sleep_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


def panel(port):
    dev = Path("/sys/bus/usb/devices") / port
    if [(dev / field).read_text().strip() for field in ("idVendor", "idProduct")] != [
        "1cbe",
        "a088",
    ]:
        raise ValueError("Unexpected device")
    pid, restarts, rss, fds, _ = sample(port)
    return dict(
        pid=pid,
        restarts=restarts,
        rss_kib=rss,
        fds=fds,
        address=int((dev / "devnum").read_text()),
        urbs=int((dev / "urbnum").read_text()),
    )


def observe(port, path, timeout):
    initial = panel(port)
    before = counter("success")
    fail = counter("fail")
    clock = sleep_clock()
    report = dict(
        started=datetime.now().astimezone().isoformat(),
        status="waiting",
        port=port,
        before=initial,
        initial_success=before,
        initial_fail=fail,
    )

    def save():
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2) + "\n")
        temp.replace(path)

    save()
    end = time.monotonic() + timeout if timeout else float("inf")
    while counter("success") == before and counter("fail") == fail:
        if time.monotonic() >= end:
            report["status"] = "no suspend observed"
            save()
            return 2
        time.sleep(1)
    report.update(
        resumed=datetime.now().astimezone().isoformat(),
        slept_s=round(sleep_clock() - clock, 2),
        success=counter("success"),
        fail=counter("fail"),
        status="checking",
        observations=[],
    )
    save()
    start = time.monotonic()
    last = None
    streak = 0
    while time.monotonic() - start < 90:
        try:
            current = panel(port)
            if (
                last
                and current["address"] == last["address"]
                and current["urbs"] > last["urbs"]
            ):
                streak += 1
            else:
                streak = 0
            last = current
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            current = {"error": str(exc)}
            last = None
            streak = 0
        report["observations"].append(
            dict(after_wake_s=round(time.monotonic() - start, 2), **current)
        )
        save()
        if streak >= 5:
            break
        time.sleep(3)
    passed = (
        streak >= 5
        and report["success"] == before + 1
        and report["fail"] == fail
        and report["slept_s"] > 0
        and last["pid"] == initial["pid"]
        and last["restarts"] == initial["restarts"]
    )
    report["status"] = "passed" if passed else "review"
    save()
    return int(not passed)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("port")
    cli.add_argument("report", type=Path)
    cli.add_argument("--timeout", type=int, default=43200, help="Seconds to wait, 0 until next sleep")
    args = cli.parse_args()
    if (
        not re.fullmatch(r"[0-9]+-[0-9]+(?:\.[0-9]+)*", args.port)
        or args.report.exists()
    ):
        cli.error("Specify a USB topology port and a new output path")
    raise SystemExit(observe(args.port, args.report, args.timeout))
