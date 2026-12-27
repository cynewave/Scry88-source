"""Editing conditions: for one widget, and for rules that switch dashboards."""

from . import alerts, conditions, context, lock, ui
from .alerts import unit
from .qt import C, Signal, W

KINDS = {
    "playing": "Music or video is playing",
    "running": "An app is running",
    "above": "A reading is high",
    "below": "A reading is low",
    "missing": "A sensor gives no reading",
    "idle": "The computer is not being used",
    "locked": "The screen is locked",
    "between": "It is a certain time",
    "alert": "An alert is showing",
}


def idle_known():
    """Whether this desktop reports idle time at all."""
    bus = None
    try:
        bus = lock.connect(False)
        return context.idle(bus) is not None
    except Exception:
        return False
    finally:
        if bus is not None:
            bus.close()


class Days(W.QWidget):
    """One button for each weekday, at least one of them on."""

    changed = Signal()

    def __init__(self, days):
        super().__init__()
        line = W.QHBoxLayout(self)
        line.setContentsMargins(2, 0, 2, 0)
        line.setSpacing(2)
        self.buttons = {}
        for i, day in enumerate(conditions.DAYS, 1):
            b = self.buttons[day] = W.QToolButton()
            b.setObjectName("day")
            b.setCheckable(True)
            b.setChecked(day in days)
            b.setText(C.QLocale().dayName(i, C.QLocale.FormatType.ShortFormat) or day)
            b.setAccessibleName(C.QLocale().dayName(i) or day)
            b.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _, b=b: self.clicked(b))
            line.addWidget(b)

    def clicked(self, button):
        if not self.value():
            button.setChecked(True)
        self.changed.emit()

    def choose(self, days):
        for day, b in self.buttons.items():
            b.setChecked(day in days)

    def value(self):
        return [day for day, b in self.buttons.items() if b.isChecked()]


class Fields:
    """Rows for one condition, added to a form the caller owns."""

    def __init__(self, form, names, changed):
        self.form, self.names, self.changed = form, names, changed
        self.filling = True
        self.idle_checked = None

        def add(title, field):
            field.setAccessibleName(title)
            form.addRow(title, field)
            return field

        self.kind = add("Condition", W.QComboBox())
        for key, title in KINDS.items():
            self.kind.addItem(title, key)
        self.source = add("Watch sensor", W.QComboBox())
        self.source.setSizeAdjustPolicy(
            W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.source.setMinimumContentsLength(15)
        for key, title in names.items():
            if conditions.watchable(key):
                self.source.addItem(title, key)
        self.app = add("App", ui.app_field(alerts.programs(own=True) or ()))
        self.at = add("Starts at", ui.level_field())
        self.clear = add("Ends at", ui.level_field())
        self.minutes = add("Not used for", W.QSpinBox())
        self.minutes.setRange(1, 1440)
        self.minutes.setSuffix(" minutes")
        self.start = add("From", W.QTimeEdit())
        self.end = add("Until", W.QTimeEdit())
        for field in (self.start, self.end):
            field.setDisplayFormat("HH:mm")
        self.days = add("Days", Days(conditions.DAYS))
        self.rows = {
            "source": self.source, "app": self.app, "at": self.at, "clear": self.clear,
            "minutes": self.minutes, "start": self.start, "end": self.end, "days": self.days,
        }
        for signal in (
            self.kind.currentIndexChanged, self.source.currentIndexChanged,
            self.app.currentTextChanged, self.at.valueChanged, self.clear.valueChanged,
            self.minutes.valueChanged, self.start.timeChanged, self.end.timeChanged,
            self.days.changed,
        ):
            signal.connect(self.touched)
        self.fill({"when": "playing"})

    def touched(self, *_):
        if not self.filling:
            self.changed()

    def fill(self, c):
        self.filling = True
        self.kind.setCurrentIndex(self.kind.findData(c["when"]))
        source = c.get("source")
        if source and self.source.findData(source) < 0:
            self.source.addItem(source + " (not on this computer)", source)
        if source:
            self.source.setCurrentIndex(self.source.findData(source))
        self.app.setEditText(c.get("app", ""))
        self.at.setValue(c.get("at", 50))
        self.clear.setValue(c.get("clear", 40 if c["when"] != "below" else 60))
        self.minutes.setValue(c.get("minutes", 10))
        self.start.setTime(C.QTime.fromString(c.get("start", "22:00"), "HH:mm"))
        self.end.setTime(C.QTime.fromString(c.get("end", "07:00"), "HH:mm"))
        self.days.choose(c.get("days", conditions.DAYS))
        self.filling = False

    def read(self, invert=False):
        kind = self.kind.currentData()
        c = {"when": kind}
        wanted = conditions.FIELDS[kind]
        if "source" in wanted:
            c["source"] = self.source.currentData()
        if "app" in wanted:
            c["app"] = self.app.currentText().strip()
        for key in ("at", "clear"):
            if key in wanted:
                value = round(self.rows[key].value(), 1)
                c[key] = int(value) if value == int(value) else value
        if "minutes" in wanted:
            c["minutes"] = self.minutes.value()
        if "days" in wanted:
            c["start"] = self.start.time().toString("HH:mm")
            c["end"] = self.end.time().toString("HH:mm")
            c["days"] = self.days.value()
        if invert:
            c["invert"] = True
        return c

    def show_rows(self, on=True):
        wanted = conditions.FIELDS[self.kind.currentData()] if on else ()
        self.form.setRowVisible(self.kind, on)
        for key, field in self.rows.items():
            self.form.setRowVisible(field, key in wanted)
        suffix = unit(self.source.currentData() or "")
        for field in (self.at, self.clear):
            field.setSuffix(suffix)

    def problem(self, c):
        """What to fix, in words, or an empty string."""
        try:
            conditions.validate(c)
            return ""
        except ValueError as exc:
            text = str(exc)
        if "safe side" in text:
            return (
                "Ends at must not be higher than Starts at."
                if c["when"] == "above"
                else "Ends at must not be lower than Starts at."
            )
        return text

    def note(self, c):
        if c["when"] == "idle":
            if self.idle_checked is None:
                self.idle_checked = idle_known()
            if not self.idle_checked:
                return " Your desktop does not report this, so it will not work here."
        if c["when"] == "running":
            return " Only the app's name is checked."
        return ""


class Rule(W.QDialog):
    """Show one dashboard while something is true."""

    def __init__(self, parent, names, files, rule=None):
        super().__init__(parent)
        self.names = names
        self.setWindowTitle("Edit switching rule" if rule else "Add switching rule")
        self.resize(ui.px(560), ui.px(420))
        box = W.QVBoxLayout(self)
        form = W.QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(8)
        self.form = form
        box.addLayout(form)
        self.layout_name = W.QComboBox()
        self.layout_name.setAccessibleName("Show dashboard")
        self.layout_name.addItems(files)
        if rule and rule["layout"] not in files:
            self.layout_name.addItem(rule["layout"])
        form.addRow("Show dashboard", self.layout_name)
        self.way = W.QComboBox()
        self.way.setAccessibleName("Show it")
        self.way.addItem("While this is true", False)
        self.way.addItem("While this is not true", True)
        form.addRow("Show it", self.way)
        self.fields = Fields(form, names, self.refresh)
        self.stay = W.QSpinBox()
        self.stay.setRange(5, 3600)
        self.stay.setSuffix(" seconds")
        self.stay.setAccessibleName("Keep it for at least")
        self.stay.setToolTip("Stops the panel from jumping back and forth")
        form.addRow("Keep it for at least", self.stay)
        self.words = ui.label("", "hint")
        self.words.setTextFormat(C.Qt.TextFormat.PlainText)
        self.words.setWordWrap(True)
        box.addWidget(self.words)
        box.addStretch()
        line = W.QHBoxLayout()
        box.addLayout(line)
        line.addStretch()
        cancel = W.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        line.addWidget(cancel)
        self.done_button = W.QPushButton("Save rule" if rule else "Add rule")
        self.done_button.setObjectName("primary")
        self.done_button.setDefault(True)
        self.done_button.clicked.connect(self.accept)
        line.addWidget(self.done_button)
        self.stay.setValue(rule["stay"] if rule else 15)
        if rule:
            self.layout_name.setCurrentText(rule["layout"])
            self.way.setCurrentIndex(int(rule["while"].get("invert", False)))
            self.fields.fill(rule["while"])
        self.way.currentIndexChanged.connect(self.refresh)
        self.layout_name.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def rule(self):
        return {
            "layout": self.layout_name.currentText(),
            "while": self.fields.read(self.way.currentData()),
            "stay": self.stay.value(),
        }

    def refresh(self, *_):
        self.fields.show_rows()
        c = self.rule()["while"]
        problem = self.fields.problem(c)
        self.words.setText(
            problem
            or f"Shows {self.layout_name.currentText()} while {context.words(c, self.names)}."
            + self.fields.note(c)
        )
        self.done_button.setEnabled(not problem)
