"""Window for several displays: which panel shows what, and how."""

from pathlib import Path

from . import adapters, displays, onboard, orient, service, theme, ui
from .qt import C, W

ANGLES = ((None, "As designed"), (90, "Landscape"), (270, "Landscape, turned around"), (0, "Portrait"), (180, "Portrait, turned around"))


def card(row):
    """A dashboard that says which display it is."""
    line = dict(accent="#53ead6", opacity=1, background_opacity=0, label=row["name"], source="text", x=40, y=100, width=1840, height=280, style={"kind": "text"})
    doc = dict(version=1, rotation=90, background="#101826", widgets=[line])
    return doc if row["rotation"] is None else orient.turn(doc, row["rotation"])


class Displays(W.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Displays")
        self.resize(ui.px(620), ui.px(560))
        self.rows = displays.load()
        self.lives = {}
        box = W.QVBoxLayout(self)
        self.help = ui.label("", "hint")
        box.addWidget(self.help)
        self.list = W.QListWidget()
        self.list.setAccessibleName("Displays")
        self.list.currentRowChanged.connect(self.show_row)
        box.addWidget(self.list, 1)
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.free = W.QComboBox()
        self.free.setAccessibleName("Panels not in use yet")
        line.addWidget(self.free, 1)
        self.add_button = self.button(line, "Add this panel", self.add)
        self.scan_button = self.button(line, "Look again", self.look)

        self.frame, body = ui.card("Selected display")
        box.addWidget(self.frame)
        form = W.QFormLayout()
        body.addLayout(form)
        self.name = W.QLineEdit()
        self.name.setMaxLength(40)
        self.name.editingFinished.connect(lambda: self.change(name=self.name.text().strip()))
        form.addRow("Name", self.name)
        self.shows = W.QComboBox()
        self.shows.addItem("The same as the first display", "")
        self.shows.addItem("Its own schedule…", "own")
        self.shows.activated.connect(self.choose)
        form.addRow("Shows", self.shows)
        self.angle = W.QComboBox()
        for value, words in ANGLES:
            self.angle.addItem(words, value)
        self.angle.activated.connect(lambda _: self.change(rotation=self.angle.currentData()))
        form.addRow("Hangs", self.angle)
        self.light = W.QSlider(C.Qt.Orientation.Horizontal)
        self.light.setRange(1, 100)
        self.light.setAccessibleName("Brightness")
        self.light.sliderReleased.connect(lambda: self.send(str(self.light.value())))
        self.schedule = W.QPushButton("Follow schedule")
        self.schedule.setAutoDefault(False)
        self.schedule.clicked.connect(lambda: self.send("auto"))
        line = W.QHBoxLayout()
        line.addWidget(self.light, 1)
        line.addWidget(self.schedule)
        form.addRow("Brightness", line)
        self.private = W.QCheckBox("Always hide private content on this display")
        self.private.clicked.connect(lambda on: self.change(private=on))
        body.addWidget(self.private)
        self.on = W.QCheckBox("In use")
        self.on.clicked.connect(lambda on: self.change(enabled=on))
        body.addWidget(self.on)
        self.note = ui.label("", "muted")
        self.note.setTextFormat(C.Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        body.addWidget(self.note)
        line = W.QHBoxLayout()
        body.addLayout(line)
        self.which = self.button(line, "Show its name on it", self.identify)
        self.again = self.button(line, "Use another panel…", self.reassign)
        self.drop = self.button(line, "Remove", self.remove)
        line.addStretch()
        close = W.QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        box.addWidget(close, 0, C.Qt.AlignmentFlag.AlignRight)
        self.timer = C.QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.watch)
        self.timer.start()
        if displays.outdated():
            self.attempt(lambda: displays.apply(self.rows))
        self.look()

    def button(self, line, words, fn):
        b = W.QPushButton(words)
        b.setAutoDefault(False)
        b.clicked.connect(lambda checked=False: fn())
        line.addWidget(b)
        return b

    def attempt(self, fn):
        try:
            fn()
            return True
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Displays", str(exc))
            return False

    def current(self):
        row = self.list.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def look(self):
        """Compare the settings with what is plugged in."""
        self.panels = adapters.discover()
        used = set()
        for row in self.rows:
            try:
                found = displays.locate(row, self.panels)
                used.add((found.model, found.port))
            except displays.Missing:
                pass
        self.spare = [f for f in self.panels if (f.model, f.port) not in used]
        self.free.clear()
        for f in self.spare:
            self.free.addItem(f"{adapters.ADAPTERS[f.model].name} at USB {f.port}" + (f" · {f.serial}" if f.serial else ""))
        if not self.spare:
            self.free.addItem("No other panel found")
        self.add_button.setEnabled(bool(self.spare) and len(self.rows) < displays.LIMIT and (bool(self.rows) or len(self.panels) > 1))
        self.help.setText(
            "Each display keeps its own panel, even after you plug it in elsewhere."
            if self.rows
            else "Several panels are connected. First choose the one that is your main display."
            if len(self.panels) > 1
            else "Connect a second panel to use two at once. One panel needs no settings here."
        )
        self.watch()
        self.fill()

    def watch(self):
        self.lives = {row["id"]: service.active(onboard.UNIT if row["id"] == displays.MAIN else displays.instance(row["id"])) for row in self.rows if row["enabled"]}
        self.describe()

    def state(self, row):
        if not row["enabled"]:
            return "Off"
        live = self.lives.get(row["id"])
        if not live:
            return "Not running"
        report = service.report(live[0])
        if not report or report["stale"]:
            return "Starting"
        return {"showing": "Showing " + Path(report["page"]).stem, "sleeping": "Asleep", "retrying": report["detail"] or "Not connected"}.get(report["state"], "Starting")

    def describe(self):
        for i, row in enumerate(self.rows[: self.list.count()]):
            self.list.item(i).setText(f"{row['name']}  ·  {self.state(row)}")
        live = bool(self.current() and self.lives.get(self.current()["id"]))
        row = self.current()
        limits = adapters.ADAPTERS[row["model"]].limits() if row else {}
        for w in (self.light, self.schedule):
            w.setEnabled(live and "brightness" not in limits)
            w.setToolTip(limits.get("brightness", ""))
        self.which.setEnabled(live)

    def fill(self, select=None):
        chosen = self.list.currentRow() if select is None else select
        self.list.blockSignals(True)
        self.list.clear()
        for row in self.rows:
            self.list.addItem(row["name"])
        self.list.setCurrentRow(min(max(0, chosen), len(self.rows) - 1))
        self.list.blockSignals(False)
        self.show_row()

    def show_row(self, *_):
        row = self.current()
        self.frame.setVisible(row is not None)
        if row:
            main = row["id"] == displays.MAIN
            self.name.setText(row["name"])
            self.shows.setEnabled(not main)
            self.shows.setItemText(0, "Your usual schedule" if main else "The same as the first display")
            self.shows.setItemText(1, Path(row["profile"]).stem + "  ·  change…" if row["profile"] else "Its own schedule…")
            self.shows.setCurrentIndex(1 if row["profile"] else 0)
            self.angle.setCurrentIndex([a for a, _ in ANGLES].index(row["rotation"]))
            self.private.setChecked(row["private"])
            self.on.setChecked(row["enabled"])
            self.on.setEnabled(not main)
            self.drop.setEnabled(not main or len(self.rows) == 1)
            self.again.setEnabled(bool(self.spare))
            same = [f for f in self.panels if f.model == row["model"]]
            unsure = not row["serial"] or sum(f.serial == row["serial"] for f in same) > 1
            self.note.setText(
                f"This panel has no number of its own, so Scry88 knows it by its socket, USB {row['port']}. Leave it plugged in there."
                if unsure
                else f"Panel {row['serial']}. You can plug it in anywhere."
            )
        self.describe()

    def store(self, rows, select=None):
        """Save and apply. If the services refuse, the earlier settings return."""
        before = displays.load()

        def save():
            displays.check(rows)
            for row in rows:
                if row["enabled"] and row["profile"] and not Path(row["profile"]).is_file():
                    raise ValueError(f"{row['name']}: its schedule file is gone. Choose another one.")
            displays.save(rows)
            try:
                displays.apply(before)
            except (OSError, ValueError):
                displays.save(before)
                raise

        if self.attempt(save):
            self.rows = rows
        self.fill(select)
        C.QTimer.singleShot(900, self.watch)

    def change(self, **values):
        row = self.current()
        if row and any(row[k] != v for k, v in values.items()):
            self.store([{**r, **values} if r is row else r for r in self.rows])

    def choose(self, index):
        row = self.current()
        if index == 0:
            self.change(profile="")
            return
        path = W.QFileDialog.getOpenFileName(self, "Choose schedule", row["profile"] or str(onboard.dashboard().parent), "Schedule (*.scryprofile)")[0]
        if path:
            self.change(profile=str(Path(path).resolve()))
        self.show_row()

    def add(self):
        found = self.spare[self.free.currentIndex()]
        if not self.rows:
            # Nothing starts yet: the settings count from the second display on.
            self.rows = [displays.entry(found, displays.MAIN, "Main display")]
            self.look()
            return
        used = {r["id"] for r in self.rows}
        name = next(n for n in "23456789" if n not in used)
        self.store([*self.rows, displays.entry(found, name, f"Display {name}")], len(self.rows))
        self.look()

    def reassign(self):
        names = [self.free.itemText(i) for i in range(len(self.spare))]
        choice, ok = W.QInputDialog.getItem(self, "Use another panel", "Panel for this display", names, 0, False)
        if ok:
            f = self.spare[names.index(choice)]
            self.change(model=f.model, serial=f.serial, port=f.port)
            self.look()

    def remove(self):
        row = self.current()
        if len(self.rows) == 1:
            self.rows = []
            self.look()
            return
        self.store([r for r in self.rows if r is not row], 0)
        if len(self.rows) == 1 and not displays.path().exists():
            self.rows = []
        self.look()

    def send(self, value):
        live = self.lives.get(self.current()["id"])
        if live:
            self.attempt(lambda: service.send(live[0], value))

    def identify(self):
        """Show each display's name for 15 seconds."""
        row = self.current()

        def show():
            theme.write(service.draft(), card({**row, "rotation": None}))
            service.send(self.lives[row["id"]][0], "preview 15")

        self.attempt(show)
