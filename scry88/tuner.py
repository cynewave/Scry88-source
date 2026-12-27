"""Choices for single widgets: the player, the sound output to follow, and when a countdown ends."""

from datetime import datetime, timedelta

from . import clocks, levels, playing, ui
from .qt import C, G, Signal, W


class Live(W.QComboBox):
    """A list that is read again each time it opens."""

    def __init__(self, changed):
        super().__init__()
        self.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(15)
        self.activated.connect(lambda _: changed(self.currentData()))

    def showPopup(self):
        self.fill(self.currentData(), self.rows())
        super().showPopup()

    def fill(self, value, rows):
        rows = [*rows]
        if value not in [v for _, v in rows]:
            rows.append((self.absent(value), value))
        if [(self.itemText(i), self.itemData(i)) for i in range(self.count())] != rows:
            self.clear()
            for text, data in rows:
                self.addItem(text, data)
        self.setCurrentIndex(self.findData(value))


class Player(Live):
    def __init__(self, changed):
        super().__init__(changed)
        self.setAccessibleName("Player")
        self.setToolTip("Any player shows the one that started last.")

    def rows(self):
        return [("Any player", ""), *((n.replace("_", " ").title(), n) for n in playing.names())]

    def absent(self, value):
        return f"{value.replace('_', ' ').title()} (not open)"

    def show_choice(self, value):
        known = [(self.itemText(i), self.itemData(i)) for i in range(self.count())]
        self.fill(value or "", known if self.findData(value or "") >= 0 else [("Any player", "")])


class Output(Live):
    """Saved for this computer at once, because outputs have different names elsewhere."""

    def __init__(self, changed=lambda: None):
        super().__init__(self.save)
        self.after = changed
        self.setAccessibleName("Sound output")
        self.setToolTip("Applies to every sound levels widget on this computer. A microphone is never used.")

    def rows(self):
        return [
            ("None", ""),
            ("Default output", levels.DEFAULT),
            *((text, name) for name, text in levels.outputs()),
        ]

    def absent(self, value):
        return "Output not connected"

    def showEvent(self, event):
        super().showEvent(event)
        self.fill(levels.load(), self.rows())

    def save(self, value):
        try:
            levels.save(value or "")
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Sound output", str(exc))
            self.fill(levels.load(), self.rows())
        self.after()


METERS = (("Frequency bars", "spectrum"), ("Level meter", "vu"))


def later(now, **step):
    """Whole minutes from now, rounded up."""
    return (now + timedelta(**step, seconds=59)).replace(second=0, microsecond=0)


SOON = (
    ("In 30 minutes", lambda now: later(now, minutes=30)),
    ("In 1 hour", lambda now: later(now, hours=1)),
    ("Midnight tonight", lambda now: (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)),
    ("In 1 week", lambda now: later(now, days=7)),
    ("New Year", lambda now: datetime(now.year + 1, 1, 1)),
)


class Until(W.QWidget):
    """When a countdown ends. Says each change at once, so nothing waits for Enter."""

    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        self.source = ""
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        line = W.QHBoxLayout()
        line.setSpacing(6)
        box.addLayout(line)
        locale = C.QLocale()
        self.date, self.time = W.QDateEdit(), W.QTimeEdit()
        words = locale.dateFormat(C.QLocale.FormatType.ShortFormat)
        self.date.setDisplayFormat(words if "yyyy" in words else words.replace("yy", "yyyy"))
        self.date.setCalendarPopup(True)
        self.date.setDateRange(C.QDate(2000, 1, 1), C.QDate(9999, 12, 31))
        self.date.setAccessibleName("Countdown date")
        pages = self.date.calendarWidget()
        for name, text in (("qt_calendar_prevmonth", "‹"), ("qt_calendar_nextmonth", "›")):
            if arrow := pages.findChild(W.QToolButton, name):
                # Its own arrows are black. A style sheet cannot color them.
                arrow.setIcon(G.QIcon())
                arrow.setText(text)
        plain = G.QTextCharFormat()
        plain.setForeground(G.QColor(ui.INK))
        for day in (C.Qt.DayOfWeek.Saturday, C.Qt.DayOfWeek.Sunday):
            pages.setWeekdayTextFormat(day, plain)
        self.date.setToolTip("Type a date, or use the arrow for a calendar")
        self.time.setDisplayFormat(locale.timeFormat(C.QLocale.FormatType.ShortFormat))
        self.time.setAccessibleName("Countdown time")
        line.addWidget(self.date, 3)
        line.addWidget(self.time, 2)
        self.quick = W.QPushButton("Quick choices")
        self.quick.setObjectName("menu")
        self.quick.setAutoDefault(False)
        menu = W.QMenu(self.quick)
        for title, when in SOON:
            menu.addAction(title).triggered.connect(lambda _=False, when=when: self.choose(when(datetime.now())))
        self.quick.setMenu(menu)
        box.addWidget(self.quick)
        self.note = ui.label("", "hint")
        box.addWidget(self.note)
        self.date.dateChanged.connect(self.touched)
        self.time.timeChanged.connect(self.touched)

    def fill(self, when):
        for field in (self.date, self.time):
            field.blockSignals(True)
        self.date.setDate(C.QDate(when.year, when.month, when.day))
        self.time.setTime(C.QTime(when.hour, when.minute))
        for field in (self.date, self.time):
            field.blockSignals(False)

    def choose(self, when):
        self.fill(when)
        self.touched()

    def show_source(self, source):
        # Filling in the same moment again would move the cursor of someone who is typing.
        if source != self.source:
            self.source = source
            self.fill(clocks.moment(source))
        self.describe()

    def touched(self, *_):
        day, at = self.date.date(), self.time.time()
        source = f"until.{day.year():04}{day.month():02}{day.day():02}T{at.hour():02}{at.minute():02}"
        if source != self.source:
            self.source = source
            self.describe()
            self.chosen.emit(source)

    def describe(self):
        rest = clocks.reading(self.source, None, datetime.now().astimezone())
        self.note.setText("This moment has passed. Choose a later one." if rest == clocks.OVER else f"{rest} from now")
