"""A deliberately small, data-only YAML dialect. No paths or commands."""

import os
import re
import tempfile
from pathlib import Path

import yaml

from . import typefaces
from . import conditions, playing, styles
from .sensors import BASE, SOURCE_PATTERN

SOURCES = tuple(BASE)
# Bounds the work an untrusted file can cause. Room for several hundred widgets.
LIMIT = 256 * 1024
GROUPS = 999
CROP = ("zoom", "pan_x", "pan_y")
MAX_PAPERS = 16
CLIPS = {"video": 2, "photo": 4}


class Loader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        event = self.peek_event()
        if event.anchor or event.tag or isinstance(event, yaml.AliasEvent):
            raise ValueError("Tags, anchors and aliases are disabled")
        self.depth = getattr(self, "depth", 0) + 1
        if self.depth > 6:
            raise ValueError("Excessive nesting")
        node = super().compose_node(parent, index)
        self.depth -= 1
        return node

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if key.tag != "tag:yaml.org,2002:str" or key.value in seen:
                raise ValueError(
                    "Duplicate or invalid key at line %d" % (key.start_mark.line + 1)
                )
            seen.add(key.value)
        return super().construct_mapping(node, deep)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def newer(data, what):
    """Say so when a later version made a file, before complaining about its contents."""
    version = data.get("version") if isinstance(data, dict) else None
    require(not (type(version) is int and version > 1), f"This {what} needs a newer version of Scry88.")


def validate(doc):
    newer(doc, "dashboard")
    require(
        isinstance(doc, dict)
        and set(doc) - {"colors", "other", "typeface", "wallpaper_opacity"} == {"version", "rotation", "background", "widgets"},
        "Expected version, rotation, background and widgets",
    )
    require(type(doc["version"]) is int and doc["version"] == 1, "Unsupported version")
    require("typeface" not in doc or typefaces.valid(doc["typeface"]), "Invalid dashboard font")
    angle = doc["rotation"]
    require(type(angle) is int and angle in (0, 90, 180, 270), "Invalid rotation")
    width, height = (1920, 480) if angle % 180 else (480, 1920)

    def color(value):
        require(
            isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value),
            "Expected #RRGGBB",
        )

    color(doc["background"])
    seen = doc.get("wallpaper_opacity", 1)
    require(type(seen) in (int, float) and 0 <= seen <= 1, "Invalid wallpaper opacity")
    colors = doc.get("colors", {})
    require(
        isinstance(colors, dict) and len(colors) <= 16 and all(re.fullmatch("[a-z_]{1,16}", k) for k in colors),
        "Invalid dashboard colors",
    )
    for v in colors.values():
        color(v)
    if "other" in doc:
        framing(doc["other"], {"zoom", "x", "y"})
    widgets = doc["widgets"]
    require(isinstance(widgets, list), "Expected a list of widgets")
    papers = set()
    clips = {}
    for i, w in enumerate(widgets, 1):
        msg = f"Widget {i}: "
        require(
            isinstance(w, dict)
            and set(w) - {"paper_crop", "paper", "typeface", "style", "group", "locked", "hidden", "clip", "clock", "lock_ratio", "visible", "private", "player", "refresh", "other", "linked", "uses"}
            == {
                "source",
                "label",
                "x",
                "y",
                "width",
                "height",
                "accent",
                "opacity",
                "background_opacity",
            },
            msg + "invalid fields",
        )
        require(
            isinstance(w["source"], str)
            and (
                w["source"] in styles.SPECIAL
                or w["source"] in SOURCES
                or re.fullmatch(SOURCE_PATTERN, w["source"])
            ),
            msg + "unknown source",
        )
        require(
            isinstance(w["label"], str)
            and len(w["label"]) <= 64
            and styles.printable(w["label"]),
            msg + "invalid label",
        )
        require(
            type(w.get("group", 1)) is int and 1 <= w.get("group", 1) <= GROUPS,
            msg + "invalid group",
        )
        require(
            type(w.get("linked", 1)) is int and 1 <= w.get("linked", 1) <= GROUPS,
            msg + "invalid linked size",
        )
        uses = w.get("uses", {})
        require(
            isinstance(uses, dict)
            and all(k in ("accent", *styles.COLORS) and isinstance(v, str) and v in colors for k, v in uses.items()),
            msg + "invalid use of dashboard colors",
        )
        if "other" in w:
            turned(w["other"], (height, width), msg)
        for flag in ("locked", "hidden", "lock_ratio", "private"):
            require(type(w.get(flag, False)) is bool, msg + "invalid " + flag)
        require(
            type(w.get("clock", 24)) is int and w.get("clock", 24) in (12, 24),
            msg + "clock must be 12 or 24",
        )
        low, high = styles.REFRESH
        require(
            type(w.get("refresh", low)) is int and low <= w.get("refresh", low) <= high,
            msg + "invalid refresh",
        )
        require(
            "player" not in w
            or w["source"] == "playing"
            and isinstance(w["player"], str)
            and re.fullmatch(playing.PLAYER, w["player"]),
            msg + "invalid player",
        )
        if "visible" in w:
            conditions.validate(w["visible"])
        color(w["accent"])
        require("typeface" not in w or typefaces.valid(w["typeface"]), msg + "invalid font")
        styles.validate(w.get("style", {}))
        source = w["source"]
        kind = w.get("style", {}).get("kind")
        special = source in styles.SPECIAL or kind in styles.SPECIAL
        require(
            (not special or source == kind) and (source in styles.MEDIA) == ("clip" in w),
            msg + "incomplete " + (source if source in styles.SPECIAL else "widget"),
        )
        if "paper_crop" in w:
            require("paper" in w, msg + "background framing requires an image")
            framing(w["paper_crop"], {"zoom", "x", "y"}, msg + "invalid background framing")
        if "paper" in w:
            require(isinstance(w["paper"], str) and re.fullmatch("[0-9a-f]{32}", w["paper"]),
                    msg + "invalid local background identifier")
            papers.add(w["paper"])
            require(len(papers) <= MAX_PAPERS, "Use at most 16 different widget backgrounds")
            require(w["paper"] not in clips, msg + "background and clip must have separate identifiers")
        if source in styles.MEDIA:
            require(
                isinstance(w["clip"], str) and re.fullmatch("[0-9a-f]{32}", w["clip"]),
                msg + "invalid local clip identifier",
            )
            require(
                w["clip"] not in papers and clips.setdefault(w["clip"], source) == source,
                msg + "a clip is either video or photos",
            )
            count = list(clips.values()).count(source)
            require(
                count <= CLIPS[source],
                "Use at most two separate videos per dashboard. Duplicate a widget to share playback."
                if source == "video"
                else "Use at most four separate photo widgets per dashboard.",
            )
        for key in ("opacity", "background_opacity"):
            v = w[key]
            require(
                type(v) in (int, float) and 0 <= v <= 1,
                msg + key + " must be 0–1",
            )
        for pos, size, limit in [("x", "width", width), ("y", "height", height)]:
            require(
                type(w[pos]) is int
                and type(w[size]) is int
                and 0 <= w[pos]
                and 64 <= w[size]
                and w[pos] + w[size] <= limit,
                msg + "invalid " + pos + " or " + size,
            )
    return width, height


def framing(value, keys, message="Invalid framing for the other orientation"):
    """Validate a saved panel or widget crop."""
    require(
        isinstance(value, dict)
        and set(value) == keys
        and all(type(v) in (int, float) for v in value.values())
        and 0.01 <= value["zoom"] <= 8
        and 0 <= value["x"] <= 1
        and 0 <= value["y"] <= 1,
        message,
    )


def turned(box, limits, msg):
    """Position, size and framing of a widget in the other orientation."""
    sides = {"x", "y", "width", "height"}
    require(isinstance(box, dict) and sides <= set(box) <= sides | set(CROP), msg + "invalid other orientation")
    for pos, size, limit in zip(("x", "y"), ("width", "height"), limits):
        require(
            type(box[pos]) is int and type(box[size]) is int
            and box[pos] >= 0 and box[size] >= 64 and box[pos] + box[size] <= limit,
            msg + "invalid other orientation",
        )
    styles.validate({k: box[k] for k in CROP if k in box})


def read(path):
    with Path(path).open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(len(data) <= LIMIT, "Layout exceeds 256 KiB")
    doc = yaml.load(data.decode("utf-8"), Loader=Loader)
    validate(doc)
    return doc


def write(path, doc):
    validate(doc)
    write_yaml(path, doc)


def encode(doc):
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode()
    require(len(data) <= LIMIT, "Layout exceeds 256 KiB")
    return data


def write_yaml(path, doc):
    data = encode(doc)
    with tempfile.NamedTemporaryFile(dir=Path(path).parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
