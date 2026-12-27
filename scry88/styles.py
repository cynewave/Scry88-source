"""Validated visual properties shared by the desktop and headless renderers."""

import re
from collections import deque
from functools import lru_cache

FONTS = {"Sans": "DejaVuSans", "Mono": "DejaVuSansMono", "Serif": "DejaVuSerif"}
# Shown from local files, and everything that is not a plain reading.
MEDIA = ("video", "photo")
# What the computer is playing. Private like pictures.
MUSIC = ("playing", "levels")
# Several things in one widget. Some of them are personal, and private like a terminal.
BOARDS = ("calendar", "reminders", "cores", "top", "jobs")
PERSONAL = ("reminders", "top", "jobs")
SPECIAL = (*MEDIA, "terminal", *MUSIC, *BOARDS)
# Readings in words. They cannot be drawn as a bar, gauge or graph.
WORDS = r"time|date|datetime|uptime|text|(?:zone|until|stopwatch|timer|health)\..+|pomodoro|battery\..+\.left|data\.[^.]+\.[^.]+\.state"
CHOICES = {
    "kind": ("auto", "value", "gauge", "bar", "graph", "text", *SPECIAL),
    "fit": ("cover", "contain", "stretch"),
    "font": tuple(FONTS),
    "weight": ("bold", "regular"),
    "align": ("left", "center", "right"),
    "gradient": ("none", "vertical", "horizontal"),
    "meter": ("spectrum", "vu"),
}
LIMITS = {
    "zoom": (1, 800),
    "pan_x": (0, 10000),
    "pan_y": (0, 10000),
    "font_size": (0, 240),
    "radius": (0, 240),
    "padding": (0, 96),
    "border": (0, 16),
    "shadow": (0, 24),
    "stroke": (1, 48),
    "maximum": (1, 1000000),
    "history": (5, 120),
    "text_opacity": (0, 100),
    "border_opacity": (0, 100),
    "minimum": (-1000000, 999999),
    "warning": (0, 1000000),
    "volume": (0, 100),
}
# Colors by value, lowest first, as "75 #ffaa00, 85 #ff3333". Each applies above its number.
THRESHOLDS = r"-?\d{1,7}(?:\.\d{1,3})? #[0-9a-f]{6}(?:, -?\d{1,7}(?:\.\d{1,3})? #[0-9a-f]{6})*"
BANDS = 8
WIDEST = 9_999_999
# Milliseconds between changes of one widget. The performance mode is the other limit.
REFRESH = (500, 60_000)
# Parts of a widget that can be left out.
FLAGS = ("show_value", "show_graphic")
# Only for videos.
SOUND = "sound"
GRAPHICS = {"bar": "bar", "gauge": "gauge", "graph": "graph"}
PERCENT = r"cpu\d*|memory|disk(\..+)?|gpu\d+\.(load|vram|fan)|battery\..+\.charge|data\.[^.]+\.[^.]+\.progress"
COLORS = ("fill", "end", "foreground", "outline", "track", "warning_color")
DEFAULTS = dict(
    kind="auto",
    fit="cover",
    zoom=100,
    pan_x=5000,
    pan_y=5000,
    font="Sans",
    weight="bold",
    align="left",
    gradient="none",
    font_size=0,
    radius=18,
    padding=16,
    border=0,
    shadow=0,
    stroke=9,
    minimum=0,
    maximum=100,
    unit="",
    thresholds="",
    history=60,
    text_opacity=100,
    border_opacity=100,
    warning=0,
    fill="#0c192b",
    end="#203655",
    foreground="#f4f8ff",
    outline="#547186",
    track="#33465e",
    warning_color="#ff8559",
    show_value=True,
    show_graphic=True,
    sound=False,
    volume=50,
    meter="spectrum",
)
PRESETS = {
    "Midnight": dict(gradient="vertical", border=1, border_opacity=55),
    "Frost": dict(
        fill="#e5f4ff",
        end="#bed6ef",
        gradient="horizontal",
        foreground="#102339",
        outline="#fafcff",
        border=2,
        track="#9ab4cb",
    ),
    "Terminal": dict(
        font="Mono",
        fill="#071c1b",
        foreground="#e1fff2",
        outline="#26765d",
        border=1,
        radius=3,
        track="#154637",
    ),
    "Ember": dict(
        gradient="vertical",
        fill="#49263c",
        end="#1e1827",
        foreground="#fff2e9",
        track="#704059",
        shadow=7,
    ),
}
ACCENTS = {
    "Midnight": "#6eddd0",
    "Frost": "#125a96",
    "Terminal": "#5af0a9",
    "Ember": "#ffab79",
}

# One-click looks, one for each built-in theme. "accent" as a color means the widget's own accent.
LOOKS = {
    "Simple": dict(
        accents=("#8fe6cf", "#92bdff", "#f9b389", "#cdb0ff"),
        background_opacity=0.8,
        style=dict(
            fill="#0a1423",
            foreground="#f5f8ff",
            radius=36,
            track="#324258",
            stroke=18,
        ),
    ),
    "Minimal": dict(
        accents=("#dfe7f2", "#9fc3ea", "#f0c9a0", "#c4b5ea"),
        background_opacity=0,
        style=dict(
            weight="regular",
            foreground="#ffffff",
            radius=0,
            track="#3a4453",
            stroke=5,
        ),
    ),
    "Glass": dict(
        accents=("#6eddd0", "#93b8ff", "#ffbd7a", "#d3a6ff"),
        background_opacity=0.6,
        style=dict(
            fill="#1c3352",
            end="#35608f",
            gradient="vertical",
            outline="#a9cdf5",
            border=1,
            border_opacity=55,
            radius=24,
            track="#41608a",
        ),
    ),
    "Daylight": dict(
        accents=("#0a6cff", "#1f9d4d", "#e07a00", "#d6336c", "#5b5fc7"),
        background_opacity=1,
        style=dict(
            fill="#ffffff",
            foreground="#1c1c1e",
            radius=40,
            shadow=8,
            track="#e6e8ee",
            stroke=20,
        ),
    ),
    "Pastel": dict(
        accents=("#2f5fb3", "#8a4a00", "#1d6b3d", "#a02c55", "#6b3fa0"),
        background_opacity=1,
        style=dict(radius=56, track="#ffffff", stroke=18),
        # Each accent has its own card color.
        tints={
            "#2f5fb3": dict(fill="#d2e3ff", foreground="#0c2c66"),
            "#8a4a00": dict(fill="#ffe1b8", foreground="#4f2a00"),
            "#1d6b3d": dict(fill="#c5efd1", foreground="#0a3a1e"),
            "#a02c55": dict(fill="#ffd3e0", foreground="#4a1029"),
            "#6b3fa0": dict(fill="#e4d7ff", foreground="#2b1660"),
        },
    ),
    "Neon": dict(
        accents=("#19f0ff", "#ff3df2", "#b6ff3c", "#ffd23d"),
        background_opacity=0.9,
        style=dict(
            fill="#07060f",
            end="#1a0d33",
            gradient="vertical",
            foreground="#ffffff",
            outline="accent",
            border=3,
            border_opacity=90,
            radius=16,
            track="#2a2146",
            stroke=14,
        ),
    ),
    "HUD": dict(
        accents=("#35dcff", "#ffb03a"),
        background_opacity=0.55,
        style=dict(
            font="Mono",
            fill="#062334",
            end="#020a12",
            gradient="vertical",
            foreground="#d8f8ff",
            outline="accent",
            border=2,
            border_opacity=55,
            radius=2,
            track="#0e3a4c",
            stroke=6,
        ),
    ),
    "Racing": dict(
        accents=("#ff5a1f", "#ffd21f", "#ff3b30", "#f2f2f2"),
        background_opacity=1,
        style=dict(
            fill="#1d1d21",
            end="#09090b",
            gradient="vertical",
            foreground="#ffffff",
            outline="#5a5a62",
            border=3,
            radius=10,
            track="#34343a",
            stroke=22,
        ),
    ),
    "Retro": dict(
        accents=("#ffae42", "#ff7a3c", "#f2d03b", "#8fd14f"),
        background_opacity=0.95,
        style=dict(
            font="Mono",
            fill="#1a1206",
            end="#2d1e09",
            gradient="vertical",
            foreground="#ffd79a",
            outline="#b3701c",
            border=2,
            border_opacity=80,
            radius=4,
            track="#4a3312",
            stroke=12,
        ),
    ),
    "Detailed": dict(
        accents=("#5ee4c5", "#94baff", "#ffb27a", "#cba7ff"),
        background_opacity=0.9,
        style=dict(
            fill="#101c32",
            end="#1b3046",
            gradient="horizontal",
            outline="#487497",
            border=1,
            radius=18,
            shadow=3,
            stroke=10,
        ),
    ),
}
LOOK_KEYS = (
    "fill",
    "end",
    "foreground",
    "outline",
    "track",
    "font",
    "weight",
    "gradient",
    "radius",
    "shadow",
    "border",
    "border_opacity",
    "stroke",
)


def look_style(name, accent):
    look = LOOKS[name]
    style = {k: accent if v == "accent" else v for k, v in look["style"].items()}
    return style | look.get("tints", {}).get(accent, {})


for _name, _look in LOOKS.items():
    ACCENTS[_name] = _look["accents"][0]
    PRESETS[_name] = look_style(_name, ACCENTS[_name])


def restyle(widget, name, index=0):
    """Change only appearance. Content, position and size stay the same."""
    look = LOOKS[name]
    accent = look["accents"][index % len(look["accents"])]
    old = widget.get("style", {})
    kept = {k: v for k, v in old.items() if k not in LOOK_KEYS}
    kept.setdefault("kind", "text" if widget["source"] == "text" else "auto")
    widget["style"] = kept | look_style(name, accent)
    widget["accent"] = accent
    widget["background_opacity"] = look["background_opacity"]


def matching(widgets):
    """Appearance for a new widget that suits the ones already there."""
    for w in reversed(widgets):
        if w.get("style") and w["source"] not in ("text", *SPECIAL):
            style = {k: v for k, v in w["style"].items() if k in LOOK_KEYS}
            return style, w["accent"], w["background_opacity"]
    accent = ACCENTS["Glass"]
    return look_style("Glass", accent), accent, LOOKS["Glass"]["background_opacity"]


def validate(style):
    if not isinstance(style, dict) or style.keys() - DEFAULTS.keys():
        raise ValueError("Unknown widget style properties")
    for key, v in style.items():
        if key in LIMITS:
            low, high = LIMITS[key]
            ok = type(v) is int and low <= v <= high
        elif key in CHOICES:
            ok = v in CHOICES[key]
        elif key in FLAGS or key == SOUND:
            ok = type(v) is bool
        elif key == "unit":
            ok = isinstance(v, str) and len(v) <= 8 and v.isprintable() and v == v.strip()
        elif key == "thresholds":
            ok = isinstance(v, str) and (not v or len(v) <= 256 and re.fullmatch(THRESHOLDS, v) and ordered(v))
        else:
            ok = isinstance(v, str) and re.fullmatch("#[0-9a-fA-F]{6}", v)
        if not ok:
            raise ValueError(f"Invalid widget style: {key}")
    if style.get("minimum", 0) >= style.get("maximum", 100):
        raise ValueError("The scale's minimum must be below its maximum")


@lru_cache(maxsize=256)
def bands(text):
    return tuple((float(a), c) for a, c in (row.split(" ") for row in text.split(", "))) if text else ()


def printable(text):
    """True if it can be drawn. Persian and Indian scripts need the two invisible joiners."""
    return text.replace("\u200c", "").replace("\u200d", "").isprintable()


def ordered(text):
    at = [a for a, _ in bands(text)]
    return len(at) <= BANDS and all(a < b for a, b in zip(at, at[1:]))


def write_bands(rows):
    return ", ".join(f"{round(float(at), 3):.3f}".rstrip("0").rstrip(".") + f" {color}" for at, color in rows)


def tint(s, v, accent):
    """The accent for a value. The alert goes ahead of the colors by value."""
    if v is None:
        return accent
    if s["warning"] and v >= s["warning"]:
        return s["warning_color"]
    return next((c for at, c in reversed(bands(s["thresholds"])) if v > at), accent)


def share(s, v):
    """Where a value is on the widget's scale, from 0 to 1."""
    return max(0, min(1, (v - s["minimum"]) / (s["maximum"] - s["minimum"])))


def measured(value, unit):
    """The reading with another unit. The number stays as it is."""
    amount = re.match(r"-?\d+(?:\.\d+)?", str(value))
    return amount[0] + (" " if unit[0].isalpha() else "") + unit if amount else str(value)


def wordy(source):
    return bool(re.fullmatch(WORDS, source))


def graphic(source, kind):
    """The bar, gauge or graph a widget has, or "" when it only shows text."""
    if source in SPECIAL or wordy(source):
        return ""
    if kind == "auto" and re.fullmatch(PERCENT, source):
        return "bar"
    return GRAPHICS.get(kind, "")


def parts(source, kind):
    """What the widget's flags leave out, in words."""
    if source == "playing":
        return {"show_value": "Show progress", "show_graphic": "Show cover art"}
    found = graphic(source, kind)
    return {"show_value": "Show value", "show_graphic": f"Show {found}"} if found else {}


TEXT = {"font", "weight", "align", "text_opacity"}
SCALE = {"minimum", "maximum"}
READING = {"unit", "thresholds", "warning", "warning_color"}
# What each special widget draws with, besides its background.
DRAWS = {
    "video": {"fit"},
    "photo": {"fit"},
    "terminal": {"font_size", "foreground", "accent"},
    "playing": TEXT | {"font_size", "foreground", "track", "stroke", "accent"},
    "levels": TEXT | {"track", "accent"},
    "calendar": TEXT | {"foreground", "accent"},
    "reminders": TEXT | {"foreground", "warning_color", "accent"},
    "cores": TEXT | {"track", "thresholds", "warning", "warning_color", "accent"},
    "top": TEXT | {"foreground", "accent"},
    "jobs": TEXT | {"foreground", "track", "warning_color", "accent"},
}


def draws(source, kind, meter="spectrum"):
    """The options that change this widget's picture. The others are not offered."""
    if kind in DRAWS:
        return DRAWS[kind] | ({"warning_color"} if meter == "vu" and kind == "levels" else set())
    found = TEXT | {"font_size", "accent"}
    if source == "text" or kind == "text":
        return found
    found |= {"foreground"}
    if wordy(source):
        return found
    found |= READING
    # An automatic widget draws a bar for whole numbers, which other programs can send too.
    picture = graphic(source, kind) or (kind == "auto" and "bar")
    if picture:
        found |= SCALE | {"track", "stroke"}
    if picture == "graph":
        found |= {"history"}
    return found - {"align"} if picture == "gauge" else found


def number(source, value):
    if source in SPECIAL or wordy(source):
        return None
    if source.startswith("data."):
        # Other programs choose their own units.
        match = re.fullmatch(r"(-?\d+(?:\.\d+)?) ?[^\d\s]{0,8}", str(value))
        return float(match[1]) if match else None
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)(°C|°F| W| RPM| MB/s| GB|%)?", str(value))
    if not match:
        return None
    # Theme limits and alerts are in Celsius, whatever unit is displayed.
    amount = float(match[1])
    return (amount - 32) * 5 / 9 if match[2] == "°F" else amount


class History:
    """One bounded ring per visible graph source. Never stores rendered images."""

    def __init__(self):
        self.series = {}

    def update(self, widgets, values, times=1):
        """Add one point per second. times is how many seconds have passed."""
        wanted = {
            w["source"] for w in widgets if w.get("style", {}).get("kind") == "graph"
        }
        for key in self.series.keys() - wanted:
            del self.series[key]
        for key in wanted:
            if key not in self.series:
                self.series[key] = deque(maxlen=120)
            row = self.series[key]
            row.extend([number(key, values.get(key))] * (times if row else max(1, times)))
        return {key: tuple(samples) for key, samples in self.series.items()}
