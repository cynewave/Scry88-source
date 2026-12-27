"""Local playback plans. Profiles never grant device access."""

import re
from pathlib import Path

import yaml

from . import alerts, context, theme
from .conditions import DAYS, minute
from .theme import require


def metric(key):
    return isinstance(key, str) and (
        key in {"cpu", "memory", "disk"} or re.fullmatch(theme.SOURCE_PATTERN, key)
    )


def sibling(name):
    require(
        isinstance(name, str) and re.fullmatch(r"[\w][\w .()-]{0,119}\.ya?ml", name),
        "Choose a sibling YAML layout filename",
    )


def layouts(plan):
    """Every dashboard a schedule can show, each once and in a fixed order."""
    rows = plan["pages"] + plan.get("schedule", []) + plan.get("switch", [])
    return list(dict.fromkeys(row["layout"] for row in rows))


def validate(plan):
    theme.newer(plan, "schedule")
    require(
        isinstance(plan, dict)
        and set(plan) - {"remap", "schedule", "brightness", "power", "alerts", "switch", "transition"}
        == {"version", "pages"}
        and type(plan["version"]) is int
        and plan["version"] == 1,
        "Expected a v1 playback profile",
    )
    require(plan.get("transition", "fade") == "fade", "The only transition is fade")
    pages = plan["pages"]
    rules = plan.get("schedule", [])
    require(
        isinstance(pages, list)
        and 1 <= len(pages) <= 32
        and isinstance(rules, list)
        and len(rules) <= 32,
        "Use 1–32 pages and up to 32 schedules",
    )
    mapping = plan.get("remap", {})
    require(
        isinstance(mapping, dict)
        and len(mapping) <= 128
        and all(metric(k) and metric(v) for k, v in mapping.items()),
        "Invalid sensor mapping",
    )
    spans = []
    for i, row in enumerate(pages + rules):
        regular = i < len(pages)
        require(
            isinstance(row, dict)
            and set(row)
            == (
                {"layout", "seconds"} if regular else {"layout", "days", "start", "end"}
            ),
            "Invalid page or schedule fields",
        )
        name = row["layout"]
        sibling(name)
        if regular:
            require(
                type(row["seconds"]) is int and 1 <= row["seconds"] <= 86400,
                "Page duration must be 1–86400 seconds",
            )
            continue
        window(spans, row, name)
    power = plan.get("power", [])
    require(
        isinstance(power, list) and len(power) <= 32, "Use at most 32 display windows"
    )
    if power or "brightness" in plan:
        level = plan.get("brightness")
        require(
            type(level) is int and 1 <= level <= 100,
            "Set a normal brightness of 1–100%",
        )
    power_spans = []
    for row in power:
        require(
            isinstance(row, dict)
            and set(row) == {"days", "start", "end", "level"}
            and type(row["level"]) is int
            and 0 <= row["level"] <= 100,
            "Use 0 for sleep or 1–100 for brightness",
        )
        window(power_spans, row, row["level"])
    alerts.validate(plan.get("alerts", []))
    context.validate(plan.get("switch", []))
    for row in plan.get("switch", []):
        sibling(row["layout"])
    return spans


def window(spans, row, name):
    start, end = minute(row["start"]), minute(row["end"])
    days = row["days"]
    require(
        isinstance(days, list)
        and 1 <= len(days) <= 7
        and all(day in DAYS for day in days)
        and start != end,
        "Choose weekdays and distinct start and end times",
    )
    for day in days:
        low = DAYS.index(day) * 1440 + start
        high = low + (end - start) % 1440
        for a, b in [(low, min(high, 10080)), (0, high - 10080)]:
            if a >= b:
                continue
            require(all(a >= y or b <= x for x, y, _ in spans), "Schedules overlap")
            spans.append((a, b, name))


def read(path):
    with Path(path).open("rb") as f:
        data = f.read(theme.LIMIT + 1)
    require(len(data) <= theme.LIMIT, "Schedule exceeds 256 KiB")
    plan = yaml.load(data.decode(), Loader=theme.Loader)
    validate(plan)
    return plan


class Timetable:
    """The times in a schedule, without its dashboards."""

    def __init__(self, plan):
        self.plan = plan
        self.spans = validate(plan)
        self.power = []
        for row in plan.get("power", []):
            window(self.power, row, row["level"])

    def level(self, wall):
        minute_of_week = wall.weekday() * 1440 + wall.hour * 60 + wall.minute
        for start, end, level in self.power:
            if start <= minute_of_week < end:
                return level
        return self.plan.get("brightness")


class Playlist(Timetable):
    def __init__(self, path):
        path = Path(path).resolve()
        super().__init__(read(path))
        self.docs = {}
        for name in layouts(self.plan):
            file = path.parent / name
            require(
                file.is_file() and not file.is_symlink(),
                f"Missing or linked layout: {name}",
            )
            doc = theme.read(file)
            for w in doc["widgets"]:
                w["source"] = self.plan.get("remap", {}).get(w["source"], w["source"])
                c = w.get("visible", {})
                if "source" in c:
                    c["source"] = self.plan.get("remap", {}).get(c["source"], c["source"])
            theme.validate(doc)
            self.docs[name] = (file, doc)
        self.epoch = None
        self.scheduled = False

    def pick(self, wall, now):
        minute_of_week = wall.weekday() * 1440 + wall.hour * 60 + wall.minute
        for start, end, name in self.spans:
            if start <= minute_of_week < end:
                self.scheduled = True
                return name
        if self.epoch is None or self.scheduled:
            self.epoch = now
            self.scheduled = False
        pages = self.plan["pages"]
        offset = (now - self.epoch) % sum(p["seconds"] for p in pages)
        for row in pages:
            offset -= row["seconds"]
            if offset < 0:
                return row["layout"]
        return pages[0]["layout"]
