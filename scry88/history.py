"""Backups and the dashboard check: what changed, what to put back, and what needs care."""

import threading
from pathlib import Path

from PIL import Image

from . import backup, clips, health, library, media, render, ui
from .dialogs import named
from .qt import C, W, pixmap

ERRORS = (*backup.ERRORS, Image.DecompressionBombError)
CHECKED = C.Qt.CheckState.Checked


def size_words(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB" if n >= 5e5 else f"{max(1, round(n / 1e3))} kB"


def name_words(name):
    return "Schedule" if name.endswith(".scryprofile") else Path(name).stem


def plain(text="", name=""):
    """A label for text from files, which must not be read as formatting."""
    out = ui.label(text, name)
    out.setTextFormat(C.Qt.TextFormat.PlainText)
    out.setWordWrap(True)
    return out


def busy(parent, words, work):
    """Run work(stop) in a thread while a dialog offers to cancel it."""
    result, stop = {}, threading.Event()

    def run():
        try:
            result["value"] = work(stop.is_set)
        except BaseException as exc:
            result["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(0.3)
    if thread.is_alive():
        box = W.QProgressDialog(words, "Cancel", 0, 0, parent)
        box.setWindowTitle("Scry88")
        box.setWindowModality(C.Qt.WindowModality.WindowModal)
        box.setMinimumDuration(0)
        box.canceled.connect(stop.set)
        timer = C.QTimer(box)
        timer.timeout.connect(lambda: None if thread.is_alive() else loop.quit())
        loop = C.QEventLoop()
        timer.start(50)
        box.show()
        loop.exec()
        timer.stop()
        box.blockSignals(True)
        box.close()
        box.deleteLater()
    if "error" in result:
        raise result["error"]
    return result.get("value")


def picture(version, name, values, box):
    """A dashboard as it was, with its media where the files still exist."""
    doc = backup.parse(version.files[name])
    wall, found = backup.linked(version, name)
    players = clips.Players(fit=True)
    source = None
    try:
        players.paths = found
        players.sync(doc)
        values = {**values, "_clips": players.frames()}
        image = library.thumbnail(doc, values, box)
        if wall:
            try:
                source = media.Background(wall[0])
                # Draw the widgets once more, over the wallpaper.
                full = media.behind(source.frame, backup.theme.validate(doc), wall[1], doc)
                image = render.render(doc, values, full)
                image.thumbnail(box)
            except ERRORS:
                pass
        return image
    finally:
        players.close()
        if source:
            source.close()


class Backups(W.QDialog):
    """All versions of one schedule. done(names) is called after files were put back."""

    def __init__(self, parent, root, done=lambda names: None, sensors=None):
        super().__init__(parent)
        self.root = Path(root).resolve()
        self.done_with = done
        self.setWindowTitle(f"Backups of {name_words(self.root.name) if self.root.suffix != '.scryprofile' else self.root.stem}")
        self.resize(ui.px(1000), ui.px(640))
        self.values = (sensors or render.Sensors()).sample()
        self.now = None
        self.found = []
        self.drawn = {}
        outer = W.QVBoxLayout(self)
        body = W.QHBoxLayout()
        outer.addLayout(body, 1)

        left = W.QVBoxLayout()
        body.addLayout(left, 2)
        left.addWidget(ui.label("Versions", "section"))
        self.list = W.QListWidget()
        self.list.setAccessibleName("Versions")
        self.list.setMinimumWidth(ui.px(250))
        self.list.currentRowChanged.connect(self.show_version)
        left.addWidget(self.list, 1)
        self.note = plain("", "hint")
        left.addWidget(self.note)

        right = W.QVBoxLayout()
        body.addLayout(right, 5)
        right.addWidget(ui.label("Put back", "section"))
        self.files = W.QListWidget()
        self.files.setAccessibleName("Files to put back")
        self.files.setMaximumHeight(ui.px(92))
        self.files.currentRowChanged.connect(self.show_file)
        self.files.itemChanged.connect(self.allow)
        right.addWidget(self.files)
        self.words = plain()
        self.words.setAlignment(C.Qt.AlignmentFlag.AlignTop)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(W.QFrame.Shape.NoFrame)
        scroll.setWidget(self.words)
        scroll.setAccessibleName("What changes")
        scroll.setMinimumHeight(ui.px(110))
        right.addWidget(scroll, 1)
        self.sides = W.QWidget()
        self.sides_line = W.QBoxLayout(W.QBoxLayout.Direction.TopToBottom, self.sides)
        self.sides_line.setContentsMargins(0, 0, 0, 0)
        self.pictures = []
        for text in ("Now", "This version"):
            column = W.QVBoxLayout()
            column.addWidget(ui.label(text, "section"))
            label = W.QLabel()
            label.setAccessibleName(text)
            label.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
            label.setMinimumSize(ui.px(120), ui.px(90))
            label.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Ignored)
            column.addWidget(label, 1)
            self.sides_line.addLayout(column, 1)
            self.pictures.append(label)
        right.addWidget(self.sides, 4)

        line = W.QHBoxLayout()
        outer.addLayout(line)
        self.buttons = {}
        for text, fn in (
            ("Save a version…", self.save_version), ("Import…", self.load_file), ("Export…", self.export), ("Delete", self.delete),
            (None, None), ("Close", self.reject), ("Restore…", self.restore),
        ):
            if not text:
                line.addStretch()
                continue
            b = self.buttons[text] = W.QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, f=fn: self.attempt(f))
            line.addWidget(b)
        self.buttons["Restore…"].setObjectName("primary")
        self.fill()

    def attempt(self, fn):
        try:
            fn()
        except backup.Stopped:
            pass
        except ERRORS as exc:
            W.QMessageBox.warning(self, "Backups", str(exc) or "This could not be done.")

    def fill(self, chosen=None):
        self.now = backup.current(self.root)
        self.found, damaged = backup.versions(self.root)
        self.drawn = {}
        self.list.blockSignals(True)
        self.list.clear()
        for v in self.found:
            item = W.QListWidgetItem(f"{v.title}\n{v.stamp}")
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.note.setText(
            (f"{damaged} damaged backup{' was' if damaged == 1 else 's were'} left out. " if damaged else "")
            + (
                f"Scry88 keeps the {backup.RECENT} newest versions, then one a day for {backup.DAYS} days. Versions you name stay until you delete them."
                if self.found
                else "No backups yet. Scry88 makes one each time a save replaces something."
            )
        )
        rows = [i for i, v in enumerate(self.found) if chosen and v.path == chosen.path]
        self.list.setCurrentRow(rows[0] if rows else 0 if self.found else -1)
        self.show_version(self.list.currentRow())

    def version(self):
        row = self.list.currentRow()
        return self.found[row] if 0 <= row < len(self.found) else None

    def show_version(self, _):
        v = self.version()
        self.files.blockSignals(True)
        self.files.clear()
        self.differences = backup.compare(self.now, v) if v else []
        # Changes first. What is the same needs no decision.
        self.differences.sort(key=lambda d: d.state == "same")
        said = {"same": "no difference", "missing": "not there now, would be added", "damaged": "damaged, cannot be put back"}
        for d in self.differences:
            item = W.QListWidgetItem(f"{name_words(d.name)}  ·  {said.get(d.state) or 'different'}")
            if d.state in ("changed", "missing"):
                item.setFlags(item.flags() | C.Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(CHECKED)
            self.files.addItem(item)
        self.files.blockSignals(False)
        for name in ("Export…", "Delete"):
            self.buttons[name].setEnabled(bool(v))
        self.files.setCurrentRow(0 if self.differences else -1)
        self.show_file(self.files.currentRow())
        self.allow()

    def chosen(self):
        return [
            d.name
            for i, d in enumerate(self.differences)
            if d.state in ("changed", "missing") and self.files.item(i).checkState() == CHECKED
        ]

    def allow(self, *_):
        self.buttons["Restore…"].setEnabled(bool(self.chosen()))

    def show_file(self, row):
        if not 0 <= row < len(self.differences):
            self.words.setText("")
            self.sides.hide()
            return
        d = self.differences[row]
        words = {
            "same": "This file is the same now.", "missing": "This dashboard does not exist now. Restoring adds it.",
            "damaged": "This file is damaged in the backup.",
        }.get(d.state) or "Restoring changes:\n" + "\n".join("•  " + c for c in d.changes)
        self.words.setText(words)
        layout = not d.name.endswith(".scryprofile")
        self.sides.setVisible(layout and d.state != "damaged")
        if not self.sides.isHidden():
            self.images = [self.draw(self.now, d.name), self.draw(self.version(), d.name)]
            tall = any(i is not None and i.height > i.width for i in self.images)
            way = W.QBoxLayout.Direction
            self.sides_line.setDirection(way.LeftToRight if tall else way.TopToBottom)
            C.QTimer.singleShot(0, self.fit)

    def draw(self, version, name):
        if not version or name not in version.files:
            return None
        key = version.path, name
        if key not in self.drawn:
            try:
                self.drawn[key] = picture(version, name, self.values, (960, 600))
            except ERRORS:
                self.drawn[key] = None
        return self.drawn[key]

    def fit(self):
        for label, image in zip(self.pictures, getattr(self, "images", ())):
            if image is None:
                label.clear()
                label.setText("Not there" if label is self.pictures[0] else "Cannot be drawn")
                continue
            label.setPixmap(
                pixmap(image).scaled(
                    label.size(), C.Qt.AspectRatioMode.KeepAspectRatio, C.Qt.TransformationMode.SmoothTransformation
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def save_version(self):
        name, ok = W.QInputDialog.getText(self, "Save a version", "Name for the way things are now")
        if not ok:
            return
        if not name.strip():
            raise ValueError("Give this version a name.")
        v = backup.keep(self.root, "name", name)
        if not v:
            raise ValueError("There is nothing to back up yet.")
        self.fill(v)

    def delete(self):
        v = self.version()
        choice = W.QMessageBox.StandardButton
        if (
            W.QMessageBox.question(
                self, "Delete version", f"Delete “{v.title}” from {v.stamp}? This cannot be undone. Your dashboards stay as they are.",
                choice.Yes | choice.Cancel, choice.Cancel,
            )
            == choice.Yes
        ):
            backup.delete(v)
            self.fill()

    def restore(self):
        v, names = self.version(), self.chosen()
        choice = W.QMessageBox.StandardButton
        if (
            W.QMessageBox.question(
                self, "Restore",
                f"Put these back as they were in “{v.title}” from {v.stamp}?\n\n" + "\n".join(map(name_words, names))
                + "\n\nScry88 first keeps a version of how things are now.",
                choice.Yes | choice.Cancel, choice.Cancel,
            )
            != choice.Yes
        ):
            return
        kept = backup.restore(self.root, v, names)
        self.done_with(names)
        self.fill(kept)
        W.QMessageBox.information(
            self, "Restored", "Done." + (" To undo this, restore the version called “Before restoring”." if kept else "")
        )

    def export(self):
        box = Export(self, self.version())
        if not box.exec():
            return
        path = W.QFileDialog.getSaveFileName(
            self, "Export backup", self.root.stem + ".scrybackup", "Scry88 backup (*.scrybackup)"
        )[0]
        if not path:
            return
        dest = named(path, ".scrybackup")
        chosen, redact = box.chosen(), box.redact.isChecked()
        busy(self, "Writing the backup…", lambda stop: backup.export(dest, self.version(), chosen, redact, stop))
        W.QMessageBox.information(self, "Exported", f"Saved {dest.name} ({size_words(dest.stat().st_size)}).")

    def load_file(self):
        path = W.QFileDialog.getOpenFileName(self, "Import backup", "", "Scry88 backup (*.scrybackup)")[0]
        if not path:
            return
        choice = W.QMessageBox.StandardButton
        agreed = {}

        def ask(count, size):
            # Called from the reading thread, so it may only note the question.
            if "yes" not in agreed:
                agreed["ask"] = count, size
                return False
            return True

        def read():
            return busy(
                self, "Reading the backup…",
                lambda stop: backup.read_archive(path, library.directory().parent / "assets", ask, stop),
            )

        v = read()
        if v is None and "ask" in agreed:
            count, size = agreed["ask"]
            if (
                W.QMessageBox.question(
                    self, "Copy media?",
                    f"This backup contains {count} media file{'' if count == 1 else 's'} ({size_words(size)}). Only use files from a source you trust. Check them and store copies on this computer?",
                    choice.Yes | choice.Cancel, choice.Cancel,
                )
                != choice.Yes
            ):
                return
            agreed["yes"] = True
            v = read()
        if v:
            self.fill(backup.adopt(self.root, v))


class Export(W.QDialog):
    """Media is included only where checked, and the size is shown before anything is written."""

    def __init__(self, parent, version):
        super().__init__(parent)
        self.setWindowTitle("Export backup")
        self.resize(ui.px(560), ui.px(420))
        box = W.QVBoxLayout(self)
        box.addWidget(plain("The file holds the schedule and its dashboards. Where your files are on this computer is never included.", "hint"))
        self.redact = W.QCheckBox("Leave out personal details")
        self.redact.setToolTip("For showing a dashboard to someone else, for example to get help")
        self.redact.toggled.connect(self.update_size)
        box.addWidget(self.redact)
        self.redact_words = plain("Replaces your own texts and names, and leaves out app names, player names and all media.", "hint")
        box.addWidget(self.redact_words)
        self.title = ui.label("Media to include", "section")
        box.addWidget(self.title)
        self.list = W.QListWidget()
        self.list.setAccessibleName("Media to include")
        self.assets = backup.assets(version)
        for a in self.assets:
            what = "wallpaper" if a.key == "wallpaper" else "widget"
            item = W.QListWidgetItem(f"{a.title}  ·  {what} in {name_words(a.layout)}  ·  {a.problem or size_words(a.size)}")
            if not a.problem:
                item.setFlags(item.flags() | C.Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(C.Qt.CheckState.Unchecked)
            else:
                item.setFlags(C.Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
        self.list.itemChanged.connect(self.update_size)
        box.addWidget(self.list, 1)
        if not self.assets:
            self.title.hide()
            self.list.hide()
            box.addStretch()
        self.size_words = plain()
        box.addWidget(self.size_words)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Cancel)
        self.go = buttons.addButton("Export…", W.QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.update_size()

    def chosen(self):
        if self.redact.isChecked():
            return []
        return [a for i, a in enumerate(self.assets) if not a.problem and self.list.item(i).checkState() == CHECKED]

    def update_size(self, *_):
        self.list.setEnabled(not self.redact.isChecked())
        size, count = backup.total(self.chosen())
        large = size > backup.MEDIA_LIMIT or count > backup.MEDIA_FILES
        self.go.setEnabled(not large)
        self.size_words.setText(
            f"Too much media. A backup file holds up to {size_words(backup.MEDIA_LIMIT)} and {backup.MEDIA_FILES} files."
            if large
            else f"About {size_words(size)}. Included files are exact copies, also of details such as where a photo was taken."
            if count
            else "This version uses no pictures or videos."
            if not self.assets
            else "Without media. On another computer, you choose the pictures and videos again."
        )


class Checkup(W.QDialog):
    """Problems and advice for a schedule. swapped() is called after sensors were changed."""

    def __init__(self, parent, version, root, names, values=None, swapped=lambda: None):
        super().__init__(parent)
        self.version, self.root, self.names, self.values = version, Path(root), names, values
        self.swapped = swapped
        self.setWindowTitle("Dashboard check")
        self.resize(ui.px(720), ui.px(480))
        box = W.QVBoxLayout(self)
        self.summary = plain()
        box.addWidget(self.summary)
        self.scroll = W.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(W.QFrame.Shape.NoFrame)
        box.addWidget(self.scroll, 1)
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.swap_button = W.QPushButton("Swap sensors")
        self.swap_button.setToolTip("Uses the sensors you chose for the whole schedule")
        self.swap_button.clicked.connect(self.swap)
        line.addWidget(self.swap_button)
        line.addStretch()
        close = W.QPushButton("Close")
        close.clicked.connect(self.accept)
        line.addWidget(close)
        self.run()

    def run(self):
        try:
            self.issues = busy(
                self.parentWidget() or self, "Checking your dashboards…",
                lambda stop: health.examine(self.version, self.names, self.values, stop),
            ) or []
        except ERRORS as exc:
            self.issues = [health.Issue("problem", self.root.name, f"The check could not finish. {exc}")]
        self.show_issues()

    def show_issues(self):
        problems = sum(i.level == "problem" for i in self.issues)
        advice = len(self.issues) - problems
        parts = [
            f"{n} {word}{'' if n == 1 else 's'}"
            for n, word in ((problems, "problem"), (advice, "suggestion"))
            if n
        ]
        self.summary.setText((" and ".join(parts) + " found.") if parts else "Everything looks good.")
        inside = W.QWidget()
        rows = W.QVBoxLayout(inside)
        self.choices = {}
        whole = self.root.suffix == ".scryprofile"
        for issue in self.issues:
            frame, body = ui.card()
            body.addWidget(plain(("Problem" if issue.level == "problem" else "Suggestion") + "  ·  " + name_words(issue.layout), "hint"))
            body.addWidget(plain(issue.text))
            near = health.suggest(issue.sensor, self.names) if issue.sensor and whole else []
            if near and issue.sensor not in self.choices:
                field = W.QComboBox()
                field.setAccessibleName(f"Use instead of {issue.sensor}")
                field.addItem("Leave it", "")
                for name in near[:40]:
                    field.addItem(f"Use {self.names[name]}", name)
                field.currentIndexChanged.connect(self.allow)
                self.choices[issue.sensor] = field
                body.addWidget(field)
            if issue.key:
                fine = W.QPushButton("This is intended")
                fine.setToolTip("Do not mention this again on this computer")
                fine.clicked.connect(lambda _=False, i=issue: self.intend(i))
                body.addWidget(fine, 0, C.Qt.AlignmentFlag.AlignLeft)
            rows.addWidget(frame)
        rows.addStretch()
        self.scroll.setWidget(inside)
        self.swap_button.setVisible(bool(self.choices))
        self.allow()

    def allow(self, *_):
        self.swap_button.setEnabled(any(f.currentData() for f in self.choices.values()))

    def intend(self, issue):
        try:
            health.intend(issue)
        except OSError as exc:
            W.QMessageBox.warning(self, "Dashboard check", str(exc))
            return
        self.issues = [i for i in self.issues if i.key != issue.key]
        # The button that was pressed is inside what is replaced.
        C.QTimer.singleShot(0, self.show_issues)

    def swap(self):
        chosen = {k: f.currentData() for k, f in self.choices.items() if f.currentData()}
        try:
            health.swap(self.root, chosen, self.names)
            self.version = backup.current(self.root)
        except ERRORS as exc:
            W.QMessageBox.warning(self, "Dashboard check", str(exc))
            return
        self.swapped()
        self.run()
