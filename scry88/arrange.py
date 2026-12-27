"""Selection geometry in logical display pixels."""

from math import ceil

from .qt import C, G, W

AXES = (("x", "width"), ("y", "height"))


def extent(items, axis):
    p, d = AXES[axis]
    start = min(w[p] for w in items)
    return start, max(w[p] + w[d] for w in items) - start


def units(items):
    # Keep groups rigid when arranging them alongside other objects.
    result = {}
    for i, w in enumerate(items):
        result.setdefault(w.get("group", -1 - i), []).append(w)
    return list(result.values()) if len(result) > 1 else [[w] for w in items]


def arrange(items, axis, mode):
    p, d = AXES[axis]
    parts = units(items)
    parts.sort(key=lambda part: extent(part, axis)[0])
    start, length = extent(items, axis)
    if mode == "space":
        if len(parts) < 3:
            return
        free = length - sum(extent(part, axis)[1] for part in parts)
        if free < 0:
            raise ValueError("Spread the selection farther apart to fit equal gaps.")
    used = 0
    for i, part in enumerate(parts):
        pos, size = extent(part, axis)
        if mode == "space":
            target = start + used + round(i * free / (len(parts) - 1))
            used += size
        else:
            target = start + round((length - size) * mode)
        for w in part:
            w[p] += target - pos


def spread(items, axis, gap, limit):
    """Put the same gap between neighbours, starting from the first."""
    p, _ = AXES[axis]
    parts = sorted(units(items), key=lambda part: extent(part, axis)[0])
    total = sum(extent(part, axis)[1] for part in parts) + gap * (len(parts) - 1)
    if total > limit:
        raise ValueError(f"These widgets need {total} px with that gap, and the display has {limit}.")
    at = min(extent(items, axis)[0], limit - total)
    for part in parts:
        start, length = extent(part, axis)
        for w in part:
            w[p] += at - start
        at += length + gap


def resized(items, size, corner, offset, proportional=False):
    """Map both edges from the press snapshot to avoid cumulative rounding."""
    result = [{} for w in items]
    proportional = proportional or any(w.get("lock_ratio") for w in items)
    if proportional:
        ratios = []
        lower = 0
        upper = float("inf")
        for a, (p, d) in enumerate(AXES):
            low, span = extent(items, a)
            ratios.append(1 + (-1 if corner[a] else 1) * offset[a] / span)
            lower = max(lower, ceil(64 * span / min(w[d] for w in items)) / span)
            upper = min(upper, (low + span if corner[a] else size[a] - low) / span)
        ratio = max(lower, min(upper, max(ratios, key=lambda r: abs(r - 1))))
    for a, (p, d) in enumerate(AXES):
        low, span = extent(items, a)
        high = low + span
        minimum = ceil(64 * span / min(w[d] for w in items))
        length = max(
            minimum,
            min(
                high if corner[a] else size[a] - low,
                span + (-1 if corner[a] else 1) * offset[a],
            ),
        )
        if proportional:
            length = round(span * ratio)
        start = high - length if corner[a] else low
        for out, w in zip(result, items):
            left = (w[p] - low) * length // span
            right = (w[p] + w[d] - low) * length // span
            out[p] = start + left
            out[d] = right - left
    return result


class Grip(W.QGraphicsRectItem):
    def __init__(self, editor, corner):
        super().__init__()
        self.editor = editor
        self.corner = corner
        self.setBrush(G.QColor("#ffbd63"))
        self.setPen(G.QPen(C.Qt.PenStyle.NoPen))
        self.setZValue(10)
        self.setCursor(
            C.Qt.CursorShape.SizeFDiagCursor
            if corner[0] == corner[1]
            else C.Qt.CursorShape.SizeBDiagCursor
        )
        self.setAcceptedMouseButtons(C.Qt.MouseButton.LeftButton)
        self.setToolTip("Drag to resize the selection. Hold Shift to keep proportions.")
        self.hide()

    def mousePressEvent(self, event):
        self.before = self.editor.snapshot()
        self.rows = sorted(self.editor.rows)
        self.anchor = event.scenePos()
        self.editor.show_grid(True)
        event.accept()

    def mouseMoveEvent(self, event):
        e = self.editor
        if sorted(e.rows) != self.rows or not e.movable():
            return
        delta = event.scenePos() - self.anchor
        items = [self.before[0]["widgets"][i] for i in self.rows]
        boxes = resized(
            items,
            e.size_px,
            self.corner,
            e.stretch(items, self.corner, delta, event),
            bool(event.modifiers() & C.Qt.KeyboardModifier.ShiftModifier),
        )
        for i, box in zip(self.rows, boxes):
            t = e.tiles[i]
            t.prepareGeometryChange()
            t.widget.update(box)
            t.cache = t.key = None
            t.setPos(box["x"], box["y"])
            t.update()
        e.update_grips()

    def mouseReleaseEvent(self, event):
        self.editor.show_grid()
        self.editor.record(self.before)
        self.before = None


def menu(editor):
    menu = W.QMenu(editor)
    editor.arrange_actions = []
    from . import looks
    for name in ("Duplicate", "Copy widgets", "Paste widgets"):
        menu.addAction(editor.actions_by_name[name])
    menu.addSeparator()
    panel = menu.addMenu("Align selection to display")
    menu.addSeparator()
    for axis, names in enumerate(
        [
            ("Left", "Horizontal center", "Right", "Horizontal gaps"),
            ("Top", "Vertical center", "Bottom", "Vertical gaps"),
        ]
    ):
        if axis:
            menu.addSeparator()
        for mode, name in zip((0, 0.5, 1, "space"), names):
            label = ("Distribute " if mode == "space" else "Align ") + name.lower()
            if mode != "space":
                align = panel.addAction(label)
                align.triggered.connect(
                    lambda checked=False, a=axis, m=mode: editor.align_display(a, m)
                )
                editor.arrange_actions.append((align, 1))
            action = menu.addAction(label)
            action.triggered.connect(
                lambda checked=False, a=axis, m=mode: editor.arrange(a, m)
            )
            editor.arrange_actions.append((action, 3 if mode == "space" else 2))
    menu.addSeparator()

    def add(name, fn, least, shortcut=None):
        action = menu.addAction(name)
        if shortcut:
            action.setShortcut(shortcut)
            editor.addAction(action)
        action.triggered.connect(lambda checked=False: fn())
        editor.arrange_actions.append((action, least))
        return action

    add("Set gaps…", editor.set_gaps, 2)
    add("Same width", lambda: editor.same_size("width"), 2)
    add("Same height", lambda: editor.same_size("height"), 2)
    add("Same padding", editor.same_padding, 2)
    add("Keep sizes the same", editor.link_sizes, 2)
    add("Let sizes differ again", editor.unlink_sizes, 1)
    menu.addSeparator()
    add("Copy style", editor.copy_style, 1, "Ctrl+Alt+C")
    editor.paste_action = add("Paste style", editor.paste_style, 1, "Ctrl+Alt+V")
    for command, least in (("Save", 1), ("Apply", 1), ("Delete", 0)):
        add(command + " widget style…", lambda op=command: looks.manage(editor, op), least)
    add("Dashboard colors…", editor.dashboard_colors, 0)
    return menu
