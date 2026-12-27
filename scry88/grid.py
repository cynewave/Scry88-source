"""Free, guided and grid placement on the design canvas."""

import json

from . import arrange, devices
from .qt import C, G, W

MODES = {
    "free": ("Free", "Widgets go exactly where you drop them."),
    "guides": ("Guides", "Snap to the panel center and widget edges or centers. Hold Alt to move freely."),
    "grid": ("Grid", "Widgets move and resize in even grid steps."),
}
STEPS = (8, 10, 16, 20, 24, 30, 40, 48, 60, 80, 96, 120, 160, 240)
GAPS = (0, 2, 4, 6, 8, 10, 12, 16, 20, 24, 32, 40)
DEFAULTS = {"mode": "guides", "step": 60, "gap": 12}
MINIMUM = 64
REACH = 8


def path():
    return devices.config() / "scry88/canvas.json"


def load():
    try:
        with path().open("rb") as f:
            data = json.loads(f.read(1024))
        if data["mode"] in MODES and data["step"] in STEPS and data["gap"] in GAPS:
            return {key: data[key] for key in DEFAULTS}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(DEFAULTS)


def move(pos, length, limit, step, gap):
    """Nearest position that puts either edge on the grid, inside the display."""
    inset = gap // 2
    spots = []
    for line in range(0, limit + 1, step):
        spots += [line + inset, line - inset - length]
    spots = [p for p in spots if 0 <= p <= limit - length]
    return min(spots, key=lambda p: abs(p - pos), default=pos)


def advance(pos, length, limit, step, gap, direction):
    """Next grid position in one direction, or the current one at the end."""
    spots = [
        p
        for p in range(gap // 2, limit - length + 1, step)
        if (p - pos) * direction > 0
    ]
    return min(spots, key=lambda p: abs(p - pos), default=pos)


def edge(value, fixed, limit, step, gap, start):
    """Nearest line for a dragged edge, keeping the minimum size."""
    inset = gap // 2
    spots = [line + (inset if start else -inset) for line in range(0, limit + 1, step)]
    spots = [
        p
        for p in spots
        if 0 <= p <= limit and (fixed - p if start else p - fixed) >= MINIMUM
    ]
    return min(spots, key=lambda p: abs(p - value), default=value)


def fit(w, size, step, gap):
    """Fit one widget to whole cells. Neighbours that did not overlap stay apart."""
    box = {}
    for axis, (p, d) in enumerate(arrange.AXES):
        limit = size[axis]
        if w.get("lock_ratio"):
            box[p], box[d] = move(w[p], w[d], limit, step, gap), w[d]
            continue
        first = int(w[p] / step + 0.5)
        last = max(first, int((w[p] + w[d]) / step + 0.5))
        while (last - first) * step - gap < MINIMUM:
            if last * step < limit:
                last += 1
            else:
                first -= 1
        box[p] = first * step + gap // 2
        box[d] = (last - first) * step - gap
    return box


def rhythm(axis, box, others):
    """Positions where the gaps to neighbours are equal, as (position, gap, segments).

    box is (start, length, low, high): the last two are its extent across the axis.
    others are (start, end, low, high). Only what lies beside the box counts."""
    start, length, low, high = box
    rows = sorted(o for o in others if o[2] < high and o[3] > low)
    middle = start + length / 2
    before = [o for o in rows if (o[0] + o[1]) / 2 < middle]
    after = [o for o in rows if (o[0] + o[1]) / 2 >= middle]
    found = []
    if before and after:
        a, b = max(before, key=lambda o: o[1]), min(after)
        room = b[0] - a[1] - length
        if room >= 2:
            pos = a[1] + room // 2
            found.append((pos, room // 2, ((a[1], pos), (pos + length, b[0]))))
    if len(before) > 1:
        a = max(before, key=lambda o: o[1])
        far = [o for o in before if o[1] <= a[0]]
        if far:
            z = max(far, key=lambda o: o[1])
            gap = a[0] - z[1]
            if gap:
                found.append((a[1] + gap, gap, ((z[1], a[0]), (a[1], a[1] + gap))))
    if len(after) > 1:
        b = min(after)
        far = [o for o in after if o[0] >= b[1]]
        if far:
            z = min(far)
            gap = z[0] - b[1]
            if gap:
                found.append((b[0] - gap - length, gap, ((b[0] - gap, b[0]), (b[1], z[0]))))
    return found


def overlaps(widgets):
    return sum(
        a["x"] < b["x"] + b["width"]
        and b["x"] < a["x"] + a["width"]
        and a["y"] < b["y"] + b["height"]
        and b["y"] < a["y"] + a["height"]
        for i, a in enumerate(widgets)
        for b in widgets[i + 1 :]
    )


class Lines(W.QGraphicsItem):
    """Grid drawn above the wallpaper, and above widgets while one is moving."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setAcceptedMouseButtons(C.Qt.MouseButton.NoButton)

    def boundingRect(self):
        return C.QRectF(0, 0, *self.editor.size_px)

    def paint(self, painter, option, widget=None):
        step = self.editor.canvas["step"]
        width, height = self.editor.size_px
        for color, every in (("#30ffffff", 1), ("#6053ead6", 4)):
            pen = G.QPen(G.QColor(color), 1)
            pen.setCosmetic(True)
            painter.setPen(pen)
            for x in range(0, width + 1, step * every):
                painter.drawLine(x, 0, x, height)
            for y in range(0, height + 1, step * every):
                painter.drawLine(0, y, width, y)


class Bar(W.QToolBar):
    """Placement choices, always visible above the canvas."""

    def __init__(self, editor):
        super().__init__("Placement")
        self.editor = editor
        self.setMovable(False)
        group = G.QActionGroup(self)
        self.modes = {}
        for i, (mode, (name, tip)) in enumerate(MODES.items()):
            action = self.addAction(name)
            action.setCheckable(True)
            action.setShortcut(f"Ctrl+{i + 1}")
            action.setToolTip(f"{tip} (Ctrl+{i + 1})")
            action.setChecked(editor.canvas["mode"] == mode)
            action.triggered.connect(lambda checked=False, m=mode: self.choose(mode=m))
            group.addAction(action)
            button = self.widgetForAction(action)
            button.setAccessibleName(f"{name} movement")
            button.setFocusPolicy(C.Qt.FocusPolicy.TabFocus)
            self.modes[mode] = action
        self.options = [self.addSeparator()]
        for key, label, choices in (("step", "Grid size", STEPS), ("gap", "Gap", GAPS)):
            self.options.append(self.addWidget(W.QLabel(f"  {label}  ")))
            box = W.QComboBox()
            box.setAccessibleName(label)
            for n in choices:
                box.addItem(f"{n} px", n)
            box.setCurrentIndex(choices.index(editor.canvas[key]))
            box.currentIndexChanged.connect(
                lambda _, k=key, b=box: self.choose(**{k: b.currentData()})
            )
            self.options.append(self.addWidget(box))
            setattr(self, key, box)
        self.tidy = self.addAction("Fit to grid")
        self.tidy.setToolTip(
            "Line up and resize the selected widgets to the grid. "
            "With one or none selected, fits every unlocked widget."
        )
        self.tidy.triggered.connect(editor.fit_to_grid)
        self.options.append(self.tidy)
        self.show_options()

    def show_options(self):
        for action in self.options:
            action.setVisible(self.editor.canvas["mode"] == "grid")

    def choose(self, **changes):
        self.editor.canvas.update(changes)
        self.show_options()
        self.editor.show_grid()
        self.editor.hint()
        try:
            devices.save(path(), json.dumps(self.editor.canvas))
        except OSError as exc:
            self.editor.statusBar().showMessage(f"Could not save this choice. {exc}")
