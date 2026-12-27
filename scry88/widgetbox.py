"""Windows for widget files: matching a sensor, viewing one as text, and colors by value."""

from . import health, ui, widgetfile
from .qt import C, G, W


class Match(W.QDialog):
    """Ask which local sensor to use for one this computer does not have."""

    def __init__(self, parent, spec, names, usual):
        super().__init__(parent)
        self.setWindowTitle("Choose a sensor")
        box = W.QVBoxLayout(self)
        wanted = widgetfile.WORDS.get(spec["sensor"], spec["sensor"])
        words = ui.label("")
        words.setTextFormat(C.Qt.TextFormat.PlainText)
        words.setWordWrap(True)
        words.setText(f"“{spec['name']}” shows {wanted}, which was not found on this computer. Choose what to show instead. The design stays the same.")
        box.addWidget(words)
        self.choice = W.QComboBox()
        self.choice.setAccessibleName("Sensor")
        self.choice.addItem("Decide later, show a dash", usual)
        likely = health.suggest(usual, names)
        for key in dict.fromkeys((*likely, *names)):
            if key != "text":
                self.choice.addItem(f"{names[key]}  /  {key}", key)
        self.choice.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setMinimumContentsLength(36)
        box.addWidget(self.choice)
        self.always = W.QCheckBox(f"Always use this for {wanted}")
        self.always.setVisible(spec["sensor"] in widgetfile.LOGICAL)
        self.always.setEnabled(False)
        self.choice.currentIndexChanged.connect(lambda i: self.always.setEnabled(i > 0))
        box.addWidget(self.always)
        line = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok | W.QDialogButtonBox.StandardButton.Cancel)
        line.accepted.connect(self.accept)
        line.rejected.connect(self.reject)
        box.addWidget(line)


def adopt(parent, spec, names):
    """The widget for this computer, or None if the user stopped."""
    source, here = widgetfile.resolve(spec["sensor"], names)
    if not here:
        ask = Match(parent, spec, names, source)
        try:
            if not ask.exec():
                return None
            source = ask.choice.currentData()
            if ask.always.isEnabled() and ask.always.isChecked():
                widgetfile.remember(spec["sensor"], source)
        finally:
            ask.deleteLater()
        if spec["display"]["type"] in ("radial", "bar", "graph") and widgetfile.styles.wordy(source):
            spec = {**spec, "display": {**spec["display"], "type": "number"}}
    return widgetfile.build(spec, source)


class Text(W.QDialog):
    """The widget as text, for reading, copying and careful changes."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle("Widget as text")
        self.resize(ui.px(560), ui.px(560))
        self.spec = None
        box = W.QVBoxLayout(self)
        self.edit = W.QPlainTextEdit(text)
        self.edit.setAccessibleName("Widget as text")
        self.edit.setFont(G.QFontDatabase.systemFont(G.QFontDatabase.SystemFont.FixedFont))
        self.edit.setTabChangesFocus(True)
        box.addWidget(self.edit, 1)
        self.said = ui.label("", "hint")
        self.said.setTextFormat(C.Qt.TextFormat.PlainText)
        self.said.setWordWrap(True)
        box.addWidget(self.said)
        line = W.QDialogButtonBox()
        self.use = line.addButton("Use this", W.QDialogButtonBox.ButtonRole.AcceptRole)
        line.addButton("Close", W.QDialogButtonBox.ButtonRole.RejectRole)
        line.accepted.connect(self.accept)
        line.rejected.connect(self.reject)
        box.addWidget(line)
        self.edit.textChanged.connect(self.check)
        self.check()

    def check(self):
        try:
            self.spec = widgetfile.parse(self.edit.toPlainText())
            self.said.setText("Everything checks out.")
        except ValueError as exc:
            self.spec = None
            row = self.line(getattr(exc, "field", ""))
            self.said.setText((f"Line {row}. " if row else "") + str(exc))
        self.use.setEnabled(self.spec is not None)

    def line(self, field):
        """The line an entry is on, counting from 1."""
        key = field.rpartition(".")[2].partition(" ")[0]
        rows = self.edit.toPlainText().splitlines()
        return next((i for i, row in enumerate(rows, 1) if key and row.strip().lstrip("- ").startswith(key + ":")), 0)


class Bands(W.QWidget):
    """Colors by value, lowest first."""

    def __init__(self, text, changed):
        super().__init__()
        self.changed = changed
        self.rows = []
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.box = W.QVBoxLayout()
        box.addLayout(self.box)
        self.more = W.QPushButton("Add color")
        self.more.setAutoDefault(False)
        self.more.clicked.connect(self.next)
        box.addWidget(self.more, 0, C.Qt.AlignmentFlag.AlignLeft)
        for at, color in widgetfile.styles.bands(text):
            self.add(at, color)

    def add(self, at, color):
        frame = W.QWidget()
        line = W.QHBoxLayout(frame)
        line.setContentsMargins(0, 0, 0, 0)
        value = W.QDoubleSpinBox()
        value.setRange(-widgetfile.styles.WIDEST, widgetfile.styles.WIDEST)
        value.setDecimals(3 if round(at, 1) != at else 1 if at != int(at) else 0)
        value.setValue(at)
        value.setPrefix("Above  ")
        value.setKeyboardTracking(False)
        value.setAccessibleName("Above")
        value.valueChanged.connect(lambda *_: self.changed())
        line.addWidget(value, 1)
        button = W.QPushButton(color)
        button.setAccessibleName("Color")
        button.setAutoDefault(False)
        self.paint(button, color)
        line.addWidget(button, 1)
        drop = W.QPushButton("Remove")
        drop.setAutoDefault(False)
        line.addWidget(drop)
        row = (frame, value, button)
        button.clicked.connect(lambda: self.pick(button))
        drop.clicked.connect(lambda: self.drop(row))
        self.rows.append(row)
        self.box.addWidget(frame)
        self.more.setEnabled(len(self.rows) < widgetfile.styles.BANDS)

    @staticmethod
    def paint(button, color):
        button.setText(color)
        swatch = G.QPixmap(32, 14)
        swatch.fill(G.QColor(color))
        button.setIcon(G.QIcon(swatch))

    def pick(self, button):
        color = W.QColorDialog.getColor(G.QColor(button.text()), self)
        if color.isValid():
            self.paint(button, color.name())
            self.changed()

    def next(self):
        last = self.rows[-1][1].value() if self.rows else 65
        colors = ("#ffaa00", "#ff3333")
        self.add(last + 10, colors[min(len(self.rows), 1)])
        self.changed()

    def drop(self, row):
        self.rows.remove(row)
        row[0].setParent(None)
        row[0].deleteLater()
        self.more.setEnabled(True)
        self.changed()

    def text(self):
        return widgetfile.styles.write_bands((v.value(), b.text()) for _, v, b in self.rows)
