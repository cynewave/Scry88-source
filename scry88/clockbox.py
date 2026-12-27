"""Edit the private clock locally, without changing what's visible on lock."""

from datetime import datetime

from . import clockface, fontbox, privacy, render, units
from .qt import C, G, W, pixmap


class ClockOptions(W.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Customize privacy clock")
        self.data = clockface.load()
        box = W.QVBoxLayout(self)
        self.preview = W.QLabel()
        self.preview.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(460, 220)
        self.preview.setAccessibleName("Clock preview")
        box.addWidget(self.preview)
        form = W.QFormLayout()
        box.addLayout(form)
        self.mode = W.QComboBox()
        self.mode.addItems(clockface.NAMES)
        self.mode.setCurrentText(self.data["mode"])
        form.addRow("Style", self.mode)
        self.orientation = W.QComboBox()
        self.orientation.addItems(["Portrait · center detail", "Landscape"])
        form.addRow("Preview", self.orientation)
        self.font_button = W.QPushButton()
        self.font_button.clicked.connect(self.choose_font)
        form.addRow("System font", self.font_button)
        self.colors = {}
        for key, label in (("accent", "Date and dial"), ("digits", "Time")):
            button = W.QPushButton()
            self.colors[key] = button
            button.clicked.connect(lambda _, k=key: self.color(k))
            form.addRow(label, button)
        self.sliders = {}
        for key, label, low in (("scale", "Size", 50), ("dim", "Background dimming", 0)):
            field = W.QSpinBox()
            field.setRange(low, 100)
            field.setSuffix("%")
            field.setValue(self.data[key])
            field.valueChanged.connect(self.draw)
            self.sliders[key] = field
            form.addRow(label, field)
        box.addWidget(W.QLabel("Uses the built-in background here. See Privacy preview for wallpaper."))
        buttons = W.QDialogButtonBox.StandardButton
        bar = W.QDialogButtonBox(buttons.Save | buttons.Cancel | buttons.Reset)
        bar.accepted.connect(self.accept)
        bar.rejected.connect(self.reject)
        bar.button(buttons.Reset).clicked.connect(self.reset)
        box.addWidget(bar)
        self.hours = units.load()["clock"]
        self.mode.currentIndexChanged.connect(self.draw)
        self.orientation.currentIndexChanged.connect(self.draw)
        self.draw()

    def reset(self):
        self.data = dict(clockface.DEFAULT)
        for key, field in self.sliders.items():
            field.setValue(clockface.DEFAULT[key])
        self.mode.setCurrentIndex(0)
        self.draw()

    def choose_font(self):
        box = fontbox.Picker(self, self.data["face"])
        box.setWindowTitle("Privacy clock font")
        if box.exec():
            self.data["face"] = box.choice
            self.draw()

    def color(self, key):
        color = W.QColorDialog.getColor(G.QColor(self.data[key]), self)
        if color.isValid():
            self.data[key] = color.name()
            self.draw()

    def draw(self, *_):
        mode = self.mode.currentText()
        if mode != self.data["mode"]:
            if self.data["accent"] in ("#7fdcd2", "#e9bd78"):
                self.data["accent"] = "#e9bd78" if mode == "Luxury watch" else "#7fdcd2"
            self.data["mode"] = mode
        self.font_button.setEnabled(mode == "Custom font")
        self.font_button.setText(fontbox.caption(self.data["face"]) if self.data["face"] else "Choose font…")
        for key, field in self.sliders.items():
            self.data[key] = field.value()
        for key, button in self.colors.items():
            button.setText(self.data[key])
            sample = G.QPixmap(32, 16)
            sample.fill(G.QColor(self.data[key]))
            button.setIcon(G.QIcon(sample))
        wide = self.orientation.currentIndex()
        w = privacy.layout(90 if wide else 0)["widgets"][0]
        w.settings = self.data
        now = datetime.now()
        image = render.tile(w, dict(time=units.clock(now, self.hours), date=now.strftime("%a %d %b")))
        if not wide:
            reach = 384 if mode in ("Analog", "Luxury watch") else 144
            image = image.crop((0, 960-reach, 480, 960+reach))
        self.preview.setPixmap(pixmap(image).scaled(self.preview.size(), C.Qt.AspectRatioMode.KeepAspectRatio,
                                                    C.Qt.TransformationMode.SmoothTransformation))

    def accept(self):
        try:
            clockface.save(self.data)
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Clock settings", str(exc))
            return
        super().accept()
