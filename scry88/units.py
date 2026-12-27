"""How this user reads clocks and temperatures. Themes stay the same for everyone."""

import json
import locale
import re
from datetime import time

from . import devices

SPLIT = "  ·  "
# Sources that show a time of day.
TIMES = ("time", "datetime")
DEFAULTS = {"clock": 24, "fahrenheit": False}
# Per widget. Without a choice, a clock follows the setting above.
CLOCKS = ((None, "App setting"), (24, "24-hour"), (12, "12-hour"))


def path():
    return devices.config() / "scry88/units.json"


def load():
    try:
        with path().open("rb") as f:
            data = json.loads(f.read(1024))
        if data["clock"] in (12, 24) and type(data["fahrenheit"]) is bool:
            return {key: data[key] for key in DEFAULTS}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(DEFAULTS)


def save(clock, fahrenheit):
    if clock not in (12, 24) or type(fahrenheit) is not bool:
        raise ValueError("Choose a 12 or 24-hour clock and a temperature unit")
    devices.save(path(), json.dumps({"clock": clock, "fahrenheit": fahrenheit}))


def suggested():
    """Guess from the desktop region, for first-time setup only."""
    try:
        locale.setlocale(locale.LC_TIME, "")
        clock = 12 if locale.nl_langinfo(locale.T_FMT_AMPM) and (
            "%p" in locale.nl_langinfo(locale.T_FMT)
            or "%r" in locale.nl_langinfo(locale.T_FMT)
        ) else 24
        region = (locale.getlocale(locale.LC_TIME)[0] or "").partition("_")[2]
    except (locale.Error, ValueError):
        return dict(DEFAULTS)
    return {"clock": clock, "fahrenheit": region in ("US", "LR", "BS", "BZ", "KY", "PW")}


def clock(now, hours):
    if hours == 24:
        return now.strftime("%H:%M")
    return f"{now.hour % 12 or 12}:{now.minute:02d} {'AM' if now.hour < 12 else 'PM'}"


def together(widget, values):
    """Time and date for the widget that shows both."""
    if "datetime" in values:
        shown, _, day = str(values["datetime"]).partition(SPLIT)
    else:
        shown, day = str(values.get("time", "—")), str(values.get("date", ""))
    return reading({**widget, "source": "time"}, {"time": shown}), day


def reading(widget, values):
    """The value a widget shows, with its own clock choice applied."""
    if widget["source"] == "datetime":
        shown, day = together(widget, values)
        return shown + SPLIT + day if day else shown
    value = values.get(widget["source"], "—")
    if widget["source"] != "time" or "clock" not in widget:
        return value
    match = re.fullmatch(r"(\d{1,2}):(\d\d)(?: ([AP])M)?", str(value))
    if not match:
        return value
    hour = int(match[1])
    if match[3]:
        hour = hour % 12 + (12 if match[3] == "P" else 0)
    return clock(time(hour, int(match[2])), widget["clock"])


def temperature(celsius, fahrenheit, digits=1):
    value = celsius * 9 / 5 + 32 if fahrenheit else celsius
    return f"{value:.{digits}f}°{'F' if fahrenheit else 'C'}"
