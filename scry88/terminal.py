"""Show a terminal owned by the desktop app. Nothing here can start or control one.

The app writes the visible text to a private file in the user's runtime folder.
The panel only reads that file, so a layout or theme can never run a command."""

import json
import os
import re
import stat
import time
from pathlib import Path

LIMIT = 1 << 20
COLS = (10, 240)
ROWS = (3, 100)
DEFAULT = (80, 24)
SIZE = 18
COLOR = re.compile("#[0-9a-f]{6}")
BOLD, UNDERLINE = 1, 2


def shown(char):
    # Private-use characters draw the symbols in many shell prompts.
    return char.isprintable() or "\ue000" <= char <= "\uf8ff"


def simple(text):
    """Characters that are exactly one cell wide in the bundled font."""
    return all(" " <= c <= "~" or "\u2500" <= c <= "\u259f" for c in text)


def identity(pid):
    """When a process began. A reused number then belongs to another process."""
    text = Path(f"/proc/{int(pid)}/stat").read_text()
    return int(text.rpartition(")")[2].split()[19])


def path():
    root = os.environ.get("XDG_RUNTIME_DIR")
    return Path(root) / "scry88" / "terminal.json" if root else None


def clean(data):
    """Accept only a bounded grid of printable text."""
    cols, rows, lines, cursor = (data[k] for k in ("cols", "rows", "lines", "cursor"))
    if not (
        type(cols) is int
        and COLS[0] <= cols <= COLS[1]
        and type(rows) is int
        and ROWS[0] <= rows <= ROWS[1]
        and isinstance(lines, list)
        and len(lines) <= rows
    ):
        raise ValueError("Invalid terminal size")
    result = []
    for line in lines:
        x = 0
        runs = []
        for text, width, ink, fill, flags in line:
            if not (
                isinstance(text, str)
                and type(width) is int
                and 1 <= width <= cols - x
                and len(text) <= 8 * width
                and all(map(shown, text))
                and all(c == "" or COLOR.fullmatch(c) for c in (ink, fill))
                and type(flags) is int
            ):
                raise ValueError("Invalid terminal text")
            runs.append((x, text, width, ink, fill, flags))
            x += width
        result.append(tuple(runs))
    if cursor is not None:
        x, y = cursor
        if not (type(x) is int and type(y) is int and 0 <= x <= cols and 0 <= y < rows):
            raise ValueError("Invalid cursor")
        cursor = (min(x, cols - 1), y)
    return {"cols": cols, "rows": rows, "lines": tuple(result), "cursor": cursor}


LEASE_SECONDS = 3


def boot_time():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def suspend_time():
    # CLOCK_MONOTONIC stops during suspend. Reject even a short sleep.
    return boot_time() - time.monotonic()


def private_json(source, limit):
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise ValueError("Unsafe terminal file")
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Terminal file too large")
    return json.loads(raw)


def permitted(source, token):
    lease = private_json(source.with_suffix(".lease"), 256)
    issued, slept = lease["issued"], lease["slept"]
    return (
        isinstance(token, str)
        and re.fullmatch("[0-9a-f]{32}", token)
        and lease["token"] == token
        and type(issued) is float
        and type(slept) is float
        and 0 <= boot_time() - issued < LEASE_SECONDS
        and abs(suspend_time() - slept) < 0.05
    )


class Feed:
    """Recheck permission on every read, including unchanged terminal frames."""

    def __init__(self):
        self.latest = None

    def read(self):
        source = path()
        try:
            info = source.lstat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size, info.st_ctime_ns)
            if self.latest is None or stamp != self.latest[0]:
                data = private_json(source, LIMIT)
                pid, start = data["pid"], data["start"]
                if type(pid) is not int or pid <= 0 or type(start) is not int:
                    raise ValueError("Invalid terminal owner")
                self.latest = stamp, clean(data), pid, start, data["token"]
            _, screen, pid, start, token = self.latest
            if identity(pid) == start and permitted(source, token):
                return screen
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RecursionError,
            OverflowError,
        ):
            pass
        self.latest = None
        return None


def cell(size, name="Mono"):
    from .render import font

    face = font(size, name, "regular")
    ascent, descent = face.getmetrics()
    return face.getlength("M"), ascent + descent


def grid(widget):
    """Columns and rows that fill a widget at its chosen text size."""
    from . import styles
    from .render import content_box, font_key

    s = styles.DEFAULTS | widget["style"]
    *_, width, height = content_box(widget, s)
    a, b = cell(max(6, s["font_size"] or SIZE), font_key(widget) or "Mono")
    return (
        max(COLS[0], min(COLS[1], int(width / a))),
        max(ROWS[0], min(ROWS[1], int(height / b))),
    )


def fitted(screen, width, height, limit, name="Mono"):
    """The largest text size at which the whole screen fits."""
    size = min(limit or 240, max(4, round(height / screen["rows"])))
    while size > 4:
        a, b = cell(size, name)
        if a * screen["cols"] <= width and b * screen["rows"] <= height:
            break
        size -= 1
    return size


def draw(d, box, screen, s, accent):
    from .render import font

    x0, y0, width, height = box
    name = s["font"] if isinstance(s["font"], tuple) else "Mono"
    size = fitted(screen, width, height, s["font_size"], name)
    a, b = cell(size, name)
    faces = [font(size, name, w) for w in ("regular", "emphasis" if isinstance(name, tuple) else "bold")]
    for row, runs in enumerate(screen["lines"]):
        y = y0 + row * b
        if y + b > y0 + height + 1:
            break
        for column, text, cells, ink, fill, flags in runs:
            x = x0 + column * a
            if fill:
                d.rectangle((x, y, x + cells * a - 1, y + b - 1), fill=fill)
            ink = ink or s["foreground"]
            if text.strip():
                d.text((x, y), text, font=faces[flags & BOLD], fill=ink, anchor="la")
            if flags & UNDERLINE:
                d.line((x, y + b - 2, x + cells * a - 1, y + b - 2), fill=ink)
    if screen["cursor"]:
        column, row = screen["cursor"]
        x, y = x0 + column * a, y0 + row * b
        d.rectangle((x, y + b - max(2, b // 7), x + a - 1, y + b - 1), fill=accent)
