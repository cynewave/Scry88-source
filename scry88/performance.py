"""Performance section of the Panel page. Measures only while it is open and visible."""

import os
import time

from . import measure, resources, ui
from .qt import C, W

SECONDS = 2
PATIENCE = 5  # Readings without an answer before saying so
ROWS = (
    ("fps", "Pictures per second"),
    ("late", "Skipped pictures"),
    ("rate", "Sent to the panel"),
    ("display", "Display program"),
    ("decoders", "Media decoders"),
    ("window", "This window"),
    ("sensors", "Sensors in use"),
    ("uptime", "Running for"),
    ("reconnects", "Reconnected"),
)
MODES = {
    "eco": "Eco: moving pictures at 8 a second and less sharp, readings every 2 seconds",
    "balanced": "Balanced: 12 a second, readings every second",
    "performance": "Performance: 24 a second, readings twice a second",
}
WAIT = "Measuring…"
NONE = "Not available"
IDLE = "Not running"


def usage(load):
    if load["memory"] is None:
        return NONE
    text = f"{load['memory'] / measure.MIB:.0f} MB memory"
    if load["cpu"] is not None:
        text += f" · {load['cpu']:.1f}% of one processor core"
    return text


def span(seconds):
    minutes = int(seconds) // 60
    days, hours = minutes // 1440, minutes // 60 % 24
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h {minutes % 60} min" if hours else f"{minutes} min" if minutes else "Less than a minute"


def describe(running, simulated, answered, rates, loads):
    """One text for each row. Says plainly when something is not known."""
    texts = {"window": usage(loads["window"])}
    if not running:
        return {key: texts.get(key, IDLE) for key, _ in ROWS}
    texts["display"] = usage(loads["display"])
    texts["decoders"] = usage(loads["decoders"]) if loads["decoders"]["count"] else "None running"
    if loads["decoders"]["count"] > 1:
        texts["decoders"] = f"{loads['decoders']['count']} · " + texts["decoders"]
    if not rates:
        missing = NONE if answered is False else WAIT
        return {key: texts.get(key, missing) for key, _ in ROWS}
    if "fps" not in rates:
        texts["fps"] = texts["rate"] = WAIT
    else:
        texts["fps"] = f"{rates['fps']:.1f}"
        texts["fps"] += (
            f" of {rates['target']}" if rates["target"] > 1 else " · changes with your readings"
        )
        texts["rate"] = f"{rates['rate'] / 1e6:.2f} MB per second"
    if simulated:
        texts["rate"] = "Nothing, this is the simulator"
    shown = rates["pictures"] + rates["late"]
    texts["late"] = f"{rates['late']:,} of {shown:,} since it started"
    texts["sensors"] = str(rates["sensors"])
    texts["uptime"] = span(rates["uptime"])
    n = rates["reconnects"]
    texts["reconnects"] = "Never" if not n else "Once" if n == 1 else f"{n} times"
    return texts


class Performance(W.QWidget):
    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self.timer = C.QTimer(self)
        self.timer.setInterval(SECONDS * 1000)
        self.timer.timeout.connect(self.tick)
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.mode = W.QComboBox()
        self.mode.setAccessibleName("Resource use")
        for key, text in MODES.items():
            self.mode.addItem(text, key)
        self.mode.activated.connect(lambda _: self.choose(mode=self.mode.currentData()))
        box.addWidget(self.mode)
        self.ease = W.QCheckBox("Slow moving pictures down while the computer is busy")
        self.ease.clicked.connect(lambda on: self.choose(ease=on))
        box.addWidget(self.ease)
        self.still = W.QCheckBox("Reduce motion: no fades between dashboards")
        self.still.setToolTip("Also on when animations are off in your desktop's settings")
        self.still.clicked.connect(lambda on: self.choose(still=on))
        box.addWidget(self.still)
        self.show_mode()
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.toggle = W.QPushButton("Show")
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName("Show performance")
        self.toggle.toggled.connect(self.switch)
        line.addWidget(self.toggle)
        create = W.QPushButton("Create report…")
        create.setToolTip("Details that help solve a problem. You see everything before saving")
        create.clicked.connect(self.report)
        line.addWidget(create)
        line.addStretch()
        self.table = W.QWidget()
        grid = W.QGridLayout(self.table)
        grid.setContentsMargins(0, 6, 0, 0)
        grid.setHorizontalSpacing(24)
        grid.setColumnStretch(1, 1)
        self.fields = {}
        for i, (key, title) in enumerate(ROWS):
            grid.addWidget(ui.label(title, "hint"), i, 0)
            field = self.fields[key] = ui.label("")
            field.setTextFormat(C.Qt.TextFormat.PlainText)
            field.setAccessibleName(title)
            grid.addWidget(field, i, 1)
        self.table.hide()
        box.addWidget(self.table)
        self.reset()

    def show_mode(self):
        chosen = resources.load()
        self.mode.setCurrentIndex(self.mode.findData(chosen["mode"]))
        self.ease.setChecked(chosen["ease"])
        self.still.setChecked(chosen["still"])

    def choose(self, **choices):
        def save():
            resources.change(**choices)
            if self.manager.process():
                self.manager.send("reload")

        self.manager.attempt(save)
        self.show_mode()

    def reset(self):
        self.pid = None
        self.asked = 0
        self.rates = measure.Rates()
        self.loads = {key: measure.Load() for key in ("display", "decoders", "window")}

    def switch(self, on):
        self.toggle.setText("Hide" if on else "Show")
        self.toggle.setAccessibleName("Hide performance" if on else "Show performance")
        self.table.setVisible(on)
        self.follow()

    def showEvent(self, event):
        super().showEvent(event)
        self.follow()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.timer.stop()

    def follow(self):
        """Measure only while someone can see it."""
        if self.toggle.isChecked() and self.isVisible():
            if not self.timer.isActive():
                self.reset()
                self.timer.start()
                self.tick()
        else:
            self.timer.stop()

    def measure(self):
        """Read everything once, and ask for the next set of counters."""
        now = time.monotonic()
        pid = self.manager.process()
        if pid != self.pid:
            self.reset()
            self.pid = pid
        report = self.manager.report() if pid else None
        rates = self.rates.read(report.get("counters") if report else None)
        if pid:
            try:
                self.manager.measure()
                self.asked += 1
            except (OSError, ValueError):
                pass
        me = os.getpid()
        # The simulator belongs to this window, but has its own row.
        groups = dict(
            display=[pid] if pid else [],
            decoders=measure.helpers(pid) if pid else [],
            window=[me, *measure.helpers(me, skip=(pid,))],
        )
        loads = {key: self.loads[key].read(pids, now) for key, pids in groups.items()}
        return rates, loads

    def tick(self):
        if self.window().isMinimized():
            return
        rates, loads = self.measure()
        texts = describe(
            bool(self.pid),
            self.manager.simulated(),
            None if self.asked < PATIENCE else False,
            rates,
            loads,
        )
        for key, text in texts.items():
            if self.fields[key].text() != text:
                self.fields[key].setText(text)

    def report(self):
        from . import diagnostics

        cursor = C.Qt.CursorShape.WaitCursor
        W.QApplication.setOverrideCursor(cursor)
        try:
            manager = self.manager
            text = diagnostics.collect(
                path=manager.live[1] if manager.attached() else manager.path.text(),
                report=manager.report() if manager.process() else None,
                pid=manager.process(),
                simulated=manager.simulated(),
                rates=self.rates.last,
            )
        finally:
            W.QApplication.restoreOverrideCursor()
        dialog = Report(text, self)
        dialog.exec()
        dialog.deleteLater()


class Report(W.QDialog):
    """Shows the whole report. It goes nowhere unless the user copies or saves it."""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scry88 report")
        self.resize(ui.px(640), ui.px(560))
        box = W.QVBoxLayout(self)
        note = ui.label(
            "This is everything in the report. It has no file names, labels, terminal text, "
            "pictures or computer name. Nothing is sent. Save or copy it to share it yourself.",
            "hint",
        )
        note.setWordWrap(True)
        box.addWidget(note)
        self.text = W.QPlainTextEdit(text)
        self.text.setReadOnly(True)
        self.text.setTabChangesFocus(True)
        self.text.setAccessibleName("Report contents")
        box.addWidget(self.text, 1)
        self.message = ui.label("", "hint")
        line = W.QHBoxLayout()
        box.addLayout(line)
        line.addWidget(self.message, 1)
        for name, fn in (("Copy", self.copy), ("Save…", self.save), ("Close", self.reject)):
            b = W.QPushButton(name)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            line.addWidget(b)

    def copy(self):
        W.QApplication.clipboard().setText(self.text.toPlainText())
        self.message.setText("Copied")

    def save(self):
        path = W.QFileDialog.getSaveFileName(
            self, "Save report", "scry88-report.txt", "Text (*.txt)"
        )[0]
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text.toPlainText())
        except OSError as exc:
            W.QMessageBox.warning(self, "Scry88", str(exc))
        else:
            self.message.setText("Saved")
