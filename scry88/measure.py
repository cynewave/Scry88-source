"""Memory and processor use of our own programs, read from /proc on request.

Nothing here runs by itself. One reading takes about a millisecond per program."""

import os
from pathlib import Path

PROC = Path("/proc")
TICKS = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
MIB = 1 << 20


def memory(pid):
    """Bytes in use, with shared memory split between its users where Linux says so."""
    try:
        for row in (PROC / str(pid) / "smaps_rollup").read_text().splitlines():
            if row.startswith("Pss:"):
                return int(row.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        return int((PROC / str(pid) / "statm").read_text().split()[1]) * PAGE
    except (OSError, ValueError, IndexError):
        return None


def ticks(pid):
    """Processor time used so far, or None. The name may contain spaces and brackets."""
    try:
        fields = (PROC / str(pid) / "stat").read_text().rpartition(")")[2].split()
        return int(fields[11]) + int(fields[12])
    except (OSError, ValueError, IndexError):
        return None


def helpers(pid, skip=()):
    """Decoders started by a program, and theirs. Not the graphics card query."""
    found, waiting = [], [pid]
    while waiting and len(found) < 64:
        parent = waiting.pop()
        try:
            tasks = list((PROC / str(parent) / "task").iterdir())
        except OSError:
            continue
        for task in tasks:
            try:
                kids = [int(n) for n in (task / "children").read_text().split()]
            except (OSError, ValueError):
                continue
            for kid in kids:
                if kid in skip or kid in found:
                    continue
                try:
                    if (PROC / str(kid) / "comm").read_text().startswith("nvidia"):
                        continue
                except OSError:
                    continue
                found.append(kid)
                waiting.append(kid)
    return found


class Load:
    """Memory and processor share of a set of programs between two readings."""

    def __init__(self):
        self.before = {}
        self.when = None

    def read(self, pids, now):
        used = {pid: n for pid in pids if (n := ticks(pid)) is not None}
        sizes = [n for pid in used if (n := memory(pid)) is not None]
        cpu = None
        if self.when is not None and now > self.when:
            # Programs that came or went in between say nothing useful.
            same = used.keys() & self.before.keys()
            if same or not used:
                spent = sum(max(0, used[p] - self.before[p]) for p in same)
                cpu = 100 * spent / TICKS / (now - self.when)
        self.before, self.when = used, now
        return dict(count=len(used), memory=sum(sizes) if sizes else None, cpu=cpu)


class Rates:
    """What changed between two sets of counters from the display program."""

    def __init__(self):
        self.before = None
        self.last = {}

    def read(self, counters):
        old = self.before
        if counters is None:
            return {}
        if old and counters["clock"] == old["clock"]:
            return self.last
        self.before = counters
        self.last = dict(counters, uptime=counters["clock"] - counters["began"])
        if old and old["began"] == counters["began"] and counters["clock"] > old["clock"]:
            span = counters["clock"] - old["clock"]
            self.last["fps"] = (counters["pictures"] - old["pictures"]) / span
            self.last["rate"] = (counters["bytes"] - old["bytes"]) / span
        return self.last
