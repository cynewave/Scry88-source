"""Window for data from other programs and for optional online sources."""

import json
import sys
import time
from datetime import datetime

from . import devices, feeds, online, ui, vault
from .qt import C, W

HELP = {
    "weather": "Weather comes from Open-Meteo.com, free for personal use. Only the rough location you enter is sent, to about 10 km.",
    "home": "Create a long-lived access token on your profile page in Home Assistant. Use a user without administrator rights if you can.",
    "printer": "Create an application key in OctoPrint's settings.",
    "ups": "Needs Network UPS Tools (NUT) on this computer or in your home network.",
    "server": "Shows whether a web page answers, and how fast. Its content is not read.",
}
EXAMPLES = {"home": "http://homeassistant.local:8123", "printer": "http://octopi.local", "ups": "nut://127.0.0.1", "server": "https://example.org"}


class Source(W.QDialog):
    """Add or change one source. Nothing is contacted before Test or Turn on."""

    def __init__(self, parent, source=None):
        super().__init__(parent)
        self.old = source
        self.setWindowTitle("Change source" if source else "Add a source")
        self.setMinimumWidth(ui.px(480))
        box = W.QVBoxLayout(self)
        form = self.form = W.QFormLayout()
        box.addLayout(form)
        self.kind = W.QComboBox()
        for key, (name, *_) in online.KINDS.items():
            self.kind.addItem(name, key)
        form.addRow("What", self.kind)
        self.address = W.QLineEdit()
        self.address.setMaxLength(200)
        form.addRow("Address", self.address)
        self.key = W.QLineEdit()
        self.key.setMaxLength(1000)
        self.key.setEchoMode(W.QLineEdit.EchoMode.Password)
        form.addRow("Key", self.key)
        self.name = W.QLineEdit("ups")
        self.name.setMaxLength(40)
        form.addRow("UPS name", self.name)
        self.entities = W.QPlainTextEdit()
        self.entities.setPlaceholderText("sensor.kitchen_temperature\nlight.desk")
        self.entities.setTabChangesFocus(True)
        self.entities.setFixedHeight(ui.px(96))
        form.addRow("Entities", self.entities)
        self.place = W.QWidget()
        line = W.QHBoxLayout(self.place)
        line.setContentsMargins(0, 0, 0, 0)
        self.lat, self.lon = W.QDoubleSpinBox(), W.QDoubleSpinBox()
        for field, words, most in ((self.lat, "Latitude", 90), (self.lon, "Longitude", 180)):
            field.setDecimals(1)
            field.setSingleStep(0.1)
            field.setRange(-most, most)
            field.setAccessibleName(words)
            field.valueChanged.connect(self.describe)
            line.addWidget(ui.label(words))
            line.addWidget(field)
        line.addStretch()
        form.addRow("Rough location", self.place)
        self.every = W.QSpinBox()
        self.every.setMaximum(86400)
        self.every.setSuffix(" seconds")
        form.addRow("Ask every", self.every)
        self.help = ui.label("", "hint")
        box.addWidget(self.help)
        self.goes = ui.label("")
        self.goes.setTextFormat(C.Qt.TextFormat.PlainText)
        self.goes.setWordWrap(True)
        box.addWidget(self.goes)
        self.result_words = ui.label("", "muted")
        self.result_words.setTextFormat(C.Qt.TextFormat.PlainText)
        self.result_words.setWordWrap(True)
        box.addWidget(self.result_words)
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.test_button = W.QPushButton("Test")
        self.test_button.setAutoDefault(False)
        self.test_button.clicked.connect(self.test)
        line.addWidget(self.test_button)
        line.addStretch()
        self.go = W.QPushButton("Turn on")
        self.go.setAutoDefault(False)
        self.go.clicked.connect(self.accept)
        line.addWidget(self.go)
        cancel = W.QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        line.addWidget(cancel)
        self.child = C.QProcess(self)
        self.child.finished.connect(self.tested)
        self.child.errorOccurred.connect(lambda *_: self.tested())
        self.kind.currentIndexChanged.connect(self.choose)
        for signal in (self.address.textChanged, self.key.textChanged, self.name.textChanged, self.entities.textChanged, self.every.valueChanged):
            signal.connect(self.describe)
        if source:
            self.kind.setCurrentIndex(self.kind.findData(source["kind"]))
            self.kind.setEnabled(False)
        self.choose()
        if source:
            self.address.setText(source["address"])
            self.every.setValue(source["interval"])
            if source["kind"] == "weather":
                self.lat.setValue(source["items"][0])
                self.lon.setValue(source["items"][1])
            elif source["kind"] == "ups":
                self.name.setText(source["items"][0])
            else:
                self.entities.setPlainText("\n".join(source["items"]))
            self.describe()

    def choose(self):
        kind = self.kind.currentData()
        _, least, usual, key = online.KINDS[kind]
        for field, used in ((self.address, kind != "weather"), (self.key, key), (self.name, kind == "ups"), (self.entities, kind == "home"), (self.place, kind == "weather")):
            field.setVisible(used)
            self.form.labelForField(field).setVisible(used)
        self.address.setPlaceholderText(EXAMPLES.get(kind, ""))
        self.key.setPlaceholderText("Kept. Enter one only to replace it" if self.old else "")
        self.every.setMinimum(least)
        self.every.setValue(usual)
        self.help.setText(HELP[kind])
        self.describe()

    def source(self):
        kind = self.kind.currentData()
        items = []
        if kind == "weather":
            if not self.lat.value() and not self.lon.value():
                raise ValueError("Enter your rough location first. One decimal is enough, and stays about 10 km vague.")
            items = [round(self.lat.value(), 1), round(self.lon.value(), 1)]
        elif kind == "home":
            items = self.entities.toPlainText().split()
        elif kind == "ups":
            items = [self.name.text().strip()]
        if self.old:
            name = self.old["id"]
        else:
            used = {s["id"] for s in online.load()}
            name = next((n for n in (kind, *(f"{kind}-{i}" for i in range(2, 10))) if n not in used), None)
            if name is None:
                raise ValueError("You already have nine of these.")
        address = online.WEATHER if kind == "weather" else online.address(self.address.text(), ("nut",) if kind == "ups" else ("http", "https"))
        return online.check(dict(id=name, kind=kind, address=address, interval=self.every.value(), items=items, enabled=True))

    def describe(self, *_):
        try:
            source = self.source()
            words = online.explain(source)
            if source["address"].startswith("http://") and online.KINDS[source["kind"]][3]:
                words += " This address is not encrypted, so it only works inside your home network."
            ok = not online.KINDS[source["kind"]][3] or bool(self.key.text().strip() or self.old)
        except ValueError as exc:
            words, ok = str(exc), False
        self.goes.setText(words)
        self.go.setEnabled(ok)
        self.test_button.setEnabled(ok and self.child.state() == C.QProcess.ProcessState.NotRunning)

    def test(self):
        self.result_words.setText("Asking…")
        self.test_button.setEnabled(False)
        self.child.start(sys.executable, ["-I", str(devices.LAUNCH), "try-source"])
        # Through a pipe: other programs could read arguments.
        self.child.write(json.dumps({"source": self.source(), "key": self.key.text().strip()}).encode())
        self.child.closeWriteChannel()

    def tested(self, *_):
        try:
            answer = json.loads(bytes(self.child.readAllStandardOutput().data()))
        except ValueError:
            answer = {"problem": "The test did not finish"}
        if "problem" in answer:
            self.result_words.setText("Not working: " + answer["problem"])
        else:
            data = answer["data"]
            found = [f"{r.get('name', r['id'])}: " + (feeds.shown(r["value"], r.get("unit", "")) + ("%" if r.get("unit") == "%" and not isinstance(r["value"], str) else "") if "value" in r else r["error"]) for r in data.get("values", [])]
            found += [f"{r.get('name', r['id'])}: {feeds.STATES[r['state']]}" for r in data.get("jobs", [])]
            self.result_words.setText("Works. " + (", ".join(found) or "Nothing to show right now"))
        self.describe()

    def done(self, result):
        self.child.blockSignals(True)
        if self.child.state() != C.QProcess.ProcessState.NotRunning:
            self.child.kill()
            self.child.waitForFinished(1000)
        super().done(result)


class Data(W.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Data from other programs")
        self.resize(ui.px(600), ui.px(560))
        box = W.QVBoxLayout(self)

        frame, body = ui.card("Programs on this computer")
        box.addWidget(frame, 1)
        body.addWidget(ui.label("Programs can offer readings and jobs to Scry88. Tick the ones you want to see. They cannot change anything here.", "hint"))
        self.programs = W.QListWidget()
        self.programs.setAccessibleName("Programs that offer data")
        self.programs.itemChanged.connect(self.ticked)
        body.addWidget(self.programs, 1)

        frame, body = ui.card("Online and home sources")
        box.addWidget(frame, 1)
        body.addWidget(ui.label("Nothing here is on until you add it. Scry88 then contacts only that address. Keys stay in your desktop's password store.", "hint"))
        self.sources = W.QListWidget()
        self.sources.setAccessibleName("Online and home sources")
        self.sources.itemChanged.connect(self.switched)
        self.sources.currentRowChanged.connect(self.enable)
        self.sources.itemDoubleClicked.connect(lambda *_: self.change())
        body.addWidget(self.sources, 1)
        line = W.QHBoxLayout()
        body.addLayout(line)
        self.buttons = []
        for words, fn in (("Add…", self.add), ("Change…", self.change), ("Remove", self.remove)):
            b = W.QPushButton(words)
            b.setAutoDefault(False)
            b.clicked.connect(lambda checked=False, f=fn: f())
            line.addWidget(b)
            self.buttons.append(b)
        line.addStretch()
        close = W.QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        box.addWidget(close, 0, C.Qt.AlignmentFlag.AlignRight)
        self.timer = C.QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.fill)
        self.timer.start()
        self.shown = None
        self.fill()
        if online.outdated():
            # After an update, the service moves to this version.
            self.attempt(online.apply)

    def attempt(self, fn):
        try:
            fn()
            return True
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Data from other programs", str(exc))
            return False

    def rows(self):
        mine = online.load()
        names = {s["id"] for s in mine}
        trusted, found = feeds.allowed(), feeds.offered()
        programs = []
        for name in sorted((set(found) | trusted) - names):
            data = found.get(name)
            if data is None:
                words = "Not running"
            elif isinstance(data, str):
                words = "Cannot be read: " + data
            else:
                count = len(data.get("values", [])) + len(data.get("jobs", []))
                words = "Reports a problem" if data.get("error") else feeds.STALE if feeds.old(data) else "1 entry" if count == 1 else f"{count} entries"
                if data.get("name", name) != name:
                    words = f"{data['name']} · {words}"
            programs.append((name, f"{name}  ·  {words}", name in trusted))
        said, sources = online.states(), []
        for s in mine:
            state = said.get(s["id"])
            words = "Off" if not s["enabled"] else "Starting…" if not state else state["problem"] or "Working, last answer at " + datetime.fromtimestamp(state["when"]).strftime("%H:%M")
            sources.append((s["id"], f"{online.title(s)}  ·  {words}", s["enabled"]))
        return programs, sources

    def fill(self):
        now = self.rows()
        if now == self.shown:
            return
        self.shown = now
        for box, rows, none in ((self.programs, now[0], "No program offers data right now."), (self.sources, now[1], "None")):
            chosen = box.currentRow()
            box.blockSignals(True)
            box.clear()
            for name, words, on in rows:
                item = W.QListWidgetItem(words, box)
                item.setData(C.Qt.ItemDataRole.UserRole, name)
                item.setFlags(item.flags() | C.Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(C.Qt.CheckState.Checked if on else C.Qt.CheckState.Unchecked)
            if not rows:
                W.QListWidgetItem(none, box).setFlags(C.Qt.ItemFlag.NoItemFlags)
            box.setCurrentRow(min(chosen, len(rows) - 1))
            box.blockSignals(False)
        self.enable()

    def enable(self, *_):
        for b in self.buttons[1:]:
            b.setEnabled(self.current() is not None)

    def current(self):
        item = self.sources.currentItem()
        name = item.data(C.Qt.ItemDataRole.UserRole) if item else None
        return next((s for s in online.load() if s["id"] == name), None)

    def ticked(self, item):
        name, on = item.data(C.Qt.ItemDataRole.UserRole), item.checkState() == C.Qt.CheckState.Checked
        self.attempt(lambda: feeds.allow(name, on))
        self.shown = None
        C.QTimer.singleShot(0, self.fill)

    def switched(self, item):
        name, on = item.data(C.Qt.ItemDataRole.UserRole), item.checkState() == C.Qt.CheckState.Checked
        source = next((s for s in online.load() if s["id"] == name), None)
        if source:
            self.store({**source, "enabled": on})
        self.shown = None
        C.QTimer.singleShot(0, self.fill)

    def store(self, source, gone=False):
        """Save one source and let its service follow. A failure puts the old settings back."""
        before, trusted = online.load(), source["id"] in feeds.allowed()
        after = [s for s in before if s["id"] != source["id"]] if gone else [source if s["id"] == source["id"] else s for s in before]
        if not gone and source["id"] not in {s["id"] for s in before}:
            after.append(source)
        on = source["enabled"] and not gone

        def save():
            feeds.allow(source["id"], on)
            online.save(after)
            try:
                online.apply()
            except (OSError, ValueError):
                feeds.allow(source["id"], trusted)
                online.save(before)
                raise
            if not on:
                feeds.erase(source["id"])

        return self.attempt(save)

    def wait(self, seconds):
        """Keep the window alive while the desktop asks for its password."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            W.QApplication.processEvents(C.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents, 50)

    def edit(self, old=None):
        box = Source(self, old)
        if box.exec():
            source, key = box.source(), box.key.text().strip()

            def keep():
                with vault.Vault(self.wait) as store:
                    if key:
                        store.put(source["id"], source["address"], key)
                    elif not store.get(source["id"], source["address"]):
                        raise ValueError("The address changed, so enter its key again.")

            if not online.KINDS[source["kind"]][3] or self.attempt(keep):
                self.store(source)
        box.deleteLater()
        self.shown = None
        self.fill()

    def add(self):
        if len(online.load()) >= online.SOURCES:
            W.QMessageBox.information(self, "Data from other programs", f"You already have {online.SOURCES} sources. Remove one first.")
            return
        self.edit()

    def change(self):
        if source := self.current():
            self.edit(source)

    def remove(self):
        source = self.current()
        if source and self.store(source, gone=True) and online.KINDS[source["kind"]][3]:
            def forget():
                with vault.Vault(self.wait) as store:
                    store.drop(source["id"])

            self.attempt(forget)
        self.shown = None
        self.fill()
