"""Draw the Now playing and Sound levels widgets."""

from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw, ImageFont

from . import levels, playing, typefaces

WIDE = 1.5


@lru_cache(maxsize=12)
def face(size, name, weight, other):
    if other:
        return ImageFont.truetype(other[0], size, index=other[1])
    return typefaces.font(size, name, weight)


@lru_cache(maxsize=2)
def fitted(cover, side, radius):
    """The cover at its size on the widget, with round corners."""
    image = cover.image.resize((side, side), Image.Resampling.BILINEAR, reducing_gap=2)
    mask = Image.new("L", image.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), radius, fill=255)
    image.putalpha(mask)
    return image


def clock(seconds):
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, rest = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"


def shorten(text, font, space):
    """End long text with an ellipsis."""
    if font.getlength(text) <= space:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if font.getlength(text[:middle].rstrip() + "…") <= space:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "…" if low else ""


class Pen:
    """Writes in the widget's font, opacity and alignment."""

    def __init__(self, image, s):
        self.image = image
        self.s = s
        self.align = {"left": 0, "center": 0.5, "right": 1}[s["align"]]

    def text(self, words, box, size, color, other=None, least=1.0, align=None):
        """One line, vertically centered in the box. It shrinks to `least`, then is cut."""
        x, y, width, height = box
        if not words or width < 1 or height < 1 or not self.s["text_opacity"]:
            return
        size = max(1, int(size))
        font = face(size, self.s["font"], self.s["weight"], other)
        long = font.getlength(words)
        if long > width and least < 1:
            size = max(1, int(size * max(least, width / long)))
            font = face(size, self.s["font"], self.s["weight"], other)
        words = shorten(words, font, width)
        if not words:
            return
        spare = width - font.getlength(words)
        ink = Image.new("RGBA", (int(width), int(height)))
        ImageDraw.Draw(ink).text(
            (spare * (self.align if align is None else align), height / 2), words, font=font, anchor="lm",
            fill=(*ImageColor.getrgb(color), round(self.s["text_opacity"] * 2.55)),
        )
        self.image.alpha_composite(ink, (int(x), int(y)))


def note(d, box, back, ink, radius):
    """A drawn note stands in for a missing cover."""
    x, y, side = box
    d.rounded_rectangle((x, y, x + side - 1, y + side - 1), radius, fill=back)
    u = side / 24
    for cx in (8, 16):
        d.ellipse((x + (cx - 2.6) * u, y + 14.4 * u, x + (cx + 1.4) * u, y + 18 * u), fill=ink)
    stem = max(1, round(1.4 * u))
    d.line([(x + 8.8 * u, y + 16 * u), (x + 8.8 * u, y + 7 * u)], fill=ink, width=stem)
    d.line([(x + 16.8 * u, y + 16 * u), (x + 16.8 * u, y + 6 * u)], fill=ink, width=stem)
    d.line([(x + 8.2 * u, y + 7.4 * u), (x + 17.4 * u, y + 6 * u)], fill=ink, width=2 * stem)


def draw_track(im, box, w, s, track, accent):
    x, y, width, height = box
    d = ImageDraw.Draw(im)
    if not isinstance(track, playing.Track):
        track = playing.NOTHING
    pen = Pen(im, s)
    if s["show_graphic"]:
        wide = width >= WIDE * height
        side = max(1, int(height if wide else min(width, height * 0.55)))
        gap = max(4, side // 12)
        radius = min(s["radius"], side // 6)
        left = x if wide else x + int((width - side) * pen.align)
        if track.cover:
            im.alpha_composite(fitted(track.cover, side, radius), (left, y))
        else:
            note(d, (left, y, side), s["track"], accent, radius)
        if wide:
            x, width = x + side + gap, width - side - gap
        else:
            y, height = y + side + gap, height - side - gap
    if width < 8 or height < 8:
        return
    rows = [(w["label"], 0.13, accent, 1.0, None)]
    if track.problem:
        rows.append((track.problem, 0.26, s["foreground"], 0.5, None))
    else:
        rows += [
            (track.title, 0.3, s["foreground"], 0.7, track.face),
            (track.artist, 0.2, accent, 0.85, track.face),
            (track.album, 0.16, s["foreground"], 0.85, track.face),
        ]
    rows = [r for r in rows if r[0]]
    timed = s["show_value"] and not track.problem
    share = sum(r[1] for r in rows) + (0.2 if timed else 0)
    unit = height / max(0.8, share)
    top = y + (height - unit * share) / 2
    for words, part, color, least, other in rows:
        size = unit * part * 0.72
        if part >= 0.26 and s["font_size"]:
            size = min(size, s["font_size"])
        pen.text(words, (x, top, width, unit * part), size, color, other, least)
        top += unit * part
    if not timed:
        return
    tall = unit * 0.2
    size = tall * 0.55
    paused = "Paused" if track.status == "Paused" else ""
    if track.length:
        thick = max(2, min(s["stroke"], int(tall * 0.3)))
        line = int(top + tall * 0.05)
        d.rounded_rectangle((x, line, x + width - 1, line + thick), thick // 2, fill=s["track"])
        done = int((width - 1) * min(1, track.position / track.length))
        if done:
            d.rounded_rectangle((x, line, x + done, line + thick), thick // 2, fill=accent)
        low = (x, top + tall * 0.35, width, tall * 0.65)
        pen.text(clock(track.position), low, size, s["foreground"], align=0)
        pen.text(paused, low, size, accent, align=0.5)
        pen.text(clock(track.length), low, size, s["foreground"], align=1)
    else:
        # Live streams have no end to measure against.
        pen.text(paused or clock(track.position), (x, top, width, tall), size, s["foreground"])


def meter_box(w, box):
    """Where the bars go, below the label if there is one."""
    x, y, width, height = box
    top = min(int(height * 0.24), 34) if w["label"] else 0
    return x, y + top, max(1, width), max(1, height - top)


def draw_label(im, box, w, s, accent):
    x, y, width, height = box
    top = meter_box(w, box)[1] - y
    Pen(im, s).text(w["label"], (x, y, width, top), top * 0.7, accent)


def meter(size, s, found, accent):
    """Only the bars, on a transparent picture of this size."""
    im = Image.new("RGBA", size)
    width, height = size
    if isinstance(found, str):
        Pen(im, s).text(found, (0, 0, width, height), min(height * 0.3, 26), accent, least=0.4)
        return im
    d = ImageDraw.Draw(im)
    heights = (found or {}).get(s["meter"]) or levels.ZERO[s["meter"]]
    if s["meter"] == "vu":
        gap = max(2, height // 12)
        tall = max(1, (height - gap) // 2)
        cells = max(8, min(levels.STEPS, width // 6))
        for row, value in enumerate(heights):
            y = row * (tall + gap)
            for i in range(cells):
                on = value * cells >= (i + 1) * levels.STEPS
                # The loudest part differs in color, and is always at the far end.
                ink = s["track"] if not on else s["warning_color"] if i >= cells * 0.85 else accent
                d.rectangle((i * width // cells, y, max(i * width // cells, (i + 1) * width // cells - 3), y + tall - 1), fill=ink)
        return im
    # Narrow widgets join neighbors.
    joined = 1 if width >= 6 * len(heights) else 2 if width >= 3 * len(heights) else 4
    heights = [max(heights[i : i + joined]) for i in range(0, len(heights), joined)]
    count = len(heights)
    gap = max(1, width // count // 5)
    for i, value in enumerate(heights):
        left, right = i * width // count, max(i * width // count, (i + 1) * width // count - gap - 1)
        d.rectangle((left, height - 3, right, height - 1), fill=s["track"])
        if value:
            d.rectangle((left, height - max(3, value * height // levels.STEPS), right, height - 1), fill=accent)
    return im
