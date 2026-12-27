"""One-window setup. Every change happens only after the matching button is pressed."""

from math import sin


from . import devices, onboard, orient, render, safety, service, theme, ui, units
from .qt import C, W, pixmap

WAVE = tuple(round(38 + 22 * sin(i / 5) + 9 * sin(i / 2)) for i in range(120))
SAMPLE = {
    "_history": {"cpu": WAVE, "gpu0.load": WAVE[::-1]},
    "cpu": 34,
    "memory": 52,
    "disk": 61,
    "date": "Fri 25 Dec",
    "uptime": "5h 12m",
    "gpu0.load": 47,
    "gpu0.vram": 38,
    "gpu0.power": "118 W",
    **{f"cpu{i}": n for i, n in enumerate((41, 12, 77, 25, 8, 53, 30, 19))},
}


def unit_fields(chosen):
    """Clock and temperature choices, shared with the Panel page."""
    clock = W.QComboBox()
    clock.setAccessibleName("Clock format")
    clock.addItem("24-hour clock", 24)
    clock.addItem("12-hour clock", 12)
    clock.setCurrentIndex(clock.findData(chosen["clock"]))
    heat = W.QComboBox()
    heat.setAccessibleName("Temperature unit")
    heat.addItem("Celsius", False)
    heat.addItem("Fahrenheit", True)
    heat.setCurrentIndex(int(chosen["fahrenheit"]))
    return clock, heat


class Setup(W.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Set up your panel")
        self.setMinimumWidth(ui.px(620))
        # Everything scrolls except the buttons, so it fits small screens.
        page = W.QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 14)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(C.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(C.Qt.FocusPolicy.NoFocus)
        body = W.QWidget()
        scroll.setWidget(body)
        page.addWidget(scroll, 1)
        outer = W.QVBoxLayout(body)
        outer.setContentsMargins(22, 18, 22, 8)
        outer.setSpacing(12)
        outer.addWidget(ui.wordmark(202))

        def heading(text):
            label = ui.label(text, "section")
            outer.addWidget(label)

        heading("1. Panel")
        line = W.QHBoxLayout()
        outer.addLayout(line)
        self.panel = W.QLabel()
        self.panel.setWordWrap(True)
        line.addWidget(self.panel, 1)
        self.allow = W.QPushButton("Allow access…")
        self.allow.clicked.connect(self.grant)
        line.addWidget(self.allow)
        self.again = W.QPushButton("Check again")
        self.again.clicked.connect(self.check)
        line.addWidget(self.again)

        self.existing = onboard.dashboard().exists()
        heading("2. Dashboard")
        line = W.QHBoxLayout()
        outer.addLayout(line)
        self.turn = W.QComboBox()
        self.turn.setAccessibleName("How the panel is mounted")
        for angle, label in orient.NAMES.items():
            self.turn.addItem(label, angle)
        self.theme = W.QComboBox()
        self.theme.setAccessibleName("Starting theme")
        for name, title in onboard.STARTERS.items():
            self.theme.addItem(title, name)
        line.addWidget(self.turn, 1)
        line.addWidget(self.theme, 1)
        self.preview = W.QLabel()
        self.preview.setAccessibleName("Dashboard preview")
        self.preview.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(264)
        outer.addWidget(self.preview)
        if self.existing:
            self.preview.setText("Your existing dashboard will be kept.")
            self.preview.setMinimumHeight(30)
            self.turn.hide()
            self.theme.hide()

        heading("3. Clock and temperature")
        line = W.QHBoxLayout()
        outer.addLayout(line)
        chosen = units.load() if units.path().exists() else units.suggested()
        self.clock, self.heat = unit_fields(chosen)
        line.addWidget(self.clock, 1)
        line.addWidget(self.heat, 1)

        heading("4. Startup")
        self.login = W.QCheckBox("Show the dashboard now and every time I log in")
        self.login.setChecked(onboard.available())
        self.login.setEnabled(onboard.available())
        if not onboard.available():
            self.login.setText("Automatic startup needs systemd. Use Start on the Panel page.")
        outer.addWidget(self.login)

        uses, command = onboard.missing()
        if uses:
            heading("Optional extras")
            text = "These need more software. Everything else works without it.\n" + "\n".join(
                "•  " + use for use in uses
            )
            outer.addWidget(ui.label(text, "hint"))
        if command:
            line = W.QHBoxLayout()
            outer.addLayout(line)
            self.command = W.QLineEdit(command)
            self.command.setReadOnly(True)
            self.command.setAccessibleName("Command that installs the optional extras")
            line.addWidget(self.command, 1)
            copy = W.QPushButton("Copy command")
            copy.clicked.connect(self.copy_command)
            line.addWidget(copy)
        outer.addStretch()
        self.message = W.QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(C.Qt.TextFormat.PlainText)
        self.message.setContentsMargins(22, 0, 22, 0)
        page.addWidget(self.message)

        choice = W.QDialogButtonBox.StandardButton
        buttons = W.QDialogButtonBox(choice.Ok | choice.Cancel)
        self.done_button = buttons.button(choice.Ok)
        self.done_button.setText("Finish")
        self.done_button.setObjectName("primary")
        buttons.button(choice.Cancel).setText("Not now")
        buttons.accepted.connect(self.finish)
        buttons.rejected.connect(self.reject)
        line = W.QHBoxLayout()
        line.setContentsMargins(22, 0, 22, 0)
        line.addWidget(buttons)
        page.addLayout(line)

        self.turn.currentIndexChanged.connect(self.show_theme)
        self.theme.currentIndexChanged.connect(self.show_theme)
        self.clock.currentIndexChanged.connect(self.show_theme)
        self.heat.currentIndexChanged.connect(self.show_theme)
        self.show_theme()
        self.check()
        room = self.screen().availableGeometry().height() - 60 if self.screen() else 800
        self.resize(self.minimumWidth(), min(room, body.sizeHint().height() + ui.px(80)))

    def copy_command(self):
        W.QApplication.clipboard().setText(self.command.text())
        self.message.setText("Copied. Paste it into a terminal, then open Setup again.")

    def check(self):
        panels = devices.discover()
        ours = service.active() is not None
        self.reachable = ours or any(s not in ("Interface in use", "Permission needed") for *_, s in panels)
        busy = bool(panels) and all(s == "Interface in use" for *_, s in panels)
        blocked = bool(panels) and all(s == "Permission needed" for *_, s in panels)
        self.allow.setVisible(blocked and not onboard.rule_installed())
        if not panels:
            text = "No panel found. Connect its USB cable, then choose Check again. Without a panel, you can still design dashboards and watch them in the simulator on the Panel page."
        elif ours:
            text = "Panel found, and Scry88 is already showing your dashboard on it."
        elif busy:
            text = "Panel found, but another program is using it. Close that program, then choose Check again. Scry88 never takes the panel away from it."
        elif not blocked:
            text = (
                "Panel found and ready."
                if len(panels) == 1
                else f"{len(panels)} panels found. Finish, then choose one on the Panel page."
            )
        elif onboard.rule_installed():
            text = "Panel found. Unplug it and connect it again to finish allowing access."
        else:
            text = "Panel found, but Linux has not allowed access yet. This asks for your administrator password once."
        self.panel.setText(text)

    def grant(self):
        self.setEnabled(False)
        W.QApplication.processEvents()
        try:
            onboard.grant_access()
            self.message.clear()
        except (OSError, ValueError, onboard.subprocess.TimeoutExpired) as exc:
            self.message.setText(str(exc))
        finally:
            self.setEnabled(True)
        # The device manager needs a moment to apply the rule.
        C.QTimer.singleShot(700, self.check)

    def show_theme(self):
        if self.existing:
            return
        name, angle = self.theme.currentData(), self.turn.currentData()
        doc = onboard.starting_layout(name, angle)
        art = onboard.preview_art(name, orient.landscape(angle)) if name in onboard.SCENES else None
        warm = self.heat.currentData()
        values = dict(
            SAMPLE,
            time="2:45 PM" if self.clock.currentData() == 12 else "14:45",
            **{"gpu0.temperature": units.temperature(54, warm, 0)},
        )
        image = render.render(doc, values, art.resize(theme.validate(doc)) if art else None)
        image.thumbnail((580, 260))
        self.preview.setPixmap(pixmap(image))

    def finish(self):
        self.check()
        if not self.reachable and self.login.isChecked():
            choice = W.QMessageBox.StandardButton
            if (
                W.QMessageBox.question(
                    self,
                    "Panel not reachable",
                    self.panel.text() + "\n\nFinish anyway? Your dashboard appears as soon as the panel can be reached.",
                    choice.Yes | choice.Cancel,
                    choice.Cancel,
                )
                != choice.Yes
            ):
                return
        self.done_button.setEnabled(False)
        try:
            units.save(self.clock.currentData(), self.heat.currentData())
            path = onboard.create(self.theme.currentData(), self.turn.currentData())
            if not devices.preferences()["profile"]:
                devices.remember(path, "")
            if self.login.isChecked():
                onboard.enable()
        except safety.ERRORS as exc:
            self.message.setText(str(exc))
            return
        finally:
            self.done_button.setEnabled(True)
        self.accept()
