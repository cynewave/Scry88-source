"""Choose a locally installed face, previewed with the panel renderer."""

from PIL import Image, ImageDraw

from . import typefaces
from .qt import C, W, pixmap


def caption(choice, mono=False):
    if not choice:
        return "Monospace" if mono else "Use widget look"
    family, style = choice["family"], choice["style"]
    names = typefaces.options(family, mono)
    if not names:
        return family + (" → Mono" if mono else " → Sans")
    if style not in names:
        return family + " → " + typefaces.preferred(names)
    return family + " · " + style


class Picker(W.QDialog):
    def __init__(self, parent, choice=None, *, mono=False, dashboard=False, default=None):
        super().__init__(parent)
        self.setWindowTitle("Dashboard font" if dashboard else "Widget font")
        self.resize(470, 540)
        self.mono = mono
        self.choice = choice
        box = W.QVBoxLayout(self)
        note = W.QLabel(
            "Applies to all text without a widget override. Terminals require a monospace font."
            if dashboard else "Only fixed-width fonts are listed so terminal columns stay aligned."
            if mono else "Choose a font for this widget, or use the dashboard default."
        )
        note.setWordWrap(True)
        box.addWidget(note)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Search font families…")
        self.search.setAccessibleName("Search font families")
        box.addWidget(self.search)
        self.list = W.QListWidget()
        self.list.setAccessibleName("Font families")
        box.addWidget(self.list, 1)
        self.faces = W.QComboBox()
        self.faces.setAccessibleName("Weight and style")
        self.faces.setMaxVisibleItems(10)
        form = W.QFormLayout()
        form.addRow("Weight and style", self.faces)
        box.addLayout(form)
        self.sample = W.QLineEdit("Aa Bb  •  12:34  •  68°C")
        self.sample.setMaxLength(80)
        self.sample.setAccessibleName("Preview text")
        box.addWidget(self.sample)
        self.preview = W.QLabel()
        self.preview.setFixedHeight(78)
        self.preview.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.preview.setAccessibleName("Font preview")
        box.addWidget(self.preview)
        actions = W.QDialogButtonBox()
        reset = actions.addButton("Use widget looks" if dashboard else "Use dashboard default",
                                  W.QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.reset)
        actions.addButton(W.QDialogButtonBox.StandardButton.Cancel)
        self.use = actions.addButton("Use font", W.QDialogButtonBox.ButtonRole.AcceptRole)
        self.use.setDefault(True)
        self.use.setObjectName("primary")
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        box.addWidget(actions)
        self.families = sorted((f for f in typefaces.catalog() if typefaces.options(f, mono)), key=str.casefold)
        self.search.textChanged.connect(self.filter)
        self.list.currentTextChanged.connect(self.styles)
        self.faces.currentTextChanged.connect(self.draw)
        self.sample.textChanged.connect(self.draw)
        self.list.itemDoubleClicked.connect(self.accept)
        self.filter("")
        current = choice or default or {}
        family = current.get("family", "DejaVu Sans Mono" if mono else "DejaVu Sans")
        if family in self.families:
            self.list.setCurrentRow(self.families.index(family))
            self.faces.setCurrentText(current.get("style", ""))
        self.search.setFocus()

    def filter(self, text):
        words = text.casefold().split()
        current = self.list.currentItem()
        previous = current.text() if current else None
        names = [n for n in self.families if all(w in n.casefold() for w in words)]
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems(names)
        if names:
            self.list.setCurrentRow(names.index(previous) if previous in names else 0)
        self.list.blockSignals(False)
        self.styles(self.list.currentItem().text() if names else "")

    def styles(self, family):
        names = sorted(typefaces.options(family, self.mono), key=str.casefold)
        old = self.faces.currentText()
        self.faces.blockSignals(True)
        self.faces.clear()
        self.faces.addItems(names)
        if names:
            self.faces.setCurrentText(old if old in names else typefaces.preferred(names))
        self.faces.blockSignals(False)
        self.draw()

    def draw(self, *_):
        if not self.faces.count():
            self.use.setEnabled(False)
            self.preview.setText("No matching fonts" if self.families else "No compatible fonts found")
            return
        family, style = self.list.currentItem().text(), self.faces.currentText()
        key = family, style, self.mono
        face = typefaces.font(36, key)
        if face.path != typefaces.resolve(key)[0]:
            self.preview.setText("This font could not be loaded")
            self.use.setEnabled(False)
            return
        self.use.setEnabled(True)
        image = Image.new("RGB", (410, 76), "#101b29")
        text = self.sample.text() or family
        length = face.getlength(text)
        if length > 386:
            face = typefaces.font(max(9, int(36 * 386 / length)), key)
        ImageDraw.Draw(image).text((205, 38), text, font=face, anchor="mm", fill="#eef6ff")
        self.preview.setPixmap(pixmap(image))

    def reset(self):
        self.choice = None
        super().accept()

    def accept(self, *_):
        if self.use.isEnabled():
            self.choice = dict(family=self.list.currentItem().text(), style=self.faces.currentText())
            super().accept()
