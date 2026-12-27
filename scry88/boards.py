"""Draw widgets that show several things: calendar, reminders, processor cores, programs."""

from datetime import datetime

from PIL import ImageColor, ImageDraw

from . import styles
from .music import Pen, face

KINDS = ("calendar", "reminders", "cores", "top", "jobs")
SHORT = "Mo Tu We Th Fr Sa Su".split()


def head(pen, box, w, accent):
    """The label on top. Return the space below it."""
    x, y, width, height = box
    if not w["label"]:
        return box
    tall = max(12, min(30, height * 0.13))
    pen.text(w["label"], (x, y, width, tall), tall * 0.8, accent)
    return x, y + tall + 4, width, max(1, height - tall - 4)


def note(pen, box, words, s):
    x, y, width, height = box
    pen.text(words, box, min(26, height * 0.3), s["foreground"], least=0.4, align=0.5)


def draw(im, box, w, s, values, accent):
    pen = Pen(im, s)
    box = head(pen, box, w, accent)
    value = values.get(s["kind"])
    {"calendar": month, "reminders": reminders, "cores": cores, "top": top, "jobs": jobs}[s["kind"]](
        im, pen, box, s, value, accent
    )


def month(im, pen, box, s, value, accent):
    if not value:
        return note(pen, box, "—", s)
    year, number, today, weeks = value
    x, y, width, height = box
    tall = height / (len(weeks) + 2)
    pen.text(datetime(year, number, 1).strftime("%B %Y"), (x, y, width, tall), tall * 0.7, s["foreground"], least=0.5)
    cell = width / 7
    size = min(tall * 0.62, cell * 0.5)
    d = ImageDraw.Draw(im)
    for i, name in enumerate(SHORT):
        pen.text(name, (x + i * cell, y + tall, cell, tall), size * 0.85, accent, align=0.5)
    for row, week in enumerate(weeks, 2):
        for i, day in enumerate(week):
            if not day:
                continue
            place = (x + i * cell, y + row * tall, cell, tall)
            if day == today:
                r = min(cell, tall) * 0.48
                cx, cy = place[0] + cell / 2, place[1] + tall / 2
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=accent)
            pen.text(str(day), place, size, s["fill"] if day == today else s["foreground"], align=0.5)


def lines(box, count, least=22, most=44):
    """As many rows as fit, never more than there are."""
    x, y, width, height = box
    fit = max(1, min(count, int(height // least)))
    tall = min(most, height / fit)
    return [(x, y + i * tall, width, tall) for i in range(fit)]


def reminders(im, pen, box, s, value, accent):
    if not value:
        return note(pen, box, "No reminders", s)
    today = datetime.now().date()
    for (when, text, now), (x, y, width, tall) in zip(value, lines(box, len(value))):
        shown = when.strftime("%H:%M" if when.date() == today else "%a %H:%M")
        size = tall * 0.55
        side = min(width * 0.45, face(max(1, int(size)), s["font"], s["weight"], None).getlength("Wed 00:00") + 10)
        pen.text(shown, (x, y, side, tall), size, accent, least=0.6, align=0)
        pen.text(text, (x + side, y, width - side, tall), size, s["warning_color"] if now else s["foreground"], least=0.75, align=0)


def cores(im, pen, box, s, value, accent):
    if not value:
        return note(pen, box, "—", s)
    x, y, width, height = box
    d = ImageDraw.Draw(im)
    count = len(value)
    # Two rows when single bars would be thinner than three pixels.
    rows = 1 if width / count >= 5 else 2
    each = -(-count // rows)
    step, tall = width / each, height / rows
    gap = 1 if step < 8 else step * 0.2
    for i, load in enumerate(value):
        left, top = x + (i % each) * step, y + (i // each) * tall
        low = top + tall - (4 if rows > 1 else 1)
        right = left + max(1, step - gap)
        d.rectangle((left, top, right, low), fill=s["track"])
        size = (low - top) * max(0, min(100, load)) / 100
        if size >= 1:
            d.rectangle((left, low - size, right, low), fill=ImageColor.getrgb(styles.tint(s, load, accent)))


def top(im, pen, box, s, value, accent):
    if not value:
        return note(pen, box, "Measuring…", s)
    for (name, load, memory), (x, y, width, tall) in zip(value, lines(box, len(value))):
        size = tall * 0.55
        used = f"{memory / 1e9:.1f} GB" if memory >= 1e9 else f"{memory / 1e6:.0f} MB"
        wide = width >= 260
        right = width * (0.24 if wide else 0.32)
        pen.text(name, (x, y, width - right * (2 if wide else 1), tall), size, s["foreground"], least=0.75, align=0)
        pen.text(f"{load:.1f}%", (x + width - right * (2 if wide else 1), y, right, tall), size, accent, align=1)
        if wide:
            pen.text(used, (x + width - right, y, right, tall), size, s["foreground"], align=1)


def jobs(im, pen, box, s, value, accent):
    if not value:
        return note(pen, box, "No jobs", s)
    d = ImageDraw.Draw(im)
    for (name, state, progress, detail), (x, y, width, tall) in zip(value, lines(box, len(value))):
        color = {"failed": s["warning_color"], "stale": s["track"], "cancelled": s["track"]}.get(state, accent)
        size = tall * 0.42
        bar = max(2, round(tall * 0.12))
        pen.text(name, (x, y, width * 0.56, tall - bar - 2), size, s["foreground"], least=0.7, align=0)
        said = f"{progress:.0f}%  {detail}" if progress is not None and state == "running" else detail
        pen.text(said, (x + width * 0.58, y, width * 0.42, tall - bar - 2), size, color if state != "stale" else s["foreground"], least=0.7, align=1)
        low = y + tall - 3
        d.rectangle((x, low - bar, x + width - 1, low), fill=s["track"])
        share = 1 if state == "done" else (progress or 0) / 100
        if share > 0:
            d.rectangle((x, low - bar, x + max(1, (width - 1) * share), low), fill=color)
