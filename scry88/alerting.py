"""Windows for alerts: the rule editor with its preview, and the history."""

from datetime import datetime

from . import alerts, ui
from .alerts import unit
from .qt import C, G, W

KINDS = {
    "above": "A reading is too high",
    "below": "A reading is too low",
    "missing": "A sensor stops giving readings",
    "offline": "The network connection is lost",
    "closed": "An app is no longer running",
}
LEVELS = {"info": "Information (blue)", "warning": "Warning (amber)", "critical": "Critical (red)"}
HOW = {
    "cleared": "cleared by itself",
    "dismissed": "dismissed",
    "no reading": "ended, no more readings",
    "stopped": "the display stopped or the alert was changed",
}
BASE = dict(when="above", level="warning", after=10, show=10, pause=300, hold=False)


def starters(names):
    """Examples to begin from. Limits differ between computers."""
    def first(*tests):
        return next((k for t in tests for k in names if t(k)), None)

    gpu = first(lambda k: k.startswith("gpu") and k.endswith(".temperature"))
    heat = first(
        lambda k: k.startswith(("hw.k10temp.", "hw.coretemp.", "hw.zenpower.")) and ".temp" in k,
        lambda k: k.startswith("hw.") and ".temp" in k,
    )
    found = []
    if gpu:
        found.append(("Graphics card is hot", BASE | dict(name="Graphics card is hot", source=gpu, at=85, clear=80)))
    if heat:
        found.append(("Processor is hot", BASE | dict(name="Processor is hot", source=heat, at=95, clear=88)))
    found += [
        ("Processor stays busy", BASE | dict(name="Processor is busy", source="cpu", at=95, clear=80, after=60, level="info")),
        ("Memory is nearly full", BASE | dict(name="Memory is nearly full", source="memory", at=90, clear=85)),
        ("Drive is nearly full", BASE | dict(name="Drive is nearly full", source="disk", at=90, clear=88, pause=3600)),
        ("Network is lost", BASE | dict(name="Network is lost", when="offline")),
        ("An app closed", BASE | dict(name="App closed", when="closed", app="", after=3, show=30, pause=0)),
    ]
    if gpu:
        found.append(("Sensor is missing", BASE | dict(name="Sensor is missing", when="missing", source=gpu)))
    return found


def span(seconds):
    if seconds and seconds % 3600 == 0:
        n, word = seconds // 3600, "hour"
    elif seconds and seconds % 60 == 0:
        n, word = seconds // 60, "minute"
    else:
        n, word = seconds, "second"
    return f"{n} {word}{'' if n == 1 else 's'}"


def number(value):
    return f"{value:g}"


def sentence(rule, names):
    """The rule in words, for the list and the editor."""
    kind = rule["when"]
    if "source" in rule:
        what = names.get(rule["source"], rule["source"] + " (not on this computer)")
    wait = f" for {span(rule['after'])}" if rule["after"] else ""
    if kind == "above":
        return f"{what} is above {number(rule['at'])}{unit(rule['source'])}{wait}"
    if kind == "below":
        return f"{what} is below {number(rule['at'])}{unit(rule['source'])}{wait}"
    if kind == "missing":
        return f"{what} gives no reading{wait}"
    if kind == "offline":
        return f"There is no network connection{wait}"
    return f"{rule['app'] or 'The app'} was running and has stopped{wait}"


class Timeline(W.QWidget):
    """An invented reading and when the real rule would show its alert."""

    def __init__(self):
        super().__init__()
        self.rule, self.rows = None, []
        self.setMinimumHeight(ui.px(130))
        self.setAccessibleName("Preview of this alert over time")

    def show_rule(self, rule):
        self.rule, self.rows = rule, alerts.simulate(rule)
        spans = sum(b[2] and not a[2] for a, b in zip(self.rows, self.rows[1:]))
        self.setAccessibleDescription(
            f"In an example lasting {span(round(self.rows[-1][0]))}, the alert appears {spans} times."
        )
        self.update()

    def paintEvent(self, event):
        if not self.rows:
            return
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(C.Qt.PenStyle.NoPen)
        p.setBrush(G.QColor(ui.BACK))
        p.drawRoundedRect(C.QRectF(0, 0, w, h), 8, 8)
        color = G.QColor(alerts.COLORS[self.rule["level"]])
        end = self.rows[-1][0]
        left, right = 10, w - 10
        x = lambda t: left + (right - left) * t / end  # noqa: E731
        strip = h - ui.px(24)
        shade = G.QColor(color)
        shade.setAlpha(50)
        start = None
        for t, _, on in [*self.rows, (end, None, False)]:
            if on and start is None:
                start = t
            elif not on and start is not None:
                box = C.QRectF(x(start), 6, max(2, x(t) - x(start)), strip - 6)
                p.fillRect(box, shade)
                p.fillRect(C.QRectF(box.x(), strip, box.width(), 6), color)
                start = None
        limits = "at" in self.rule
        if limits:
            values = [v for _, v, _ in self.rows] + [self.rule["at"], self.rule["clear"]]
            low, high = min(values), max(values)
            pad = (high - low) * 0.12 or 1
            y = lambda v: strip - 6 - (strip - 14) * (v - low + pad) / (high - low + 2 * pad)  # noqa: E731
            font = p.font()
            font.setPixelSize(ui.px(11))
            p.setFont(font)
            for key, words in (("at", "Starts"), ("clear", "Ends")):
                line = G.QPen(color if key == "at" else G.QColor(ui.MUTED), 1, C.Qt.PenStyle.DashLine)
                p.setPen(line)
                level = y(self.rule[key])
                p.drawLine(C.QPointF(left, level), C.QPointF(right, level))
                above = (key == "at") == (self.rule["at"] >= self.rule["clear"])
                p.drawText(
                    C.QPointF(left + 4, level - 4 if above else level + ui.px(13)),
                    f"{words} at {number(self.rule[key])}{unit(self.rule['source'])}",
                )
        else:
            y = lambda v: strip * (0.3 if v else 0.8)  # noqa: E731
        path = G.QPainterPath()
        for i, (t, v, _) in enumerate(self.rows):
            point = C.QPointF(x(t), y(v))
            path.lineTo(point) if i else path.moveTo(point)
        p.setPen(G.QPen(G.QColor(ui.INK), 2))
        p.setBrush(C.Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class Editor(W.QDialog):
    def __init__(self, parent, names, rule=None):
        super().__init__(parent)
        self.names = names
        self.setWindowTitle("Edit alert" if rule else "Add alert")
        self.resize(ui.px(620), ui.px(560))
        box = W.QVBoxLayout(self)
        box.setSpacing(10)
        form = W.QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(8)
        self.form = form
        box.addLayout(form)

        def add(title, field):
            field.setAccessibleName(title)
            form.addRow(title, field)
            return field

        if not rule:
            self.start = add("Start from", W.QComboBox())
            self.examples = starters(names)
            self.start.addItems([title for title, _ in self.examples])
            self.start.activated.connect(lambda i: self.fill(self.examples[i][1]))
        self.name = add("Name on the panel", W.QLineEdit())
        self.name.setMaxLength(40)
        self.kind = add("Alert me when", W.QComboBox())
        for key, title in KINDS.items():
            self.kind.addItem(title, key)
        self.source = add("Sensor", W.QComboBox())
        for key, title in names.items():
            if alerts.watchable(key):
                self.source.addItem(title, key)
        self.app = add("App", ui.app_field(alerts.programs(own=True) or ()))
        self.at = add("Starts at", ui.level_field())
        self.clear = add("Ends at", ui.level_field())
        self.after = add("For at least", self.seconds(0, 3600))
        self.show_for = add("Stay on screen at least", self.seconds(1, 3600))
        self.pause = add("Wait before repeating", self.seconds(0, 86400))
        self.level = add("Importance", W.QComboBox())
        for key, title in LEVELS.items():
            self.level.addItem(title, key)
        self.hold = W.QCheckBox("Keep it on screen until I dismiss it")
        form.addRow("", self.hold)
        self.words = ui.label("", "hint")
        self.words.setTextFormat(C.Qt.TextFormat.PlainText)
        self.words.setWordWrap(True)
        box.addWidget(self.words)
        self.timeline = Timeline()
        box.addWidget(self.timeline, 1)
        box.addWidget(ui.label("Example with a made-up reading. Colored areas show when the alert is on the panel.", "hint"))
        line = W.QHBoxLayout()
        box.addLayout(line)
        line.addStretch()
        cancel = W.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        line.addWidget(cancel)
        self.done_button = W.QPushButton("Save alert" if rule else "Add alert")
        self.done_button.setObjectName("primary")
        self.done_button.setDefault(True)
        self.done_button.clicked.connect(self.accept)
        line.addWidget(self.done_button)
        self.filling = False
        for signal in (
            self.name.textChanged, self.kind.currentIndexChanged, self.source.currentIndexChanged,
            self.app.currentTextChanged, self.at.valueChanged, self.clear.valueChanged,
            self.after.valueChanged, self.show_for.valueChanged, self.pause.valueChanged,
            self.level.currentIndexChanged, self.hold.toggled,
        ):
            signal.connect(lambda *_: self.refresh())
        self.fill(rule or self.examples[0][1])

    def seconds(self, low, high):
        field = W.QSpinBox()
        field.setRange(low, high)
        field.setSuffix(" seconds")
        return field

    def fill(self, rule):
        self.filling = True
        self.name.setText(rule["name"])
        self.kind.setCurrentIndex(self.kind.findData(rule["when"]))
        source = rule.get("source")
        if source and self.source.findData(source) < 0:
            self.source.addItem(source + " (not on this computer)", source)
        if source:
            self.source.setCurrentIndex(self.source.findData(source))
        self.app.setEditText(rule.get("app", ""))
        self.at.setValue(rule.get("at", 90))
        self.clear.setValue(rule.get("clear", 80))
        self.after.setValue(rule["after"])
        self.show_for.setValue(rule["show"])
        self.pause.setValue(rule["pause"])
        self.level.setCurrentIndex(self.level.findData(rule["level"]))
        self.hold.setChecked(rule["hold"])
        self.filling = False
        self.refresh()

    def rule(self):
        kind = self.kind.currentData()
        r = dict(
            name=self.name.text().strip(), when=kind, level=self.level.currentData(),
            after=self.after.value(), show=self.show_for.value(), pause=self.pause.value(),
            hold=self.hold.isChecked(),
        )
        wanted = alerts.EXTRA[kind]
        if "source" in wanted:
            r["source"] = self.source.currentData()
        if "at" in wanted:
            for key, field in (("at", self.at), ("clear", self.clear)):
                value = round(field.value(), 1)
                r[key] = int(value) if value == int(value) else value
        if "app" in wanted:
            r["app"] = self.app.currentText().strip()
        return r

    def refresh(self):
        if self.filling:
            return
        kind = self.kind.currentData()
        wanted = alerts.EXTRA[kind]
        for field, key in ((self.source, "source"), (self.app, "app"), (self.at, "at"), (self.clear, "clear")):
            self.form.setRowVisible(field, key in wanted)
        suffix = unit(self.source.currentData() or "")
        for field in (self.at, self.clear):
            field.setSuffix(suffix)
        self.after.setMinimum(5 if kind == "missing" else 0)
        rule = self.rule()
        try:
            alerts.validate([rule])
            problem = ""
        except ValueError as exc:
            problem = str(exc)
            if "at" in rule and "safe side" in problem:
                problem = (
                    "Ends at must not be higher than Starts at." if kind == "above"
                    else "Ends at must not be lower than Starts at."
                )
            elif not rule["name"]:
                problem = "Give this alert a name."
        self.words.setText(problem or f"Shows when: {sentence(rule, self.names)}.")
        self.done_button.setEnabled(not problem)
        if not problem:
            self.timeline.show_rule(rule)


class History(W.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Alert history")
        self.resize(ui.px(560), ui.px(380))
        box = W.QVBoxLayout(self)
        box.addWidget(ui.label(f"The last {alerts.KEPT} alerts on your panel, newest first. Kept only on this computer.", "hint"))
        self.list = W.QListWidget()
        self.list.setAccessibleName("Past alerts")
        box.addWidget(self.list, 1)
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.wipe = W.QPushButton("Clear history")
        self.wipe.clicked.connect(self.forget)
        line.addWidget(self.wipe)
        line.addStretch()
        close = W.QPushButton("Close")
        close.clicked.connect(self.accept)
        line.addWidget(close)
        self.load()

    def load(self):
        self.list.clear()
        rows = alerts.history()
        for r in reversed(rows):
            when = datetime.fromtimestamp(r["began"]).strftime("%d %B, %H:%M")
            if r["ended"] is None:
                end = "still on"
            else:
                end = f"{HOW[r['how']]} after {span(max(0, int(r['ended'] - r['began'])))}"
            self.list.addItem(f"{when}   {r['name']}   ·   {end}")
        if not rows:
            self.list.addItem("No alerts yet.")
        self.wipe.setEnabled(bool(rows))

    def forget(self):
        alerts.history_file().unlink(missing_ok=True)
        self.load()
