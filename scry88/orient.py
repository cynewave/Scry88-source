"""Turn a dashboard between landscape and portrait.

The long side is cut into blocks between widgets. Blocks that sit side by side in
landscape are stacked in portrait. A 480 px block is square, so its widgets keep
their exact size. Layouts that cannot be cut cleanly are packed in reading order."""

from copy import deepcopy
from math import inf, log

NAMES = {
    90: "Landscape",
    270: "Landscape, upside down",
    0: "Portrait",
    180: "Portrait, upside down",
}
LONG, CROSS = 1920, 480
LIMIT = log(4.2)  # Largest accepted change in a widget's proportions
SMALLEST = 64
GAP = 12


def landscape(rotation):
    return rotation % 180 == 90


def turn(doc, rotation):
    """A copy for this mounting angle. Only positions and sizes ever change."""
    new = deepcopy(doc)
    new["rotation"] = rotation
    if landscape(rotation) == landscape(doc["rotation"]):
        return new
    wide = landscape(doc["rotation"])
    full, spare, main = [], [], []
    for w in new["widgets"]:
        along, across = span(w, wide)
        if min((along[1] - along[0]) / LONG, (across[1] - across[0]) / CROSS) > 0.95:
            full.append(w)
        else:
            (spare if w.get("hidden") else main).append(w)
    size = (CROSS, LONG) if wide else (LONG, CROSS)
    for w in full:
        w["width"], w["height"] = w["height"], w["width"]
        w["x"], w["y"] = w["y"], w["x"]
    blocks = cut(main, wide)
    if blocks:
        for block in blocks:
            move(main, wide, *block)
    else:
        pack(main, wide)
    for w in spare:
        for (p, d), old, limit in zip((("x", "width"), ("y", "height")), size[::-1], size):
            middle = (w[p] + w[d] / 2) / old
            w[d] = min(w[d], limit)
            w[p] = round(middle * limit - w[d] / 2)
    for w, old in zip(new["widgets"], doc["widgets"]):
        inside(w, size)
        if "other" in w:
            # Arranged by hand before, so that counts.
            put(w, w["other"])
            w["other"] = box(old)
    return new


CROP = {"zoom": 100, "pan_x": 5000, "pan_y": 5000}


def box(w):
    """What belongs to one orientation: place, size and a clip's framing."""
    style = w.get("style", {})
    return {k: w[k] for k in ("x", "y", "width", "height")} | {k: style[k] for k in CROP if style.get(k, CROP[k]) != CROP[k]}


def put(w, box):
    w.update({k: box[k] for k in ("x", "y", "width", "height")})
    for k in CROP:
        if k in box:
            w["style"][k] = box[k]
        elif "style" in w:
            w["style"].pop(k, None)


def pair(doc, rotation):
    """Turn, and keep this orientation as it is for the way back.

    Return the dashboard and the widgets that were not arranged for this side before."""
    crossing = landscape(rotation) != landscape(doc["rotation"])
    new = turn(doc, rotation)
    fresh = []
    if crossing:
        for w, old in zip(new["widgets"], doc["widgets"]):
            if "other" not in old:
                w["other"] = box(old)
                fresh.append(w)
    return new, fresh


def forget(doc):
    """Arrange the other orientation anew next time."""
    doc.pop("other", None)
    for w in doc["widgets"]:
        w.pop("other", None)


def span(w, wide):
    """Extent along the long side, then across it."""
    x, y = (w["x"], w["x"] + w["width"]), (w["y"], w["y"] + w["height"])
    return (x, y) if wide else (y, x)


def cut(widgets, wide):
    """Blocks as (start, end, swap) that change widget shapes least, or None."""
    spans = sorted(span(w, wide)[0] for w in widgets)
    marks, end = {0, LONG}, 0
    for start, stop in [*spans, (LONG, LONG)]:
        if start >= end:
            if end and start < LONG:
                # Round positions survive turning back.
                middle = (start + end) // 2
                tidy = round(middle / 20) * 20
                marks.add(tidy if end <= tidy <= start else middle)
            marks.update(m for m in range(0, LONG, CROSS // 2) if end <= m <= start)
        end = max(end, stop)
    marks = sorted(marks)
    best = {0: (0, None)}
    for i, stop in enumerate(marks[1:], 1):
        choices = []
        for start in marks[:i]:
            if start in best:
                price, swap = cost(widgets, wide, start, stop)
                if price < inf:
                    choices.append((best[start][0] + price, (start, stop, swap)))
        if choices:
            best[stop] = min(choices)
    blocks, at = [], LONG
    while at and at in best:
        blocks.append(best[at][1])
        at = blocks[-1][0]
    return None if at else blocks[::-1]


def cost(widgets, wide, start, stop):
    """How much this block bends its widgets, stretched or with its axes swapped."""
    length = stop - start
    shape = 2 * abs(log(CROSS / length))
    stretch = swap = 0
    for w in widgets:
        (a, b), (c, d) = span(w, wide)
        if not start <= a < stop:
            continue
        along, across = b - a, d - c
        short = min(along * CROSS / length, across * length / CROSS)
        stretch += (
            along * across * shape**2 if shape < LIMIT and short >= SMALLEST else inf
        )
        turned = 2 * abs(log(along / across))
        swap += along * across * turned**2 if turned < LIMIT else inf
    # Square blocks win a tie. They keep the original spacing.
    return min(stretch, swap) + length * shape**2, swap < stretch


def move(widgets, wide, start, stop, swap):
    length = stop - start
    for w in widgets:
        if w.get("_moved") or not start <= span(w, wide)[0][0] < stop:
            continue
        along, across = span(w, wide)
        if swap:
            place(w, wide, along, across)
        else:
            place(
                w,
                wide,
                [start + round(v * length / CROSS) for v in across],
                [round((v - start) * CROSS / length) for v in along],
            )
        w["_moved"] = True
    if stop == LONG:
        for w in widgets:
            w.pop("_moved", None)


def place(w, wide, along, across):
    """Store new extents for the other orientation."""
    ratio = w["width"] / w["height"]
    for (p, d), (a, b) in zip(
        (("x", "width"), ("y", "height")), (across, along) if wide else (along, across)
    ):
        w[p], w[d] = a, b - a
    if w.get("lock_ratio"):
        width = min(w["width"], round(w["height"] * ratio))
        height = min(w["height"], round(width / ratio))
        w["x"] += (w["width"] - width) // 2
        w["y"] += (w["height"] - height) // 2
        w["width"], w["height"] = width, height


def inside(w, size):
    for (p, d), limit in zip((("x", "width"), ("y", "height")), size):
        w[d] = max(SMALLEST, min(limit, w[d]))
        w[p] = max(0, min(limit - w[d], w[p]))


def clusters(widgets):
    """Overlapping or grouped widgets stay together."""
    found = []
    for w in widgets:
        joined = [w]
        apart = []
        for group in found:
            if any(touch(w, other) for other in group):
                joined = group + joined
            else:
                apart.append(group)
        found = [*apart, joined]
    return found


def touch(a, b):
    return ("group" in a and a["group"] == b.get("group")) or (
        a["x"] < b["x"] + b["width"]
        and b["x"] < a["x"] + a["width"]
        and a["y"] < b["y"] + b["height"]
        and b["y"] < a["y"] + a["height"]
    )


def pack(widgets, wide):
    """Rows in portrait, columns in landscape, shrunk until everything fits."""
    # The long side now runs along the old short side.
    along, across = (("y", "height"), ("x", "width"))[:: 1 if wide else -1]
    units = []
    for group in clusters(widgets):
        low = [min(w[p] for w in group) for p, _ in (along, across)]
        high = [max(w[p] + w[d] for w in group) for p, d in (along, across)]
        units.append((group, low, [high[0] - low[0], high[1] - low[1]]))
    units.sort(key=lambda u: (u[1][1], u[1][0]))
    room = CROSS - GAP
    scale = 1
    while True:
        lines, used = [], GAP // 2
        for group, low, (length, breadth) in units:
            free = len(group) == 1 and not group[0].get("lock_ratio")
            fit = min(scale, room / breadth)
            size = (length * (scale if free else fit), breadth * fit)
            if not lines or lines[-1][1] + GAP + size[1] > room:
                lines.append([[], -GAP, 0])
            line = lines[-1]
            line[0].append((group, low, (length, breadth), size, line[1] + GAP))
            line[1] += GAP + size[1]
            line[2] = max(line[2], size[0])
        if sum(line[2] + GAP for line in lines) <= LONG or scale < 0.1:
            break
        scale *= 0.96
    for items, breadth, length in lines:
        for group, low, old, size, offset in items:
            base = (used, (CROSS - breadth) / 2 + offset)
            for w in group:
                for axis, (p, d) in enumerate((along, across)):
                    k = size[axis] / old[axis]
                    first = base[axis] + (w[p] - low[axis]) * k
                    w[d] = round(w[d] * k)
                    w[p] = round(first)
        used += length + GAP
