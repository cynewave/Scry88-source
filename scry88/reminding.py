"""Window for stopwatches, timers, Pomodoro and reminders."""

from datetime import datetime

from . import clocks, ui
from .qt import C, W

CHOICES = {"stopwatch": "Stopwatch", "timer": "Timer", "pomodoro": "Pomodoro"}
WHEN = (("Every day", clocks.DAYS), ("Monday to Friday", clocks.DAYS[:5]), ("Weekend", clocks.DAYS[5:]), ("Once, on", None))


class Timers(W.QDialog):
    def __init__(self, parent=None, source="timer.1"):
        super().__init__(parent)
        self.setWindowTitle("Timers and reminders")
        self.resize(ui.px(560), ui.px(560))
        box = W.QVBoxLayout(self)

        frame, body = ui.card("Timers")
        box.addWidget(frame)
        line = W.QHBoxLayout()
        body.addLayout(line)
        self.which = W.QComboBox()
        self.which.setAccessibleName("Timer")
        for key in clocks.RUNNING:
            self.which.addItem(clocks.title(key).replace(" · ", " "), key)
        self.which.setCurrentIndex(max(0, self.which.findData(source)))
        self.which.currentIndexChanged.connect(self.show_timer)
        line.addWidget(self.which, 1)
        self.shown = ui.label("", "section")
        self.shown.setMinimumWidth(ui.px(130))
        line.addWidget(self.shown)
        self.go = W.QPushButton("Start")
        self.go.setAutoDefault(False)
        self.go.clicked.connect(self.toggle)
        line.addWidget(self.go)
        again = W.QPushButton("Reset")
        again.setAutoDefault(False)
        again.clicked.connect(lambda: self.act("reset"))
        line.addWidget(again)
        self.lengths = W.QWidget()
        line = W.QHBoxLayout(self.lengths)
        line.setContentsMargins(0, 0, 0, 0)
        self.length, self.rest = W.QSpinBox(), W.QSpinBox()
        self.length_words, self.rest_words = ui.label("Length"), ui.label("Break")
        for words, field, key in ((self.length_words, self.length, "length"), (self.rest_words, self.rest, "rest")):
            field.setRange(1, 1440)
            field.setSuffix(" min")
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda n, k=key: self.act({k: n * 60}))
            line.addWidget(words)
            line.addWidget(field)
        self.length.setAccessibleName("Length")
        self.rest.setAccessibleName("Break length")
        line.addStretch()
        body.addWidget(self.lengths)
        body.addWidget(ui.label("Timers keep counting while this window is closed and while the computer sleeps. They make no sound.", "hint"))

        frame, body = ui.card("Reminders")
        box.addWidget(frame, 1)
        self.list = W.QListWidget()
        self.list.setAccessibleName("Reminders")
        self.list.currentRowChanged.connect(lambda row: self.drop.setEnabled(row >= 0))
        body.addWidget(self.list, 1)
        line = W.QHBoxLayout()
        body.addLayout(line)
        self.text = W.QLineEdit()
        self.text.setMaxLength(80)
        self.text.setPlaceholderText("What to remember")
        self.text.setAccessibleName("What to remember")
        self.text.returnPressed.connect(self.add)
        line.addWidget(self.text, 1)
        self.at = W.QTimeEdit(C.QTime.currentTime().addSecs(3600))
        self.at.setAccessibleName("Time")
        line.addWidget(self.at)
        line = W.QHBoxLayout()
        body.addLayout(line)
        self.when = W.QComboBox()
        self.when.setAccessibleName("When")
        for words, _ in WHEN:
            self.when.addItem(words)
        line.addWidget(self.when)
        self.date = W.QDateEdit(C.QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setAccessibleName("Date")
        line.addWidget(self.date)
        self.when.currentIndexChanged.connect(lambda i: self.date.setVisible(WHEN[i][1] is None))
        self.date.hide()
        line.addStretch()
        add = W.QPushButton("Add")
        add.setAutoDefault(False)
        add.clicked.connect(self.add)
        line.addWidget(add)
        self.drop = W.QPushButton("Remove")
        self.drop.setAutoDefault(False)
        self.drop.setEnabled(False)
        self.drop.clicked.connect(self.remove)
        line.addWidget(self.drop)

        close = W.QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        box.addWidget(close, 0, C.Qt.AlignmentFlag.AlignRight)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        self.show_timer()
        self.show_reminders()

    def attempt(self, fn):
        try:
            return fn()
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Timers and reminders", str(exc))

    def source(self):
        return self.which.currentData()

    def state(self):
        return clocks.load()["timers"].get(self.source()) or clocks.fresh(self.source())

    def act(self, what):
        self.attempt(lambda: clocks.control(self.source(), what))
        self.tick()

    def toggle(self):
        self.act("pause" if self.state()["began"] is not None else "start")

    def show_timer(self, *_):
        kind = self.source().partition(".")[0]
        t = self.state()
        for field, key in ((self.length, "length"), (self.rest, "rest")):
            field.blockSignals(True)
            field.setValue(max(1, t[key] // 60))
            field.blockSignals(False)
        self.lengths.setVisible(kind != "stopwatch")
        self.length_words.setText("Focus" if kind == "pomodoro" else "Length")
        for field in (self.rest_words, self.rest):
            field.setVisible(kind == "pomodoro")
        self.tick()

    def tick(self):
        data = clocks.load()
        self.shown.setText(clocks.reading(self.source(), data, datetime.now().astimezone()))
        t = self.state()
        self.go.setText("Pause" if t["began"] is not None else "Continue" if t["kept"] else "Start")

    def show_reminders(self):
        self.list.clear()
        self.rows = clocks.load()["reminders"]
        for r in self.rows:
            days = next((words for words, d in WHEN if d == r["days"]), " ".join(r["days"]))
            over = r["date"] and clocks.due(r, datetime.now()) is None
            self.list.addItem(f"{r['at']}  {r['text']}  ·  {r['date'] or days}{' (past)' if over else ''}")
        self.drop.setEnabled(self.list.currentRow() >= 0)

    def add(self):
        text = " ".join("".join(c for c in self.text.text() if c.isprintable()).split())
        days = WHEN[self.when.currentIndex()][1]
        if not text:
            self.text.setFocus()
            return
        row = {
            "text": text, "at": self.at.time().toString("HH:mm"), "days": list(days or ()),
            "date": "" if days else self.date.date().toString("yyyy-MM-dd"),
        }

        def save():
            data = clocks.load()
            if len(data["reminders"]) >= clocks.LIMIT:
                raise ValueError(f"You already have {clocks.LIMIT} reminders. Remove one first.")
            data["reminders"].append(row)
            clocks.save(data)
            self.text.clear()

        self.attempt(save)
        self.show_reminders()

    def remove(self):
        row = self.list.currentRow()

        def save():
            data = clocks.load()
            if 0 <= row < len(self.rows) and self.rows[row] in data["reminders"]:
                data["reminders"].remove(self.rows[row])
                clocks.save(data)

        self.attempt(save)
        self.show_reminders()
