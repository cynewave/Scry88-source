"""Local theme snapshots. Only the selected layout is read and rendered."""

import os
import re
from copy import deepcopy
from pathlib import Path

from PIL import Image

from . import typefaces
from . import clips, media, onboard, orient, portable, render, safety, theme, ui
from .dialogs import named
from .qt import C, G, W, pixmap

ERRORS = (
    *safety.ERRORS,
    Image.DecompressionBombError,
    SyntaxError,
    EOFError,
)
NAME = re.compile(r"[\w][\w -]{0,47}")
TEMPLATES = Path(__file__).with_name("templates")


def directory():
    root = os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(root) / "scry88/themes"


def save_copy(name, doc, wall=None, crop=media.Crop(), paths=None):
    name = name.strip()
    if not NAME.fullmatch(name):
        raise ValueError(
            "Use 1–48 letters, numbers, spaces, underscores or hyphens. Start with a letter or number."
        )
    theme.validate(doc)
    root = directory()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = root / (name + ".yaml")
    # Reserve a fresh name. Never overwrite an existing file or follow a link.
    try:
        dest.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        raise ValueError("A theme with this name already exists.") from None
    try:
        clips.save_all(dest, doc, paths or {}, wall, crop)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return dest


def remove_copy(path):
    if path.parent != directory() or path.is_symlink() or path.suffix != ".yaml":
        raise ValueError("Only local themes can be removed.")
    path.unlink()
    clips.binding(path).unlink(missing_ok=True)
    media.save_binding(path, None, media.Crop())


def thumbnail(doc, values, box=(500, 264), art=None):
    """Composite one layer at a time onto a preview-sized canvas."""
    width, height = theme.validate(doc)
    scale = min(box[0] / width, box[1] / height)
    canvas = round(width * scale), round(height * scale)
    image = art.resize(canvas) if art else Image.new("RGB", canvas, doc["background"])
    for w in doc["widgets"]:
        if w.get("hidden"):
            continue
        x, y = round(w["x"] * scale), round(w["y"] * scale)
        size = (
            round((w["x"] + w["width"]) * scale) - x,
            round((w["y"] + w["height"]) * scale) - y,
        )
        layer = render.tile(typefaces.inherit(w, doc), values).resize(size, Image.Resampling.BILINEAR)
        image.paste(layer, (x, y), layer)
    return image


CARDS = {True: (300, 89), False: (108, 292)}


def framed(image, size):
    """Center a dashboard on a card of one size."""
    card = Image.new("RGB", size, "#0b1018")
    small = image.copy()
    small.thumbnail((size[0] - 14, size[1] - 14))
    card.paste(small, ((size[0] - small.width) // 2, (size[1] - small.height) // 2))
    return pixmap(card)


class ThemeManager(W.QDialog):
    """A page in the workspace, or a dialog when the designer runs alone."""

    def __init__(self, editor, workspace=None):
        super().__init__(workspace or editor)
        self.editor = editor
        self.workspace = workspace
        if workspace:
            self.setWindowFlags(C.Qt.WindowType.Widget)
        self.setWindowTitle("Themes")
        self.resize(1080, 620)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(12)
        top = W.QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(ui.label("Themes", "page"))
        top.addStretch()
        top.addWidget(ui.wordmark(136))
        top.addSpacing(16)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Search themes")
        self.search.setAccessibleName("Search themes")
        self.search.setMaximumWidth(260)
        top.addWidget(self.search, 1)

        def button(row, name, fn):
            b = W.QPushButton(name)
            b.setAutoDefault(False)
            b.clicked.connect(lambda: self.run_action(fn))
            row.addWidget(b)
            return b

        def menu(row, name, entries):
            b = W.QPushButton(name)
            b.setObjectName("menu")
            b.setAutoDefault(False)
            m = W.QMenu(b)
            made = []
            for text, fn in entries:
                action = m.addAction(text)
                action.triggered.connect(lambda checked=False, f=fn: self.run_action(f))
                made.append(action)
            b.setMenu(m)
            row.addWidget(b)
            return made

        menu(
            top,
            "Import",
            [
                ("Shared theme (.scrytheme)…", self.import_bundle),
                ("Dashboard file (.yaml)…", self.import_layout),
                ("Pack (.scrypack)…", self.import_pack),
                ("Installed packs…", self.show_packs),
            ],
        )
        button(top, "Save my dashboard as a theme…", self.save_current)
        center = W.QHBoxLayout()
        center.setSpacing(18)
        layout.addLayout(center, 1)
        self.list = W.QListWidget()
        self.list.setObjectName("gallery")
        self.list.setViewMode(W.QListView.ViewMode.IconMode)
        self.list.setMovement(W.QListView.Movement.Static)
        self.list.setResizeMode(W.QListView.ResizeMode.Adjust)
        self.list.setVerticalScrollMode(W.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setAccessibleName("Themes")
        center.addWidget(self.list, 1)
        frame, right = ui.card()
        frame.setFixedWidth(ui.px(390))
        center.addWidget(frame)
        self.heading = ui.label("", "title")
        self.heading.setTextFormat(C.Qt.TextFormat.PlainText)
        right.addWidget(self.heading)
        self.preview = W.QLabel()
        self.preview.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(200)
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(C.Qt.TextFormat.PlainText)
        right.addWidget(self.preview, 1)
        self.info = ui.label("", "muted")
        right.addWidget(self.info)
        right.addWidget(
            ui.label(
                "Every theme fits both orientations. Change yours in Design. Using a theme replaces the widgets in your open dashboard, and Undo brings them back.",
                "hint",
            )
        )
        row = W.QHBoxLayout()
        right.addLayout(row)
        self.bundle_button, self.export_button, self.copy_button, self.delete_button = (
            menu(
                row,
                "More",
                [
                    ("Share theme (.scrytheme)…", self.export_bundle),
                    ("Export dashboard file (.yaml)…", self.export),
                    ("Duplicate…", self.duplicate),
                    ("Delete…", self.delete),
                ],
            )
        )
        row.addStretch()
        if not workspace:
            button(row, "Close", self.reject)
        self.apply_button = button(row, "Use this theme", self.apply)
        self.apply_button.setObjectName("primary")
        self.loader = C.QTimer(self)
        self.loader.setInterval(0)
        self.loader.timeout.connect(self.load_picture)
        self.list.currentRowChanged.connect(self.display)
        self.list.itemDoubleClicked.connect(lambda *_: self.run_action(self.apply))
        self.search.textChanged.connect(self.filter)
        self.reload()

    def values(self):
        """Example readings fill gaps, so every theme looks complete."""
        from .welcome import SAMPLE

        live = {k: v for k, v in self.editor.values.items() if not k.startswith("_")}
        return {"time": "14:45", "gpu0.temperature": "54°C", **SAMPLE, **live}

    def oriented(self, path):
        """The stored theme, and the same theme to match the open dashboard."""
        rotation = self.editor.doc["rotation"]
        if path.parent == TEMPLATES and path.stem in onboard.SCENES:
            doc = onboard.starting_layout(path.stem, rotation)
            return doc, deepcopy(doc)
        doc = theme.read(path)
        return doc, orient.turn(doc, rotation)

    def art(self, path):
        if path.parent == TEMPLATES and path.stem in onboard.SCENES:
            return onboard.preview_art(path.stem, self.wide)

    def load_picture(self):
        """One picture per pass keeps the window responsive."""
        if not self.waiting:
            self.loader.stop()
            return
        index = self.waiting.pop(0)
        try:
            path = self.paths[index]
            image = thumbnail(self.oriented(path)[1], self.values(), art=self.art(path))
        except ERRORS:
            return
        picture = framed(image, CARDS[self.wide])
        icon = G.QIcon(picture)
        # Without this, Qt tints the selected picture.
        icon.addPixmap(picture, G.QIcon.Mode.Selected)
        self.list.item(index).setIcon(icon)

    def reject(self):
        if not self.workspace:
            super().reject()

    def done(self, result):
        if self.workspace:
            self.workspace.reveal("design")
            return
        self.loader.stop()
        super().done(result)

    def run_action(self, fn):
        try:
            fn()
        except ERRORS as exc:
            W.QMessageBox.warning(self, "Themes", str(exc))

    def reload(self, selected=None):
        self.wide = orient.landscape(self.editor.doc["rotation"])
        size = CARDS[self.wide]
        self.list.setIconSize(C.QSize(*size))
        self.list.setGridSize(C.QSize(max(size[0], 150) + 24, size[1] + 56))
        self.search.clear()
        self.list.blockSignals(True)
        self.list.clear()
        self.paths = []
        self.names = []
        order = list(onboard.STARTERS)
        blank = Image.new("RGB", (2, 2), "#0b1018")
        for root in (TEMPLATES, directory()):
            built_in = root == TEMPLATES
            for path in sorted(
                root.glob("*.yaml"),
                key=lambda p: (
                    order.index(p.stem) if built_in and p.stem in order else 99,
                    p.stem,
                ),
            ):
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or not NAME.fullmatch(path.stem)
                ):
                    continue
                name = path.stem
                if built_in:
                    name = onboard.STARTERS.get(name, name)
                self.paths.append(path)
                self.names.append(name)
                item = W.QListWidgetItem(G.QIcon(framed(blank, size)), name)
                item.setTextAlignment(C.Qt.AlignmentFlag.AlignCenter)
                item.setToolTip("Built in" if built_in else "Saved by you")
                self.list.addItem(item)
        self.waiting = list(range(len(self.paths)))
        self.loader.start()
        self.list.blockSignals(False)
        if self.paths:
            self.list.setCurrentRow(
                self.paths.index(selected) if selected in self.paths else 0
            )
        else:
            self.display(-1)

    def filter(self, text):
        first = -1
        for i, path in enumerate(self.paths):
            match = text.casefold() in f"{path.stem} {self.names[i]}".casefold()
            self.list.item(i).setHidden(not match)
            if match and first < 0:
                first = i
        self.list.setCurrentRow(first)

    def display(self, index):
        self.path = self.paths[index] if index >= 0 else None
        self.doc = self.fitted = None
        self.info.clear()
        self.preview.setText("No matching themes")
        self.heading.setText(self.names[index] if index >= 0 else "")
        self.delete_button.setEnabled(
            bool(self.path and self.path.parent == directory())
        )
        if self.path:
            try:
                doc, fitted = self.oriented(self.path)
                image = thumbnail(fitted, self.values(), (352, self.tallest()), self.art(self.path))
                self.preview.setPixmap(pixmap(image))
                visible = sum(not w.get("hidden") for w in doc["widgets"])
                self.info.setText(
                    f"Shown in {'landscape' if self.wide else 'portrait'}  ·  {visible} widget{'s' if visible != 1 else ''}"
                )
                self.doc, self.fitted = doc, fitted
            except ERRORS as exc:
                self.preview.setText(str(exc)[:180])
        for button in (
            self.apply_button,
            self.copy_button,
            self.export_button,
            self.bundle_button,
        ):
            button.setEnabled(self.doc is not None)

    def tallest(self):
        """Room for a portrait preview at this window height."""
        return max(200, min(420, self.height() - 330))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.wide and self.path:
            self.display(self.list.currentRow())

    def binding(self):
        if self.path.parent == TEMPLATES and self.path.stem in onboard.SCENES:
            return str(onboard.artwork(self.path.stem, self.fitted["rotation"])), media.Crop()
        return (
            media.load_binding(self.path)
            if self.path.parent == directory()
            else (None, media.Crop())
        )

    def save(self, doc, wall, crop, suggestion="", paths=None):
        name, ok = W.QInputDialog.getText(
            self, "Save theme", "Theme name", text=suggestion
        )
        if ok:
            dest = save_copy(name, doc, wall, crop, paths)
            self.reload(dest)

    def save_current(self):
        self.save(*self.editor.snapshot(), paths=self.editor.players.paths)

    def duplicate(self):
        self.save(
            self.doc,
            *self.binding(),
            self.path.stem + " copy",
            paths=clips.load(self.path, self.doc),
        )

    def import_layout(self):
        path = W.QFileDialog.getOpenFileName(
            self, "Import dashboard", "", "Dashboard (*.yaml *.yml)"
        )[0]
        if path:
            self.save(theme.read(path), None, media.Crop(), Path(path).stem)

    def export(self):
        path = W.QFileDialog.getSaveFileName(
            self, "Export dashboard", self.path.name, "Dashboard (*.yaml *.yml)"
        )[0]
        if path:
            dest = named(path, ".yaml", ".yml")
            if dest.resolve().parent in (TEMPLATES.resolve(), directory().resolve()):
                raise ValueError("Export outside the theme library.")
            theme.write(dest, self.doc)
            media.save_binding(dest, None, media.Crop())

    def export_bundle(self):
        wall, crop = self.binding()
        choice = W.QMessageBox.StandardButton
        if wall:
            answer = W.QMessageBox.question(
                self,
                "Include wallpaper?",
                f"Include a copy of {Path(wall).name}? Location, camera details, other metadata and audio are removed. Cropped-out areas stay in the file. Only share files you have permission to distribute. Choose No for layout only.",
                choice.Yes | choice.No | choice.Cancel,
                choice.Cancel,
            )
            if answer == choice.Cancel:
                return
            if answer == choice.No:
                wall, crop = None, media.Crop()
        path = W.QFileDialog.getSaveFileName(
            self,
            "Share theme",
            self.path.stem + ".scrytheme",
            "Scry88 (*.scrytheme)",
        )[0]
        if not path:
            return
        dest = named(path, ".scrytheme")
        if dest.suffix.lower() != ".scrytheme" or dest.resolve().parent in (
            TEMPLATES.resolve(),
            directory().resolve(),
        ):
            raise ValueError("Choose a .scrytheme file outside the library")
        portable.export(dest, self.doc, wall, crop)

    def import_pack(self):
        from . import packbox

        path = W.QFileDialog.getOpenFileName(self, "Open a pack", "", "Scry88 pack (*.scrypack)")[0]
        if path and packbox.offer(self, path, self.editor.sensors.names, self.values()):
            self.reload()

    def show_packs(self):
        from . import packbox

        box = packbox.Installed(self)
        box.exec()
        box.deleteLater()
        if box.changed:
            self.reload()

    def import_bundle(self):
        path = W.QFileDialog.getOpenFileName(
            self, "Import shared theme", "", "Scry88 (*.scrytheme)"
        )[0]
        if not path:
            return
        name, ok = W.QInputDialog.getText(
            self, "Import theme", "Name for this theme", text=Path(path).stem
        )
        if not ok:
            return
        if (
            not NAME.fullmatch(name.strip())
            or (directory() / (name.strip() + ".yaml")).exists()
        ):
            raise ValueError("Choose a valid, unused theme name.")

        def consent(ext, size):
            choice = W.QMessageBox.StandardButton
            return (
                W.QMessageBox.question(
                    self,
                    "Import wallpaper?",
                    f"This theme contains a {ext} wallpaper ({size / 1048576:.2f} MiB). Only import media from a trusted source. Validate and store a local copy?",
                    choice.Yes | choice.Cancel,
                    choice.Cancel,
                )
                == choice.Yes
            )

        result = portable.unpack(path, directory().parent / "assets", consent)
        if result:
            self.reload(save_copy(name, *result))

    def delete(self):
        if (
            W.QMessageBox.question(
                self,
                "Delete theme",
                f"Delete {self.path.stem}? The original wallpaper will be kept.",
                W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.No,
                W.QMessageBox.StandardButton.No,
            )
            == W.QMessageBox.StandardButton.Yes
        ):
            remove_copy(self.path)
            self.reload()

    def apply(self):
        if self.doc is None:
            return
        e = self.editor
        before = e.snapshot()
        path, crop = self.binding()
        source = None
        if path:
            try:
                source = e.source if Path(path) == before[1] else media.Background(path)
            except ERRORS:
                if (
                    W.QMessageBox.question(
                        self,
                        "Wallpaper unavailable",
                        "Apply using the base color instead?",
                    )
                    != W.QMessageBox.StandardButton.Yes
                ):
                    return
                crop = media.Crop()
        doc = deepcopy(self.fitted)
        e.players.merge(self.path, doc)
        e.replace_layout(doc, source, crop)
        e.record(before)
        self.accept()
