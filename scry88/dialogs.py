import time
from pathlib import Path

from . import ui
from .media import FPS, Crop, geometry
from .qt import C, G, W, pixmap


class Viewport(W.QWidget):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.setMinimumSize(300, 240)
        self.setCursor(C.Qt.CursorShape.OpenHandCursor)
        self.origin = None
        self.last = None

    def rect_for_panel(self):
        w, h = self.dialog.size_px
        scale = min((self.width() - 24) / w, (self.height() - 24) / h)
        return C.QRectF(
            (self.width() - w * scale) / 2,
            (self.height() - h * scale) / 2,
            w * scale,
            h * scale,
        )

    def paintEvent(self, event):
        d = self.dialog
        frame = d.source.frame
        if self.last is not frame:
            self.pm = pixmap(frame)
            self.last = frame
        rect = self.rect_for_panel()
        p = G.QPainter(self)
        p.fillRect(self.rect(), G.QColor("#141921"))
        p.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform)
        p.setClipRect(rect)
        p.fillRect(rect, G.QColor("#080e18"))
        x, y, a, b = geometry(
            frame.size, (rect.width(), rect.height()), d.crop, d.fit_mode
        )
        p.drawPixmap(
            C.QRectF(rect.x() + x, rect.y() + y, a, b),
            self.pm,
            C.QRectF(self.pm.rect()),
        )
        if d.overlay.isChecked():
            p.drawPixmap(rect, d.overlay_pm, C.QRectF(d.overlay_pm.rect()))
        p.setClipping(False)
        p.setPen(G.QColor("#85efda"))
        p.drawRect(rect)
        p.end()

    def mousePressEvent(self, event):
        if self.rect_for_panel().contains(event.position()):
            self.origin = event.position(), self.dialog.crop
            self.setCursor(C.Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if not self.origin:
            return
        anchor, c = self.origin
        delta = event.position() - anchor
        rect = self.rect_for_panel()
        w, h = rect.width(), rect.height()
        _, _, a, b = geometry(
            self.dialog.source.frame.size, (w, h), c, self.dialog.fit_mode
        )

        def move(frac, diff, free):
            return frac if abs(free) < 0.1 else min(1, max(0, frac + diff / free))

        self.dialog.crop = Crop(
            c.zoom, move(c.x, delta.x(), w - a), move(c.y, delta.y(), h - b)
        )
        self.update()

    def mouseReleaseEvent(self, event):
        self.origin = None
        self.setCursor(C.Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        self.dialog.slider.setValue(
            self.dialog.slider.value() + round(event.angleDelta().y() / 12)
        )
        event.accept()


class Framing(W.QDialog):
    def __init__(self, parent, source, crop, *, video_size=None, fit="cover", widget_size=None, foreground=None):
        super().__init__(parent)
        self.video = video_size is not None
        self.fit_mode = fit
        self.setWindowTitle(
            ("Frame widget background" if widget_size else "Frame video" if self.video else "Frame wallpaper")
            + "  •  "
            + source.path.name
        )
        self.source = source
        self.crop = crop
        self.size_px = widget_size or video_size or parent.size_px
        self.resize(900, 530 if self.size_px[0] > self.size_px[1] else 770)
        if widget_size:
            area = parent.screen().availableGeometry()
            self.resize(min(self.width(), area.width() - 48), min(self.height(), area.height() - 80))
        box = W.QVBoxLayout(self)
        box.addWidget(
            W.QLabel(
                "Drag to position the image. Scroll to zoom. The outline shows the visible area."
            )
        )
        self.view = Viewport(self)
        box.addWidget(self.view, 1)
        row = W.QHBoxLayout()
        box.addLayout(row)
        self.slider = W.QSlider(C.Qt.Orientation.Horizontal)
        self.slider.setAccessibleName("Zoom")
        self.slider.setRange(1, 800)
        self.label = W.QLabel()
        self.label.setMinimumWidth(65)
        self.slider.valueChanged.connect(self.zoom)
        self.slider.setValue(round(crop.zoom * 100))
        self.zoom(self.slider.value())
        row.addWidget(self.label)
        row.addWidget(self.slider, 1)

        def button(label, fn):
            b = W.QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
            return b

        button("Fit", self.fit)
        button("Fill", self.fill)
        button("Center", lambda: self.reset(self.slider.value()))
        self.overlay = W.QCheckBox("Show text and graphics" if widget_size else "Show widgets")
        self.overlay.toggled.connect(self.view.update)
        if foreground is not None:
            self.overlay_pm = foreground
            self.overlay.setToolTip("Preview the widget as it looked when you opened this window.")
            self.overlay.setChecked(True)
            row.addWidget(self.overlay)
        elif self.video or widget_size:
            self.overlay.hide()
        else:
            row.addWidget(self.overlay)
            self.make_overlay(parent)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.view.update)
        if source.animated:
            self.timer.start(1000 // FPS)
            b = button("Pause", self.pause)
            b.setCheckable(True)
        buttons = W.QDialogButtonBox(
            W.QDialogButtonBox.StandardButton.Ok
            | W.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def make_overlay(self, parent):
        self.overlay_pm = G.QPixmap(*self.size_px)
        self.overlay_pm.fill(C.Qt.GlobalColor.transparent)
        painter = G.QPainter(self.overlay_pm)
        for tile in parent.tiles:
            if tile.widget.get("hidden"):
                continue
            painter.drawPixmap(tile.pos().toPoint(), tile.pixmap())
        painter.end()

    def fill(self):
        self.fit_mode = "cover"
        self.reset(100)

    def pause(self, checked):
        self.source.paused = checked
        self.sender().setText("Play" if checked else "Pause")

    def zoom(self, value):
        self.crop = Crop(value / 100, self.crop.x, self.crop.y)
        self.label.setText(f"{value}%")
        self.view.update()

    def reset(self, value):
        self.crop = Crop()
        self.slider.setValue(value)
        self.zoom(self.slider.value())

    def fit(self):
        if self.video:
            self.fit_mode = "contain"
            self.reset(100)
            return
        w, h = self.size_px
        a, b = self.source.frame.size
        self.reset(max(1, int(100 * min(w / a, h / b) / max(w / a, h / b))))

    def done(self, result):
        self.timer.stop()
        self.source.paused = False
        super().done(result)


class Browser(W.QDialog):
    OPEN_SWAPS = 2

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Sensor browser")
        self.resize(800, 500)
        self.parent_editor = parent
        v = W.QVBoxLayout(self)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Filter by device or reading…")
        self.search.setAccessibleName("Filter sensors")
        v.addWidget(self.search)
        self.table = W.QTreeWidget()
        self.table.setHeaderLabels(["Reading", "Live value", "Source ID", "Status"])
        self.table.setRootIsDecorated(False)
        self.table.setAccessibleName("Sensors")
        self.table.setColumnWidth(0, 420)
        self.table.setColumnWidth(1, 110)
        self.table.setColumnWidth(3, 150)
        self.table.setColumnHidden(2, True)  # Only for finding the row. Its tooltip shows it.
        v.addWidget(self.table)
        self.search.textChanged.connect(self.filter)
        self.table.itemDoubleClicked.connect(lambda *_: self.accept())
        buttons = W.QDialogButtonBox(
            W.QDialogButtonBox.StandardButton.Ok
            | W.QDialogButtonBox.StandardButton.Cancel
        )
        self.swaps = None
        if getattr(parent, "on_swaps", None):
            self.swaps = buttons.addButton(
                "Sensor swaps", W.QDialogButtonBox.ButtonRole.ActionRole
            )
            self.swaps.setToolTip("Open Schedule without changing the selected widget")
            self.swaps.clicked.connect(lambda: self.done(self.OPEN_SWAPS))
        buttons.button(W.QDialogButtonBox.StandardButton.Ok).setText("Use sensor")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self.rows = []
        for key, title in parent.sensors.names.items():
            if key == "text":
                continue
            row = W.QTreeWidgetItem([title, "—", key])
            row.setToolTip(0, ui.tip(key))
            self.table.addTopLevelItem(row)
            self.rows.append(row)
        self.live()
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.live)
        self.timer.start(1200)

    def live(self):
        values = self.parent_editor.values
        sampled = values.get("_sampled")
        now = time.monotonic()
        times = values.get("_provider_times", {})
        health = values.get("_health", {})
        for row in self.rows:
            key = row.text(2)
            stamp = times.get(key.partition(".")[0], sampled)
            if stamp is None:
                state = "Sampling"
            elif now - stamp >= (6 if key.startswith("gpu") else 4):
                state = "Stale"
            elif key in values:
                state = "Live"
            else:
                state = health.get(key, "Unavailable")
            v = values[key] if state == "Live" else "—"
            row.setText(1, str(v) + ("%" if type(v) is int else ""))
            row.setText(3, state)

    def filter(self, text):
        for row in self.rows:
            row.setHidden(
                text.casefold() not in (row.text(0) + " " + row.text(2)).casefold()
            )
        self.table.setCurrentItem(
            next((row for row in self.rows if not row.isHidden()), None)
        )


def named(path, *endings):
    """The chosen file, with its ending. The file dialog asked only about the name it saw."""
    dest = Path(path)
    if dest.suffix.lower() not in endings:
        dest = dest.with_name(dest.name + endings[0])
        if dest.exists():
            raise ValueError(f"{dest.name} already exists. Choose its full name to replace it.")
    return dest


def conflict(parent, name, detail):
    """Ask which version to keep. Return "mine", "theirs" or None."""
    box = W.QMessageBox(parent)
    box.setIcon(W.QMessageBox.Icon.Warning)
    box.setWindowTitle("Changed elsewhere")
    box.setText(f"Another program changed {name} after you opened it.")
    box.setInformativeText(
        "Replace the file with your version, or load the changed file into the editor? "
        + detail
    )
    role = W.QMessageBox.ButtonRole
    mine = box.addButton("Replace with mine", role.DestructiveRole)
    theirs = box.addButton("Load the changed file", role.AcceptRole)
    cancel = box.addButton(W.QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.exec()
    return {mine: "mine", theirs: "theirs"}.get(box.clickedButton())
