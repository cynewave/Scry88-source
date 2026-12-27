"""Device page and tray for the desktop workspace."""

import json
import sys
import time
from datetime import datetime
from pathlib import Path


from . import alerting, devices, displays, onboard, performance, privacy, profile, safety, service, ui, units, version
from .qt import C, Signal, W


def title(page):
    return Path(page).stem if page else ""


def describe(report, simulated=False):
    """A short label, its color, and one full sentence."""
    if report is None:
        return "Panel running", ui.TEAL, "Running in the background"
    page, level = title(report["page"]), report["level"]
    if report.get("stale"):
        return (
            "No response",
            ui.AMBER,
            "The program that draws your panel has stopped responding. Turn the background display off and on, or restart your computer",
        )
    if report["state"] == "sleeping":
        return (
            "Screen off",
            ui.BLUE,
            "The screen is off because your desktop is asleep"
            if report["detail"] == "desktop"
            else "The screen is off to keep private content hidden"
            if report["detail"] == "private"
            else "The screen is off",
        )
    if report["state"] == "retrying":
        return "Reconnecting", ui.AMBER, "Cannot reach the panel. Trying again"
    if report["state"] == "starting":
        return "Starting", ui.BLUE, "Starting"
    if report.get("safe"):
        return (
            "Safe mode",
            ui.AMBER,
            "Safe mode. Your dashboard could not be opened, so a simple one is showing"
            if report["safe"] == "damaged"
            else "Safe mode. Your dashboard stopped the display program several times, so a simple one is showing",
        )
    hidden = {
        "chosen": "because you chose to",
        "locked": "because your screen is locked",
        "unknown": "because Scry88 cannot tell if your screen is locked",
    }.get(report.get("private"))
    if hidden:
        return "Private", ui.AMBER, f"Private content is hidden {hidden}"
    text = f"Showing {page}"
    if report.get("reason") == "manual":
        text += ", because you chose it for a while"
    elif report.get("reason") == "rule":
        text += f", because {report.get('why')}"
    elif report["scheduled"]:
        text += ", as scheduled for this time"
    if level is not None and level < 100:
        text += f" at {level}% brightness"
    if simulated:
        return "Simulator", ui.BLUE, text + ", in the simulator only"
    return "Panel live", ui.TEAL, text


def plain(report):
    """A report without its counters, which change every time."""
    return {k: v for k, v in report.items() if k != "counters"} if report else report


class Manager(W.QWidget):
    refreshed = Signal()
    reported = Signal()

    def __init__(self, workspace=None):
        super().__init__()
        self.workspace = workspace
        self.live = None
        self.latest = self.told = None
        self.heard = 0
        self.seen = set()
        self.previous_profile = None
        self.listed = None
        self.known = []
        self.setWindowTitle("Scry88")
        self.resize(610, 410)
        self.child = C.QProcess(self)
        self.child.readyReadStandardOutput.connect(self.receive)
        self.child.readyReadStandardError.connect(self.drain)
        self.child.finished.connect(self.finished)
        self.child.errorOccurred.connect(self.failed)
        self.last_error = ""
        self.reported_level = None
        self.quitting = False
        self.prefs = devices.preferences()
        page = W.QVBoxLayout(self)
        page.setContentsMargins(24, 18, 24, 18)
        page.setSpacing(14)

        def button(line, label, fn):
            b = W.QPushButton(label)
            b.clicked.connect(lambda: self.attempt(fn))
            line.addWidget(b)
            return b

        def section(title):
            frame, body = ui.card(title)
            frame.setMaximumWidth(ui.px(860))
            page.addWidget(frame)

            def row():
                line = W.QHBoxLayout()
                line.setSpacing(8)
                body.addLayout(line)
                return line

            return body, row

        def group(name):
            page.addSpacing(10)
            page.addWidget(ui.label(name, "group"))

        top = W.QHBoxLayout()
        page.addLayout(top)
        top.addWidget(ui.label("Panel", "page"))
        top.addStretch()
        from . import findsetting
        top.addWidget(findsetting.button(self))
        if workspace:
            button(top, "Setup…", workspace.setup)

        outer, row = section("Connection")
        self.hardware = ui.label("", "hint")
        outer.addWidget(self.hardware)
        line = row()
        self.outputs = W.QComboBox()
        self.outputs.setAccessibleName("Where to show dashboards")
        line.addWidget(self.outputs, 1)
        button(line, "Check again", self.refresh)
        self.several = button(line, "Displays…", self.displays)

        outer, row = section("Now showing")
        self.status = W.QLabel("Stopped")
        self.status.setWordWrap(True)
        self.status.setTextFormat(C.Qt.TextFormat.PlainText)
        outer.addWidget(self.status)
        self.rescue = W.QWidget()
        line = W.QHBoxLayout(self.rescue)
        line.setContentsMargins(0, 0, 0, 0)
        self.retry_button = button(
            line, "Try my dashboard again", lambda: self.send("reload")
        )
        self.restore_button = button(line, "Restore last working version…", self.restore)
        line.addStretch()
        self.rescue.hide()
        outer.addWidget(self.rescue)
        line = row()
        self.path = W.QLineEdit(self.prefs["profile"])
        self.path.setPlaceholderText("Choose a schedule file")
        self.path.setAccessibleName("Schedule file")
        line.addWidget(self.path, 1)
        self.browse = button(line, "Browse…", self.choose)
        line = row()
        self.start_button = button(line, "Start", self.start)
        self.reload_button = button(line, "Refresh panel", lambda: self.send("reload"))
        self.stop_button = button(line, "Stop", self.stop)
        line.addStretch()
        if workspace:
            button(line, "Edit schedule", workspace.edit_profile)

        outer, row = section("Brightness")
        line = row()
        self.slider = W.QSlider(C.Qt.Orientation.Horizontal)
        self.slider.setRange(1, 100)
        self.slider.setAccessibleName("Brightness")
        self.level = W.QSpinBox()
        self.level.setRange(1, 100)
        self.level.setSuffix("%")
        self.level.setAccessibleName("Brightness percentage")
        self.slider.valueChanged.connect(self.level.setValue)
        self.level.valueChanged.connect(self.slider.setValue)
        self.level.setValue(70)
        line.addWidget(self.slider, 1)
        line.addWidget(self.level)
        self.buttons = [button(line, "Set", lambda: self.send(str(self.level.value())))]
        line = row()
        self.buttons += [
            button(line, "Turn screen off", lambda: self.send("0")),
            button(line, "Turn screen on", self.wake),
            button(line, "Follow schedule", lambda: self.send("auto")),
        ]
        line.addStretch()
        outer.addWidget(
            ui.label(
                "Your choice lasts until you select Follow schedule or the panel restarts. Off shows black at the lowest brightness.",
                "hint",
            )
        )

        outer, row = section("Show another dashboard for a while")
        line = row()
        self.choice = W.QComboBox()
        self.choice.setAccessibleName("Dashboard to show")
        self.choice.setMinimumContentsLength(18)
        line.addWidget(self.choice, 1)
        self.minutes = W.QSpinBox()
        self.minutes.setRange(1, 1440)
        self.minutes.setValue(30)
        self.minutes.setSuffix(" minutes")
        self.minutes.setAccessibleName("How long to show it")
        line.addWidget(self.minutes)
        self.show_button = button(line, "Show", self.show_choice)
        self.auto_button = button(line, "Back to automatic", lambda: self.send("show auto"))
        outer.addWidget(
            ui.label("Goes ahead of set times and switching rules, then ends by itself.", "hint")
        )

        outer, row = section("Alerts")
        self.alerts = ui.label("", "hint")
        self.alerts.setTextFormat(C.Qt.TextFormat.PlainText)
        self.alerts.setWordWrap(True)
        outer.addWidget(self.alerts)
        line = row()
        self.dismiss_button = button(line, "Dismiss", lambda: self.send("dismiss"))
        self.dismiss_button.setToolTip("Hides the banner. The alert can return after it clears")
        if workspace:
            button(line, "Edit alerts…", workspace.edit_alerts)
        button(line, "History…", lambda: alerting.History(self).exec())
        line.addStretch()

        from . import shield

        group("Privacy and screen")
        outer, row = section("Privacy")
        self.privacy = shield.Privacy(self, self.preview_privacy)
        outer.addWidget(self.privacy)

        outer, row = section("Screen care")
        self.care = shield.Care(self)
        outer.addWidget(self.care)

        group("Extras")
        outer, row = section("Timers and reminders")
        line = row()
        button(line, "Open…", self.timers)
        line.addStretch()

        outer, row = section("Data from other programs")
        outer.addWidget(ui.label("Show jobs, containers, weather, Home Assistant and more. Off until you choose something.", "hint"))
        line = row()
        button(line, "Open…", self.connections)
        line.addStretch()

        outer, row = section("Backups")
        outer.addWidget(
            ui.label("Scry88 keeps earlier versions of your schedule and dashboards when you save.", "hint")
        )
        line = row()
        button(line, "Backups…", self.backups)
        button(line, "Check dashboards…", self.checkup)
        line.addStretch()

        group("Settings")
        outer, row = section("Performance")
        self.performance = performance.Performance(self)
        outer.addWidget(self.performance)

        outer, row = section("Clock and temperature")
        line = row()
        from .welcome import unit_fields

        self.clock, self.heat = unit_fields(units.load())
        for field in (self.clock, self.heat):
            line.addWidget(field)
            field.activated.connect(lambda *_: self.attempt(self.save_units))
        line.addStretch()

        outer, row = section("When I log in")
        self.background = W.QCheckBox(
            "Show my dashboard on the panel, even when this window is closed"
        )
        self.background.clicked.connect(
            lambda checked: self.attempt(lambda: self.set_background(checked))
        )
        outer.addWidget(self.background)
        self.login = W.QCheckBox("Open Scry88 in the system tray")
        self.login.setChecked(devices.login_enabled())
        self.login.clicked.connect(self.login_changed)
        outer.addWidget(self.login)
        self.resume = W.QCheckBox("Also start the schedule from the tray")
        self.resume.setChecked(
            bool(self.prefs.get("resume")) and self.login.isChecked()
        )
        self.resume.setEnabled(self.login.isChecked() and not self.attached())
        self.resume.clicked.connect(self.configure_resume)
        outer.addWidget(self.resume)
        self.about = ui.label("Scry88 " + version(), "hint")
        self.about.setTextInteractionFlags(
            C.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        page.addWidget(self.about)
        page.addStretch()
        self.icon = W.QSystemTrayIcon(self)
        artwork = ui.app_icon()
        self.icon.setIcon(artwork)
        self.setWindowIcon(artwork)
        self.menu = W.QMenu(self)
        self.tray_controls = []
        for label, fn in [
            ("Design", lambda: self.navigate("design")),
            ("Schedule", lambda: self.navigate("playback")),
            ("Panel", self.reveal),
            ("Start", self.start),
            ("Turn screen off", lambda: self.send("0")),
            ("Turn screen on", self.wake),
            ("Follow schedule", lambda: self.send("auto")),
            ("Refresh panel", lambda: self.send("reload")),
            ("Hide private content", self.toggle_privacy),
            ("Hide terminal", self.hide_terminal),
            ("Stop", self.stop),
            ("Quit", self.quit),
        ]:
            action = self.menu.addAction(label)
            action.triggered.connect(lambda checked=False, fn=fn: self.attempt(fn))
            if label == "Hide terminal":
                self.terminal_action = action
                action.setVisible(False)
            elif label == "Hide private content":
                self.privacy_action = action
                action.setCheckable(True)
            elif label not in ("Design", "Schedule", "Panel", "Quit"):
                self.tray_controls.append(action)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(
            lambda reason: (
                self.reveal()
                if reason == W.QSystemTrayIcon.ActivationReason.Trigger
                else None
            )
        )
        self.icon.setToolTip("Scry88 · Stopped")
        if self.icon.isSystemTrayAvailable():
            self.icon.show()
        self.show_privacy()
        self.refresh()
        self.outputs.currentIndexChanged.connect(self.output_changed)
        self.set_running(False)
        self.login_summary()

    def hide_terminal(self):
        if self.workspace:
            self.workspace.hide_terminal()

    def active(self):
        return self.child.state() != C.QProcess.ProcessState.NotRunning

    def process(self):
        """The program that draws the panel or the simulator, or 0."""
        if self.attached():
            return self.live[0]
        return self.child.processId() if self.active() else 0

    def measure(self):
        """Ask for one set of counters, without touching the status text."""
        if self.attached():
            service.send(self.live[0], "measure")
        elif self.child.state() == C.QProcess.ProcessState.Running:
            self.child.write(b"measure\n")

    def simulated(self):
        return self.active() and not self.outputs.currentData()

    def report(self):
        if self.attached():
            return service.report(self.live[0])
        if not (self.latest and self.active()):
            return None
        stale = time.monotonic() - self.heard > service.STALE
        return self.latest | {"stale": stale}

    def watch(self):
        """Notice a panel that started, stopped or changed what it shows."""
        if self.workspace and not self.active():
            found = service.channels()
            if found != self.seen:
                self.seen = found
                self.refresh()
        # The command line can change it too, and the lock may answer a little later.
        if self.privacy.watch or privacy.load() != self.policy:
            self.show_privacy()
        report = plain(self.report())
        if report != self.told:
            self.told = report
            self.show_report()

    def restore(self):
        path = Path(self.live[1])
        good = safety.saved(path)
        names = safety.changes(path)
        if not names:
            raise ValueError("There is no different working version to restore.")
        when = datetime.fromtimestamp(good["when"]).strftime("%d %B, %H:%M")
        choice = W.QMessageBox.StandardButton
        if (
            W.QMessageBox.question(
                self,
                "Restore last working version",
                f"Restore the version that worked on {when}? This replaces:\n\n"
                + "\n".join(names)
                + "\n\nScry88 keeps a copy of the current files.",
                choice.Yes | choice.Cancel,
                choice.Cancel,
            )
            != choice.Yes
        ):
            return
        kept = safety.restore(path)
        self.send("reload")
        W.QMessageBox.information(
            self,
            "Restored",
            f"Your last working dashboard is back.\n\nThe replaced files are in:\n{kept}",
        )

    def show_privacy(self):
        self.policy = policy = privacy.load()
        self.privacy.show_policy(policy)
        self.care.show_policy(policy)
        self.privacy_action.setChecked(policy["now"])

    def toggle_privacy(self):
        """Works from the tray and the keyboard, whether or not a panel is running."""
        now = not privacy.load()["now"]
        try:
            privacy.change(now=now)
        finally:
            self.show_privacy()
        return now

    def preview_privacy(self):
        from . import shield

        file = self.running_file()
        if not file or not Path(file).is_file():
            raise ValueError("Send a dashboard to the panel or choose a schedule first.")
        shield.Preview(self, file).exec()

    def schedule(self):
        file = Path(self.running_file() or devices.config() / "scry88/dashboard.scryprofile")
        if not file.is_file():
            raise ValueError("Send a dashboard to the panel or choose a schedule first.")
        return file.resolve()

    def changed_files(self, names):
        if self.workspace:
            self.workspace.restored(names)
        elif self.active():
            self.send("reload")

    def timers(self):
        from . import reminding

        reminding.Timers(self).exec()

    def displays(self):
        from . import screens

        screens.Displays(self).exec()
        self.refresh()

    def connections(self):
        from . import connect

        connect.Data(self).exec()
        editor = getattr(self.workspace, "editor", None)
        if editor:
            # New readings appear in the widget wizard and the sensor list.
            editor.sensors.discover()

    def backups(self):
        from . import history

        history.Backups(self, self.schedule(), self.changed_files).exec()

    def checkup(self):
        from . import backup, history, render

        root = self.schedule()
        names = render.Sensors().names
        history.Checkup(
            self, backup.current(root), root, names, swapped=lambda: self.changed_files([root.name])
        ).exec()

    def running_file(self):
        return self.live[1] if self.attached() else self.path.text()

    def show_choices(self):
        """List the dashboards of the running schedule. Their order is the message."""
        report = self.report() if self.attached() or self.active() else None
        # A panel program from before this feature does not give a reason.
        ready = bool(report and not report["stale"] and "reason" in report and not report.get("safe"))
        names = []
        if ready:
            try:
                file = Path(self.running_file())
                stamp = str(file), file.stat().st_mtime_ns
                if stamp != self.listed:
                    self.known = profile.layouts(profile.read(file))
                    self.listed = stamp
                names = self.known
            except safety.ERRORS:
                self.listed = None
        if [self.choice.itemData(i) for i in range(self.choice.count())] != names:
            self.choice.clear()
            for name in names:
                self.choice.addItem(title(name), name)
        for field in (self.choice, self.minutes, self.show_button):
            field.setEnabled(bool(names))
        self.auto_button.setEnabled(ready and report["reason"] == "manual")

    def show_choice(self):
        name = self.choice.currentData()
        names = profile.layouts(profile.read(self.running_file()))
        if name in names:
            self.send(f"show {names.index(name)} {self.minutes.value()}")

    def show_alerts(self):
        self.show_choices()
        report = self.report() if self.attached() or self.active() else None
        found = report.get("alerts", []) if report and not report["stale"] else []
        self.alerts.setText(
            "\n".join(a["name"] + (" (dismissed)" if a["dismissed"] else "") for a in found)
            or "No alerts right now."
        )
        self.dismiss_button.setEnabled(any(not a["dismissed"] for a in found))

    def show_report(self):
        self.show_alerts()
        self.rescue.hide()
        if not (self.attached() or self.active()):
            return
        report = self.report()
        text = describe(report, self.simulated())[2]
        safe = bool(report and report.get("safe"))
        if report and report["problem"]:
            text += (
                f". The problem: {report['problem']}"
                if safe
                else f". The last update was refused: {report['problem']}"
            )
        self.rescue.setVisible(safe)
        if safe:
            self.restore_button.setEnabled(bool(safety.changes(self.live[1])))
        self.status.setText(text)
        self.icon.setToolTip("Scry88 · " + text)
        level = report["level"] if report else None
        if level != self.reported_level and not self.slider.isSliderDown() and not self.level.hasFocus():
            # Follow the panel, but never overwrite a level that is still being chosen.
            self.reported_level = level
            if level:
                self.level.setValue(level)

    def navigate(self, page):
        if self.workspace:
            self.workspace.reveal(page)

    def reveal(self):
        if self.workspace:
            self.navigate("manager")
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def attempt(self, fn):
        try:
            fn()
        except safety.ERRORS as exc:
            self.reveal()
            W.QMessageBox.warning(self, "Scry88", str(exc))

    def refresh(self):
        if self.child.state() != C.QProcess.ProcessState.NotRunning:
            return
        port = self.outputs.currentData()
        self.outputs.blockSignals(True)
        self.outputs.clear()
        known = self.live
        self.live = service.active() if self.workspace else None
        if self.live and not known:
            # The panel started after this window opened. Follow it.
            port = "@service"
        if self.live:
            self.outputs.addItem(
                "Your panel, running in the background  ·  USB " + self.live[2], "@service"
            )
        self.outputs.addItem("Simulator, without a panel", "")
        self.busy = set()
        self.panels = devices.discover()
        for key, node, state in self.panels:
            if state == "Interface in use":
                self.busy.add(key)
            self.outputs.addItem(f"Lian Li 8.8  ·  USB {key}  ·  {state}", key)
        self.outputs.setCurrentIndex(
            max(0, self.outputs.findData(port if port is not None else "@service"))
        )
        self.outputs.blockSignals(False)
        self.output_changed()
        self.refreshed.emit()

    def load_units(self):
        chosen = units.load()
        self.clock.setCurrentIndex(self.clock.findData(chosen["clock"]))
        self.heat.setCurrentIndex(self.heat.findData(chosen["fahrenheit"]))

    def save_units(self):
        units.save(self.clock.currentData(), self.heat.currentData())
        if self.attached() or self.child.state() == C.QProcess.ProcessState.Running:
            self.send("reload")

    def set_background(self, enabled):
        try:
            if enabled:
                if not onboard.dashboard().exists():
                    raise ValueError("Run Setup first to create your dashboard.")
                if self.child.state() != C.QProcess.ProcessState.NotRunning:
                    raise ValueError("Stop the panel first.")
                onboard.enable()
            else:
                onboard.disable()
        finally:
            C.QTimer.singleShot(900, self.refresh)

    def describe_output(self):
        found = [state for _, _, state in self.panels]
        enabled, active = onboard.state()
        self.background.setChecked(enabled or active)
        self.background.setEnabled(onboard.available())
        several = len(self.panels) > 1 or displays.path().exists()
        self.several.setVisible(several)
        self.hardware.setText(
            "Several panels are connected. Choose Displays to say which one shows what."
            if several and not displays.path().exists() and not self.attached()
            else
            "Your panel is connected and running. It keeps running when you close this window."
            if self.attached()
            else "No panel found. Check its USB cable, then choose Check again."
            if not found
            else "Linux has not allowed access to the panel. Open Setup to fix this."
            if set(found) == {"Permission needed"}
            else "Panel found. Choose it below, then press Start."
        )

    def attached(self):
        return self.live is not None and self.outputs.currentData() == "@service"

    def output_changed(self):
        self.describe_output()
        if self.attached():
            if self.previous_profile is None:
                self.previous_profile = self.path.text()
            self.path.setText(self.live[1])
        elif self.previous_profile is not None:
            self.path.setText(self.previous_profile)
            self.previous_profile = None
        self.set_running(False)
        self.status.setText("Stopped")
        self.icon.setToolTip("Scry88 · Stopped")
        self.show_report()

    def update_start(self):
        if self.child.state() != C.QProcess.ProcessState.NotRunning:
            return
        port = self.outputs.currentData()
        allow = not self.attached() and not (
            port
            and (
                port in self.busy or self.live and port == self.live[2]
            )
        )
        self.start_button.setEnabled(bool(allow))
        self.tray_controls[0].setEnabled(allow)

    def login_summary(self):
        prefs = devices.preferences()
        label = "Also start the schedule from the tray"
        if self.resume.isChecked():
            label += (
                "  ·  "
                + Path(prefs["profile"]).name
                + "  ·  "
                + (prefs["port"] or "Simulator")
            )
        self.resume.setText(label)

    def choose(self):
        path = W.QFileDialog.getOpenFileName(
            self, "Choose schedule", "", "Schedule (*.scryprofile)"
        )[0]
        if path:
            self.path.setText(path)

    def login_changed(self, checked):
        try:
            if not checked:
                self.clear_resume()
            devices.set_startup(checked)
        except (OSError, ValueError) as exc:
            self.login.setChecked(not checked)
            W.QMessageBox.warning(self, "Login", str(exc))
        self.resume.setEnabled(self.login.isChecked() and not self.attached())

    def clear_resume(self):
        prefs = devices.preferences()
        devices.remember(prefs["profile"], "")
        self.resume.setChecked(False)
        self.login_summary()

    def configure_resume(self, enabled):
        self.resume.setChecked(False)
        if not enabled:
            self.attempt(self.clear_resume)
            return
        self.attempt(self.save_resume)

    def save_resume(self):
        if self.attached():
            raise ValueError("The panel already starts by itself when you log in.")
        path = Path(self.path.text()).resolve()
        profile.Playlist(path)
        port = self.outputs.currentData()
        self.check_free(port)
        choice = W.QMessageBox.StandardButton
        if (
            W.QMessageBox.question(
                self,
                "Start at login",
                f"Run {path.name} at login on {port or 'the simulator'}?",
                choice.Yes | choice.Cancel,
                choice.Cancel,
            )
            != choice.Yes
        ):
            return
        devices.remember(path, port, True)
        self.resume.setChecked(True)
        self.login_summary()

    @staticmethod
    def check_free(port):
        if port and any(
            key == port and state == "Interface in use"
            for key, _, state in devices.discover()
        ):
            raise ValueError("The panel is already in use by another program. Stop that first.")

    def start(self, automatic=False):
        if self.attached() or self.live and self.outputs.currentData() == self.live[2]:
            return
        if self.child.state() != C.QProcess.ProcessState.NotRunning:
            return
        path = Path(self.path.text()).resolve()
        profile.Playlist(path)
        port = self.outputs.currentData()
        args = ["-I", str(devices.LAUNCH), "run", str(path), "--managed"]
        if port:
            self.check_free(port)
            choice = W.QMessageBox.StandardButton
            if (
                not automatic
                and W.QMessageBox.question(
                    self,
                    "Start the panel",
                    f"Show your schedule on the panel at USB {port}? This replaces what it shows now.",
                    choice.Yes | choice.Cancel,
                    choice.Cancel,
                )
                != choice.Yes
            ):
                return
            args.append("--usb")
            if len(self.panels) != 1:
                # With a single panel, let playback follow it to another socket.
                args += ["--port", port]
        if not self.resume.isChecked():
            devices.remember(path, "")
        self.last_error = ""
        self.latest = None
        self.status.setText("Starting…")
        self.set_running(True)
        self.child.start(sys.executable, args)

    def auto_start(self):
        if not self.resume.isChecked():
            return
        port = self.prefs["port"]
        if self.live and port == self.live[2]:
            return
        if port and self.outputs.findData(port) < 0:
            if not devices.PORT.fullmatch(port):
                raise ValueError("Invalid saved port")
            if len(self.panels) == 1:
                port = self.panels[0][0]
            else:
                self.outputs.addItem("Waiting for port " + port, port)
        self.outputs.setCurrentIndex(self.outputs.findData(port))
        self.start(True)

    def set_running(self, running):
        attached = self.attached()
        self.show_alerts()
        self.outputs.setEnabled(not running)
        self.resume.setEnabled(self.login.isChecked() and not attached)
        for widget in [self.start_button, self.path, self.browse]:
            widget.setEnabled(not running and not attached)
        for widget in [self.reload_button, self.stop_button, self.level, *self.buttons]:
            widget.setEnabled(running or attached)
        self.stop_button.setEnabled(running)
        for action in self.tray_controls:
            action.setEnabled(
                not running
                if action.text() == "Start"
                else running or (attached and action.text() != "Stop")
            )

        if not running:
            self.update_start()

    def send(self, value):
        if self.attached():
            service.send(self.live[0], value)
            self.status.setText(
                "Sent to the panel · "
                + (
                    "asked it to refresh"
                    if value.startswith("reload")
                    else "showing the dashboard you chose"
                    if value.startswith("show ") and value != "show auto"
                    else "trying a design"
                    if value.startswith("preview ")
                    else {"auto": "following the schedule", "0": "screen off", "dismiss": "alert dismissed", "show auto": "back to automatic"}.get(
                        value, value + "%"
                    )
                )
            )
            return
        if self.child.state() == C.QProcess.ProcessState.Running:
            self.child.write((value + "\n").encode())

    def wake(self):
        self.send(str(self.level.value()))

    def receive(self):
        while self.child.canReadLine():
            raw = bytes(self.child.readLine())
            try:
                self.latest = service.check(json.loads(raw))
            except ValueError:
                continue
            self.heard = time.monotonic()
            report = plain(self.report())
            if report != self.told:
                self.told = report
                self.show_report()
                self.reported.emit()

    def drain(self):
        text = bytes(self.child.readAllStandardError()).decode(errors="replace").strip()
        if text:
            self.last_error = text[-350:]

    def failed(self, error):
        if error == C.QProcess.ProcessError.FailedToStart:
            self.status.setText("Could not start")
            self.set_running(False)

    def finished(self, code, status):
        self.drain()
        self.latest = self.told = None
        self.set_running(False)
        self.status.setText(
            "Stopped" if code in (0, 130) else "Stopped with a problem · " + self.last_error
        )
        self.icon.setToolTip("Scry88 · " + self.status.text())
        if self.quitting:
            W.QApplication.quit()

    def stop(self):
        if self.child.state() != C.QProcess.ProcessState.NotRunning:
            self.child.terminate()

    def quit(self):
        if self.workspace:
            self.workspace.quit()
            return
        self.quitting = True
        if self.child.state() == C.QProcess.ProcessState.NotRunning:
            W.QApplication.quit()
        else:
            self.stop()

    def closeEvent(self, event):
        if self.icon.isVisible() and self.icon.isSystemTrayAvailable():
            self.hide()
            event.ignore()
        else:
            event.ignore()
            self.quit()
