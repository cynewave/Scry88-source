"""What the panel will show over the next day, and why. Built from the schedule alone."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from . import conditions, context, privacy, ui
from .qt import C, G, W

SPAN = 24 * 60  # Minutes
ROTATION = ""


@dataclass(frozen=True)
class Slot:
    """From start until end, as real moments. page is "" while the rotation runs."""

    start: datetime
    end: datetime
    page: str
    # "schedule", "rule" or "" for the rotation
    reason: str
    # None leaves the brightness as it is
    level: int


def decide(plan, wall, ceiling=100):
    """What the schedule wants at a local time: page, reason and brightness.

    Rules about the time of day are certain. All others depend on what happens."""
    minute = wall.weekday() * 1440 + wall.hour * 60 + wall.minute
    page, reason = ROTATION, ""
    for start, end, name in plan.spans:
        if start <= minute < end:
            page, reason = name, "schedule"
            break
    for rule in plan.plan.get("switch", []):
        c = rule["while"]
        if c["when"] != "between":
            continue
        if conditions.inside(c, wall) != c.get("invert", False):
            page, reason = rule["layout"], "rule"
            break
    level = plan.level(wall)
    # A limit never turns the screen on.
    return page, reason, min(level, ceiling) if level else level


def day(plan, start, ceiling=100, minutes=SPAN):
    """Slots for the time after start, an aware moment.

    It walks through real time, so a day with a clock change has its 23 or 25 hours
    where they belong: a skipped hour does not appear and a repeated one appears twice."""
    start = start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    zone = None
    out = []
    for i in range(minutes):
        at = start + timedelta(minutes=i)
        local = at.astimezone(zone)
        page, reason, level = decide(plan, local.replace(tzinfo=None), ceiling)
        if out and (out[-1].page, out[-1].reason, out[-1].level) == (page, reason, level):
            continue
        if out:
            out[-1] = replace(out[-1], end=local)
        out.append(Slot(local, local, page, reason, level))
    if out:
        out[-1] = replace(out[-1], end=(start + timedelta(minutes=minutes)).astimezone(zone))
    return out


def maybe(plan):
    """Switching rules that can win at any time, in words and in their order."""
    return [
        (r["layout"], context.words(r["while"]))
        for r in plan.plan.get("switch", [])
        if r["while"]["when"] != "between"
    ]


def name(page):
    return page.rpartition(".")[0] if page else "Rotation"


def words(slot):
    if slot.level == 0:
        return "Screen off"
    light = "" if slot.level is None else f", {slot.level}% brightness"
    why = {"schedule": "set time", "rule": "switching rule"}.get(slot.reason, "")
    return name(slot.page) + light + (f" ({why})" if why else "")


class Bar(W.QWidget):
    """The day as colored blocks. The list beside it says the same in words."""

    COLORS = (ui.TEAL, ui.BLUE, ui.VIOLET, "#ff7d9c", "#b6ff3c", ui.AMBER)

    def __init__(self):
        super().__init__()
        self.slots, self.at = [], 0
        self.setMinimumHeight(ui.px(46))

    def paintEvent(self, event):
        if not self.slots:
            return
        p = G.QPainter(self)
        first, last = self.slots[0].start, self.slots[-1].end
        whole = (last - first).total_seconds() or 1
        pages = list(dict.fromkeys(s.page for s in self.slots))
        for s in self.slots:
            a = (s.start - first).total_seconds() / whole * self.width()
            b = (s.end - first).total_seconds() / whole * self.width()
            color = G.QColor(self.COLORS[pages.index(s.page) % len(self.COLORS)])
            color.setAlphaF(0.12 if s.level == 0 else 0.3 + 0.7 * (100 if s.level is None else s.level) / 100)
            p.fillRect(C.QRectF(a, 0, max(1, b - a - 1), self.height()), color)
        p.setPen(G.QPen(G.QColor("#ffffff"), 2))
        x = self.at / max(1, whole / 60) * self.width()
        p.drawLine(C.QPointF(x, 0), C.QPointF(x, self.height()))
        p.end()


class Outlook(W.QDialog):
    def __init__(self, parent, plan, now=None):
        super().__init__(parent)
        self.setWindowTitle("Next 24 hours")
        self.resize(ui.px(680), ui.px(520))
        self.plan = plan
        self.start = (now or datetime.now()).astimezone().replace(second=0, microsecond=0)
        box = W.QVBoxLayout(self)
        line = W.QHBoxLayout()
        box.addLayout(line)
        line.addWidget(ui.label("Starting"))
        self.date = W.QDateTimeEdit(C.QDateTime(self.start.replace(tzinfo=None)))
        self.date.setCalendarPopup(True)
        self.date.setAccessibleName("Starting")
        self.date.setKeyboardTracking(False)
        self.date.dateTimeChanged.connect(self.moved)
        line.addWidget(self.date)
        line.addStretch()
        self.bar = Bar()
        box.addWidget(self.bar)
        self.slider = W.QSlider(C.Qt.Orientation.Horizontal)
        self.slider.setRange(0, SPAN - 1)
        self.slider.setPageStep(60)
        self.slider.setAccessibleName("Time to look at")
        self.slider.valueChanged.connect(self.explain)
        box.addWidget(self.slider)
        self.said = ui.label("", "section")
        self.said.setTextFormat(C.Qt.TextFormat.PlainText)
        self.said.setWordWrap(True)
        box.addWidget(self.said)
        self.list = W.QListWidget()
        self.list.setAccessibleName("Changes in this time")
        self.list.currentRowChanged.connect(self.jump)
        box.addWidget(self.list, 1)
        rules = maybe(plan)
        self.note = ui.label("", "hint")
        self.note.setTextFormat(C.Qt.TextFormat.PlainText)
        self.note.setText(
            (
                "These rules can take over at any time, the first one first:\n"
                + "\n".join(f"•  {name(page)} while {text}" for page, text in rules) + "\n"
                if rules
                else ""
            )
            + "Critical alerts, privacy, a sleeping desktop and dashboards you show by hand also go ahead of this."
        )
        box.addWidget(self.note)
        close = W.QPushButton("Close")
        close.clicked.connect(self.accept)
        box.addWidget(close, 0, C.Qt.AlignmentFlag.AlignRight)
        self.fill()

    def moved(self, when):
        found = when.toPyDateTime() if hasattr(when, "toPyDateTime") else when.toPython()
        self.start = found.astimezone()
        self.fill()

    def fill(self):
        self.slots = day(self.plan, self.start, privacy.load()["ceiling"])
        self.bar.slots = self.slots
        self.list.blockSignals(True)
        self.list.clear()
        for s in self.slots:
            self.list.addItem(f"{s.start:%a %H:%M} – {s.end:%H:%M}   {words(s)}")
        self.list.blockSignals(False)
        self.explain(self.slider.value())

    def jump(self, row):
        if 0 <= row < len(self.slots):
            self.slider.setValue(round((self.slots[row].start - self.start).total_seconds() / 60))

    def explain(self, minutes):
        at = (self.start.astimezone(timezone.utc) + timedelta(minutes=minutes)).astimezone()
        slot = next((s for s in reversed(self.slots) if s.start <= at), self.slots[0])
        self.said.setText(f"{at:%a %d %b, %H:%M}: {words(slot)}")
        self.bar.at = minutes
        self.bar.update()
