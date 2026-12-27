"""Local controls over a private parent/child pipe. No listener or raw USB commands."""

import json
import os
import re
import sys


RELOAD = re.compile(rb"reload(?: ([0-9a-f]{8}))?")
# A dashboard by its place in profile.layouts, for this many minutes.
SHOW = re.compile(rb"show ([0-9]{1,2}) ([0-9]{1,4})")
RESUME = b"show auto"
# The design in the private runtime folder, for this many seconds.
PREVIEW = re.compile(rb"preview (15|30|60)")


def preview(line):
    match = PREVIEW.fullmatch(line)
    return int(match[1]) if match else None


def choice(line):
    """(index, minutes), () for automatic, or None for another message."""
    if line == RESUME:
        return ()
    match = SHOW.fullmatch(line)
    return (int(match[1]), int(match[2])) if match and 1 <= int(match[2]) <= 1440 else None


class Messages:
    """What the window asked for, read line by line."""

    pending = b""
    override = None
    reload = False
    request = ""
    # Set when an open performance view asks for one set of counters.
    measure = False
    dismiss = False
    show = preview = None

    def take(self, block):
        """Read whole lines. False if what is left cannot be a message."""
        self.pending += block
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            self.obey(line)
        return len(self.pending) <= 32

    def obey(self, line):
        if line == b"auto":
            self.override = None
        elif line == b"measure":
            self.measure = True
        elif line == b"dismiss":
            self.dismiss = True
        elif found := preview(line):
            self.preview = found
        elif (found := choice(line)) is not None:
            self.show = found
        elif match := RELOAD.fullmatch(line):
            self.reload = True
            self.request = (match[1] or b"").decode()
        elif line.isdigit() and len(line) <= 3 and int(line) <= 100:
            self.override = int(line)


class Controls(Messages):
    def __init__(self):
        os.set_blocking(0, False)

    def poll(self):
        try:
            block = os.read(0, 256)
        except BlockingIOError:
            return
        if not block:
            raise KeyboardInterrupt
        if not self.take(block):
            raise ValueError("Invalid control message")

    def obey(self, line):
        if line == b"stop":
            raise KeyboardInterrupt
        super().obey(line)

    def status(self, record):
        self.record = record
        print(json.dumps(record), flush=True, file=sys.stdout)

    def beat(self):
        self.status(self.record)
