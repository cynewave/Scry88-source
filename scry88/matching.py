"""Things several widgets share: linked sizes, dashboard colors, copied styles.

A dashboard always holds the finished values, so the panel needs none of this."""

from copy import deepcopy

from . import styles, ui
from .qt import C, G, W

# Dashboard colors, and the parts of a widget that follow each unless told otherwise.
ROLES = {
    "main": ("Main", ("accent",)),
    "second": ("Second", ()),
    "text": ("Values", ("foreground",)),
    "card": ("Background", ("fill",)),
    "card_end": ("Gradient end", ("end",)),
    "border": ("Border", ("outline",)),
    "track": ("Track", ("track",)),
    "alert": ("Alert", ("warning_color",)),
}
PARTS = ("accent", *styles.COLORS)
STYLE = (*styles.LOOK_KEYS, "padding", "text_opacity", "warning_color", "align", "font_size")


def value(w, part):
    return w["accent"] if part == "accent" else (styles.DEFAULTS | w.get("style", {}))[part]


def put(w, part, color):
    if part == "accent":
        w["accent"] = color
    else:
        w.setdefault("style", {"kind": "text" if w["source"] == "text" else "auto"})[part] = color


def usual(widgets, part):
    """The color most widgets have now."""
    found = [value(w, part) for w in widgets]
    return max(found, key=found.count) if found else (styles.ACCENTS["Glass"] if part == "accent" else styles.DEFAULTS[part])


def follow(doc, widgets, role=None):
    """Let widgets take the dashboard's colors. role chooses the accent."""
    colors = doc.setdefault("colors", {})
    for name, (_, parts) in ROLES.items():
        for part in parts:
            colors.setdefault(name, usual(doc["widgets"], part))
    colors.setdefault("second", styles.LOOKS["Glass"]["accents"][1])
    for w in widgets:
        w["uses"] = {part: name for name, (_, parts) in ROLES.items() for part in parts}
        if role:
            w["uses"]["accent"] = role
        for part, name in w["uses"].items():
            put(w, part, colors[name])


def stop(widgets):
    for w in widgets:
        w.pop("uses", None)


def recolor(doc, role, color):
    doc["colors"][role] = color
    for w in doc["widgets"]:
        for part, name in w.get("uses", {}).items():
            if name == role:
                put(w, part, color)


def settle(doc, before):
    """After an edit: a color picked for one widget wins, and linked sizes follow.

    Return True if other widgets were changed too."""
    colors = doc.get("colors", {})
    for w in doc["widgets"]:
        uses = w.get("uses")
        if uses:
            for part in [p for p, name in uses.items() if value(w, p) != colors.get(name)]:
                del uses[part]
            if not uses:
                del w["uses"]
    old = before["widgets"]
    if len(old) != len(doc["widgets"]) or before["rotation"] != doc["rotation"]:
        return False
    limit = (1920, 480) if doc["rotation"] % 180 else (480, 1920)
    moved = False
    for a, b in zip(old, doc["widgets"]):
        size = b["width"], b["height"]
        if "linked" not in b or a.get("linked") != b["linked"] or size == (a["width"], a["height"]):
            continue
        for w in doc["widgets"]:
            if w is b or w.get("linked") != b["linked"] or w.get("locked") or (w["width"], w["height"]) == size:
                continue
            w["width"], w["height"] = size
            for p, d, n in (("x", 0, limit[0]), ("y", 1, limit[1])):
                w[p] = min(w[p], n - size[d])
            moved = True
        break
    return moved


def link(doc, widgets):
    used = {w.get("linked") for w in doc["widgets"]}
    n = next(i for i in range(1, 1000) if i not in used)
    first = widgets[0]
    limit = (1920, 480) if doc["rotation"] % 180 else (480, 1920)
    for w in widgets:
        w["linked"] = n
        same(w, first, ("width", "height"), limit)


def same(w, first, sides, limit):
    for d in sides:
        p, n = ("x", limit[0]) if d == "width" else ("y", limit[1])
        w[d] = first[d]
        w[p] = min(w[p], n - w[d])


def style_of(w):
    """How a widget looks, without what it shows."""
    s = styles.DEFAULTS | w.get("style", {})
    return deepcopy({"typeface": w.get("typeface"), "accent": w["accent"], "opacity": w["opacity"], "background_opacity": w["background_opacity"], "style": {k: s[k] for k in STYLE}, "uses": w.get("uses", {})})


def dress(w, look, colors):
    if look.get("typeface"):
        w["typeface"] = dict(look["typeface"])
    else:
        w.pop("typeface", None)
    for key in ("accent", "opacity", "background_opacity"):
        w[key] = look[key]
    s = w.setdefault("style", {"kind": "text" if w["source"] == "text" else "auto"})
    for key, v in look["style"].items():
        if v == styles.DEFAULTS[key]:
            s.pop(key, None)
        else:
            s[key] = v
    w.pop("uses", None)
    uses = {p: n for p, n in look["uses"].items() if colors.get(n) == value(w, p)}
    if uses:
        w["uses"] = uses


class Colors(W.QDialog):
    """Colors of the whole dashboard. Closing it keeps them as one step for Undo."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setWindowTitle("Dashboard colors")
        self.before = editor.snapshot()
        box = W.QVBoxLayout(self)
        hint = ui.label("Widgets that follow these colors change together. A color you pick for one widget stays its own.", "hint")
        hint.setMaximumWidth(ui.px(420))
        box.addWidget(hint)
        form = W.QFormLayout()
        box.addLayout(form)
        self.buttons = {}
        for role, (name, _) in ROLES.items():
            b = W.QPushButton()
            b.setAccessibleName(name)
            b.setAutoDefault(False)
            b.clicked.connect(lambda checked=False, r=role: self.pick(r))
            self.buttons[role] = b
            form.addRow(name, b)
        self.count = ui.label("", "muted")
        box.addWidget(self.count)
        line = W.QHBoxLayout()
        box.addLayout(line)
        for words, fn in (("Use in all widgets", lambda: self.follow(None)), ("Use in selected", lambda: self.follow("main")), ("Selected, second color", lambda: self.follow("second")), ("Stop for selected", self.stop)):
            b = W.QPushButton(words)
            b.setAutoDefault(False)
            b.clicked.connect(lambda checked=False, f=fn: f())
            line.addWidget(b)
        close = W.QPushButton("Done")
        close.clicked.connect(self.accept)
        box.addWidget(close, 0, C.Qt.AlignmentFlag.AlignRight)
        self.fill()

    def chosen(self):
        return [w for w in self.editor.selected() if not w.get("locked")]

    def fill(self):
        doc = self.editor.doc
        colors = doc.get("colors", {})
        for role, b in self.buttons.items():
            color = colors.get(role)
            b.setEnabled(color is not None)
            b.setText(color or "Not used yet")
            swatch = G.QPixmap(32, 14)
            swatch.fill(G.QColor(color or ui.PANEL))
            b.setIcon(G.QIcon(swatch))
        n = sum("uses" in w for w in doc["widgets"])
        self.count.setText(f"{n} of {len(doc['widgets'])} widgets follow these colors.")

    def changed(self):
        self.editor.repaint_all()
        self.fill()

    def follow(self, role):
        found = self.chosen() if role else [w for w in self.editor.doc["widgets"] if not w.get("locked")]
        if found:
            follow(self.editor.doc, found, role)
            self.changed()

    def stop(self):
        stop(self.chosen())
        self.changed()

    def pick(self, role):
        color = W.QColorDialog.getColor(G.QColor(self.editor.doc["colors"][role]), self)
        if color.isValid():
            recolor(self.editor.doc, role, color.name())
            self.changed()

    def done(self, result):
        super().done(result)
        self.editor.record(self.before)
