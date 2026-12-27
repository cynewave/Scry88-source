"""Single widgets as small, readable files. Data only: nothing in one is ever run or opened."""

import json
import re
from pathlib import Path

import yaml

from . import typefaces
from . import alerts, devices, sensors, styles, theme

VERSION = 1
SUFFIX = ".scrywidget"
LIMIT = 16 * 1024
PRESETS = 100
SIDES = (64, 1920)
REFRESH = (100, 3_600_000)  # What a file may ask for. It is kept within styles.REFRESH.
TYPES = {"radial": "gauge", "bar": "bar", "graph": "graph", "number": "value", "text": "text", "auto": "auto"}
KINDS = {v: k for k, v in TYPES.items()}

# Names that mean the same on every computer, with what they are here if there is no better match.
LOGICAL = {
    "cpu.load": ("cpu", r"cpu"),
    "cpu.temperature": ("hw.coretemp.0.temp1", r"hw\.(?:coretemp|k10temp|zenpower|cpu_thermal)\.\d+\.temp1"),
    "memory.used": ("memory", r"memory"),
    "disk.used": ("disk", r"disk"),
    "gpu.load": ("gpu0.load", r"gpu\d+\.load"),
    "gpu.temperature": ("gpu0.temperature", r"gpu\d+\.temperature"),
    "gpu.memory": ("gpu0.vram", r"gpu\d+\.vram"),
    "gpu.power": ("gpu0.power", r"gpu\d+\.power"),
    "gpu.fan": ("gpu0.fan", r"gpu\d+\.fan"),
    "network.download": ("net.eth0.rx", r"net\..+\.rx"),
    "network.upload": ("net.eth0.tx", r"net\..+\.tx"),
    "battery.charge": ("battery.BAT0.charge", r"battery\..+\.charge"),
}
PLAIN = ("time", "date", "datetime", "uptime", "text")
WORDS = {
    "cpu.load": "processor load", "cpu.temperature": "processor temperature", "memory.used": "memory use",
    "disk.used": "disk use", "gpu.load": "graphics load", "gpu.temperature": "graphics temperature",
    "gpu.memory": "graphics memory", "gpu.power": "graphics power", "gpu.fan": "graphics fan",
    "network.download": "download speed", "network.upload": "upload speed", "battery.charge": "battery charge",
}
# Names in the file, and what they are in a layout.
STYLE = {
    "foreground": "foreground", "gradient": "gradient", "background_end": "end", "font": "font", "weight": "weight",
    "align": "align", "font_size": "font_size", "text_opacity": "text_opacity", "radius": "radius", "padding": "padding",
    "border": "border", "border_color": "outline", "border_opacity": "border_opacity", "shadow": "shadow",
    "line": "stroke", "track": "track",
}
DISPLAY = {"minimum": "minimum", "maximum": "maximum", "samples": "history", "show_value": "show_value", "show_graphic": "show_graphic"}


class Problem(ValueError):
    """What is wrong, and the entry it is about."""

    def __init__(self, field, words):
        super().__init__(f"{field}: {words}" if field else words)
        self.field = field


def fields(value, where, needed, optional=()):
    if not isinstance(value, dict):
        raise Problem(where, "expected a group of entries")
    dot = where + "." if where else ""
    for key in value:
        if key not in needed and key not in optional:
            raise Problem(f"{dot}{key}", "this entry is not known")
    for key in needed:
        if key not in value:
            raise Problem(f"{dot}{key}", "this entry is missing")


def whole(value, where, low, high):
    if type(value) is not int or not low <= value <= high:
        raise Problem(where, f"use a whole number from {low} to {high}")
    return value


def part(value, where):
    # Refuses .nan and .inf too.
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise Problem(where, "use a number from 0 to 1")
    return value


def color(value, where):
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        raise Problem(where, 'use a color such as "#00ffaa"')
    return value.lower()


def words(value, where, longest, empty=False):
    if not isinstance(value, str) or len(value) > longest or not styles.printable(value) or not (empty or value.strip()):
        raise Problem(where, f"use printable text of at most {longest} characters")
    return value


def known(sensor):
    return isinstance(sensor, str) and (
        sensor in LOGICAL or sensor in PLAIN or sensor in sensors.BASE or bool(re.fullmatch(sensors.SOURCE_PATTERN, sensor))
    )


def parse(text):
    """Read and check one widget. Return it as plain data."""
    data = text.encode() if isinstance(text, str) else text
    if len(data) > LIMIT:
        raise Problem("", "This widget file is larger than 16 KiB")
    try:
        spec = yaml.load(data.decode("utf-8"), Loader=theme.Loader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        raise Problem("", f"Line {mark.line + 1} is not valid YAML" if mark else "This is not valid YAML") from exc
    except (UnicodeDecodeError, RecursionError, OverflowError) as exc:
        raise Problem("", "This is not a widget file") from exc
    except ValueError as exc:
        # Aliases, tags, repeated names, deep nesting, impossible dates and huge numbers
        raise Problem("", str(exc)[:200]) from exc
    check(spec)
    return spec


def check(spec):
    fields(spec, "", ("name", "version", "size", "sensor", "display"), ("label", "style", "thresholds", "alert", "refresh", "private", "typeface"))
    if "typeface" in spec and not typefaces.valid(spec["typeface"]):
        raise Problem("typeface", "expected a font family and style")
    if type(spec["version"]) is not int or spec["version"] != VERSION:
        raise Problem("version", f"this Scry88 reads version {VERSION}")
    words(spec["name"], "name", 64)
    words(spec.get("label", ""), "label", 64, True)
    fields(spec["size"], "size", ("width", "height"))
    for key in ("width", "height"):
        whole(spec["size"][key], "size." + key, *SIDES)
    if not known(spec["sensor"]):
        raise Problem("sensor", "this sensor name is not known")
    shown = spec["display"]
    fields(shown, "display", ("type",), (*DISPLAY, "unit", "clock"))
    kind = shown["type"]
    if not isinstance(kind, str) or kind not in TYPES:
        raise Problem("display.type", "use one of " + ", ".join(TYPES))
    if (kind == "text") != (spec["sensor"] == "text"):
        raise Problem("display.type", "text goes with the sensor text, and only with it")
    if kind == "text" and not spec.get("label", "").strip():
        raise Problem("label", "write the text to show")
    if kind in ("radial", "bar", "graph") and spec["sensor"] not in LOGICAL and styles.wordy(spec["sensor"]):
        raise Problem("display.type", "this sensor has no number to draw")
    for key, name in DISPLAY.items():
        if key in shown:
            if name in styles.FLAGS:
                if type(shown[key]) is not bool:
                    raise Problem("display." + key, "use true or false")
            else:
                whole(shown[key], "display." + key, *styles.LIMITS[name])
    if shown.get("minimum", 0) >= shown.get("maximum", 100):
        raise Problem("display.minimum", "this must be below the maximum")
    if words(shown.get("unit", ""), "display.unit", 8, True).strip() != shown.get("unit", ""):
        raise Problem("display.unit", "leave out spaces around the unit")
    if type(shown.get("clock", 24)) is not int or shown.get("clock", 24) not in (12, 24):
        raise Problem("display.clock", "use 12 or 24")
    look = spec.get("style", {})
    fields(look, "style", (), (*STYLE, "background", "background_opacity", "opacity", "accent"))
    for key, value in look.items():
        where = "style." + key
        name = STYLE.get(key)
        if key in ("opacity", "background_opacity"):
            part(value, where)
        elif name in styles.LIMITS:
            whole(value, where, *styles.LIMITS[name])
        elif name in styles.CHOICES:
            if not isinstance(value, str) or value not in styles.CHOICES[name]:
                raise Problem(where, "use one of " + ", ".join(styles.CHOICES[name]))
        elif key != "background" or value != "transparent":
            color(value, where)
    rows = spec.get("thresholds", [])
    if not isinstance(rows, list) or len(rows) > styles.BANDS:
        raise Problem("thresholds", f"use a list of at most {styles.BANDS}")
    last = None
    for i, row in enumerate(rows, 1):
        where = f"thresholds {i}"
        fields(row, where, ("above", "color"))
        at = row["above"]
        if type(at) not in (int, float) or not -styles.WIDEST <= at <= styles.WIDEST:
            raise Problem(where + ".above", "use a number")
        if last is not None and at <= last:
            raise Problem(where + ".above", "put the lowest first, each only once")
        last = at
        color(row["color"], where + ".color")
    if "alert" in spec:
        fields(spec["alert"], "alert", ("at", "color"))
        whole(spec["alert"]["at"], "alert.at", *styles.LIMITS["warning"])
        color(spec["alert"]["color"], "alert.color")
    if "refresh" in spec:
        whole(spec["refresh"], "refresh", *REFRESH)
    if type(spec.get("private", False)) is not bool:
        raise Problem("private", "use true or false")


# What a name means on this computer


def path():
    return devices.config() / "scry88/sensors.json"


def mapped():
    """Choices made earlier for names that did not match by themselves."""
    try:
        with path().open("rb") as f:
            data = json.loads(f.read(LIMIT))
        return {k: v for k, v in data.items() if k in LOGICAL and isinstance(v, str) and re.fullmatch(f"cpu|memory|disk|{sensors.SOURCE_PATTERN}", v)}
    except (OSError, ValueError, AttributeError, RecursionError):
        return {}


def remember(sensor, source):
    if sensor in LOGICAL:
        devices.save(path(), json.dumps(mapped() | {sensor: source}))


def resolve(sensor, names):
    """The local source, and whether this computer has it."""
    if sensor not in LOGICAL:
        return sensor, sensor in names or sensor == "text"
    chosen = mapped().get(sensor)
    if chosen in names:
        return chosen, True
    usual, pattern = LOGICAL[sensor]
    found = [k for k in names if re.fullmatch(pattern, k)]
    if sensor.startswith("network."):
        found.sort(key=lambda k: not sensors.connected(k))
    return (found[0], True) if found else (usual, False)


def logical(source, names):
    """A name that works elsewhere, if the source is the one it stands for here."""
    for sensor, (usual, _) in LOGICAL.items():
        found, here = resolve(sensor, names)
        if source == (found if here else usual):
            return sensor
    return source


def build(spec, source):
    """The widget as a layout has it, at the top left corner."""
    look, shown = spec.get("style", {}), spec["display"]
    style = {"kind": TYPES[shown["type"]]}
    style |= {name: look[key].lower() if name in styles.COLORS else look[key] for key, name in STYLE.items() if key in look}
    style |= {name: shown[key] for key, name in DISPLAY.items() if key in shown}
    fill = look.get("background", styles.DEFAULTS["fill"])
    if fill != "transparent":
        style["fill"] = fill.lower()
    # The reading's own unit follows the app's setting for temperatures.
    if shown.get("unit") and shown["unit"] != alerts.unit(source).strip():
        style["unit"] = shown["unit"]
    if spec.get("thresholds"):
        style["thresholds"] = styles.write_bands((r["above"], r["color"].lower()) for r in spec["thresholds"])
    if "alert" in spec:
        style |= {"warning": spec["alert"]["at"], "warning_color": spec["alert"]["color"].lower()}
    w = dict(
        source=source, label=spec.get("label", ""), x=0, y=0, **spec["size"],
        accent=look.get("accent", styles.ACCENTS["Midnight"]).lower(),
        opacity=look.get("opacity", 1),
        background_opacity=0 if fill == "transparent" else look.get("background_opacity", 1),
        style={k: v for k, v in style.items() if k == "kind" or v != styles.DEFAULTS[k]},
    )
    if "refresh" in spec:
        low, high = styles.REFRESH
        w["refresh"] = max(low, min(high, spec["refresh"]))
    if "typeface" in spec:
        w["typeface"] = dict(spec["typeface"])
    if spec.get("private"):
        w["private"] = True
    if "clock" in shown and source in ("time", "datetime"):
        w["clock"] = shown["clock"]
    return w


def able(w):
    return w["source"] not in styles.SPECIAL


def spec_of(w, names, name=""):
    if not able(w):
        raise Problem("", "Widget files are for readings and text. Share a theme to pass on other widgets.")
    s = styles.DEFAULTS | w.get("style", {"kind": "text" if w["source"] == "text" else "auto"})
    sensor = logical(w["source"], names)
    kind = "text" if w["source"] == "text" else s["kind"]
    shown = {"type": KINDS[kind]}
    if kind != "text":
        unit = s["unit"] or alerts.unit(w["source"]).strip()
        shown |= {"minimum": s["minimum"], "maximum": s["maximum"]} | ({"unit": unit} if unit else {})
        shown |= {k: s[n] for k, n in DISPLAY.items() if k not in shown and s[n] != styles.DEFAULTS[n]}
    if "clock" in w:
        shown["clock"] = w["clock"]
    look = {"background": s["fill"] if w["background_opacity"] else "transparent"}
    if w["background_opacity"] not in (0, 1):
        look["background_opacity"] = w["background_opacity"]
    look |= {"opacity": w["opacity"], "foreground": s["foreground"], "accent": w["accent"]}
    look |= {k: s[n] for k, n in STYLE.items() if k not in look and s[n] != styles.DEFAULTS[n]}
    spec = {
        "name": name.strip()[:64] or w["label"].strip() or sensor, "version": VERSION, "label": w["label"],
        "size": {"width": w["width"], "height": w["height"]}, "sensor": sensor, "display": shown, "style": look,
    }
    if s["thresholds"]:
        spec["thresholds"] = [{"above": a, "color": c} for a, c in styles.bands(s["thresholds"])]
    if s["warning"]:
        spec["alert"] = {"at": s["warning"], "color": s["warning_color"]}
    for key in ("refresh", "private", "typeface"):
        if key in w:
            spec[key] = w[key]
    check(spec)
    return spec


def dump(spec):
    return yaml.safe_dump(spec, sort_keys=False, allow_unicode=True)


def read(file):
    with Path(file).open("rb") as f:
        return parse(f.read(LIMIT + 1))


# Presets


def shelf():
    return devices.config() / "scry88/widgets"


def presets():
    """Saved widgets by name. Damaged files are left out."""
    found = {}
    if not shelf().is_dir():
        return found
    for file in sorted(shelf().glob("*" + SUFFIX))[:PRESETS]:
        if file.is_symlink():
            continue
        try:
            found[read(file)["name"]] = file
        except (OSError, ValueError):
            continue
    return dict(sorted(found.items(), key=lambda row: row[0].casefold()))


def keep(spec):
    """Save as a preset. The same name replaces the older one."""
    have = presets()
    if spec["name"] not in have and len(have) >= PRESETS:
        raise Problem("", f"You already have {PRESETS} presets. Delete one first.")
    base = re.sub(r"[^\w-]+", "-", spec["name"]).strip("-")[:48] or "widget"
    file, i = have.get(spec["name"], shelf() / (base + SUFFIX)), 2
    while spec["name"] not in have and file.exists():
        file, i = shelf() / f"{base}-{i}{SUFFIX}", i + 1
    devices.save(file, dump(spec))
    return file


def forget(name):
    file = presets().get(name)
    if file:
        file.unlink(missing_ok=True)
