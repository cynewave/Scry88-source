"""Windows for packs: what one contains before installing, and which are installed."""

from . import library, packs, ui, widgetfile
from .qt import C, W, pixmap


def picture(item, names, values):
    if item.kind == "theme":
        return library.thumbnail(item.data, values, (300, 190))
    w = widgetfile.build(item.data, widgetfile.resolve(item.data["sensor"], names)[0])
    doc = {"version": 1, "rotation": 90 if w["height"] <= 480 else 0, "background": "#0b1018", "widgets": [w]}
    limit = (1920, 480) if doc["rotation"] else (480, 1920)
    w["width"], w["height"] = min(w["width"], limit[0]), min(w["height"], limit[1])
    im = library.render.tile(w, values)
    out = library.Image.new("RGB", im.size, doc["background"])
    out.paste(im, mask=im)
    out.thumbnail((300, 190))
    return out


class Offer(W.QDialog):
    def __init__(self, parent, pack, names, values):
        super().__init__(parent)
        self.setWindowTitle("Install a pack")
        self.resize(ui.px(720), ui.px(560))
        box = W.QVBoxLayout(self)

        def plain(text, name=""):
            field = ui.label("", name)
            field.setTextFormat(C.Qt.TextFormat.PlainText)
            field.setWordWrap(True)
            field.setText(text)
            return field

        box.addWidget(plain(f"{pack.name} {pack.release}", "title"))
        if pack.about:
            box.addWidget(plain(pack.about))
        shown = W.QListWidget()
        shown.setAccessibleName("Preview")
        shown.setViewMode(W.QListView.ViewMode.IconMode)
        shown.setMovement(W.QListView.Movement.Static)
        shown.setIconSize(C.QSize(240, 150))
        shown.setMaximumHeight(ui.px(250))
        for item in pack.items:
            icon = library.G.QIcon(pixmap(picture(item, names, values)))
            shown.addItem(W.QListWidgetItem(icon, item.name))
        box.addWidget(shown)
        area = W.QScrollArea()
        area.setWidgetResizable(True)
        page = W.QWidget()
        form = W.QFormLayout(page)
        for head, text in packs.summary(pack, names):
            form.addRow(ui.label(head, "muted"), plain(text))
        area.setWidget(page)
        box.addWidget(area, 1)
        line = W.QDialogButtonBox()
        line.addButton("Cancel", W.QDialogButtonBox.ButtonRole.RejectRole)
        yes = line.addButton("Install", W.QDialogButtonBox.ButtonRole.AcceptRole)
        yes.setEnabled(packs.opinion(pack.digest)[0] not in ("withdrawn", "rejected"))
        line.accepted.connect(self.accept)
        line.rejected.connect(self.reject)
        box.addWidget(line)


def offer(parent, path, names, values):
    """Show what is in the file, then install it if the user agrees."""
    pack = packs.read(path)
    have = packs.installed().get(pack.id)
    if have and have["sha256"] == pack.digest:
        W.QMessageBox.information(parent, "Packs", f"{pack.name} {pack.release} is already installed.")
        return False
    box = Offer(parent, pack, names, {**values, "_history": {}})
    try:
        if not box.exec():
            return False
        W.QApplication.setOverrideCursor(C.Qt.CursorShape.WaitCursor)
        try:
            packs.install(pack)
        finally:
            W.QApplication.restoreOverrideCursor()
    finally:
        box.deleteLater()
    return True


class Installed(W.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Installed packs")
        self.resize(ui.px(560), ui.px(360))
        self.changed = False
        box = W.QVBoxLayout(self)
        self.list = W.QListWidget()
        self.list.setAccessibleName("Installed packs")
        box.addWidget(self.list, 1)
        self.said = ui.label("", "hint")
        self.said.setTextFormat(C.Qt.TextFormat.PlainText)
        box.addWidget(self.said)
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.drop = W.QPushButton("Remove…")
        self.drop.setAutoDefault(False)
        self.drop.clicked.connect(self.remove)
        line.addWidget(self.drop)
        line.addStretch()
        close = W.QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        line.addWidget(close)
        self.list.currentRowChanged.connect(self.explain)
        self.fill()

    def fill(self):
        self.rows = list(packs.installed().values())
        self.list.clear()
        self.list.addItems([f"{r['name']} {r['release']}  ·  {r['author']}" for r in self.rows])
        self.list.setCurrentRow(0 if self.rows else -1)
        self.explain(self.list.currentRow())

    def explain(self, row):
        self.drop.setEnabled(0 <= row < len(self.rows))
        self.said.setText(packs.opinion(self.rows[row]["sha256"])[1] if 0 <= row < len(self.rows) else "No packs are installed.")

    def remove(self):
        row = self.rows[self.list.currentRow()]
        if W.QMessageBox.question(self, "Remove a pack", f"Remove {row['name']} with its themes and widgets? Dashboards you made with them stay.") != W.QMessageBox.StandardButton.Yes:
            return
        try:
            stayed = packs.remove(row["id"])
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Installed packs", str(exc))
            return
        self.changed = True
        self.fill()
        if stayed:
            self.said.setText("You changed these, so they stayed: " + ", ".join(stayed))
