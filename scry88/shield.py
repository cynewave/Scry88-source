"""Privacy and screen care on the Panel page, and the privacy preview."""

from . import alerts, lock, privacy, profile, render, runtime, ui
from .manager import title
from .qt import C, W, pixmap
from .showing import idle_known

SHOW = {
    "widgets": "My dashboard without private widgets",
    "clock": "Only the date and time",
    "off": "Nothing, screen off",
}
LOCKED = {
    "keep": "Keep displaying",
    "widgets": "Hide private widgets",
    "clock": "Show only the date and time",
    "off": "Turn the panel off",
}


# No longer offered: it is Hide private widgets with the pictures box checked. Kept for those who chose it.
OLDER = "Follow widget settings"


class Settings(W.QWidget):
    """Every change is saved at once. The panel follows the file within a second."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.filling = False
        self.watch = None
        self.stamp = None
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)

    def line(self, *fields):
        row = W.QHBoxLayout()
        row.setSpacing(8)
        for field in fields:
            row.addWidget(field)
        row.addStretch()
        self.layout().addLayout(row)
        return fields

    def set(self, **choices):
        if not self.filling:
            self.page.attempt(lambda: privacy.change(**choices))
            self.page.show_privacy()


def confirm_terminal(parent):
    choice = W.QMessageBox.StandardButton
    return W.QMessageBox.question(
        parent, "Show the terminal while locked",
        "Anyone who can see the panel could read your terminal while you are away, including passwords or keys on its screen. They cannot type into it.\n\nAllow this?",
        choice.Yes | choice.Cancel, choice.Cancel,
    ) == choice.Yes


def allow_terminal(parent):
    """Ask, then let a shared terminal stay while locked. Return True if it may."""
    if not confirm_terminal(parent):
        return False
    try:
        privacy.change(terminal=True)
    except (OSError, ValueError) as exc:
        W.QMessageBox.warning(parent, "Show the terminal while locked", f"This could not be saved. {exc}")
        return False
    return True


class PrivacyChoice(W.QComboBox):
    def wheelEvent(self, event):
        # Scroll the settings page without saving a new privacy choice.
        event.ignore()


class Privacy(Settings):
    def __init__(self, page, preview=None):
        super().__init__(page)
        self.now = W.QCheckBox("Hide private content now")
        self.now.setToolTip("Hides it until you uncheck this. Also Ctrl+Shift+H, or the tray menu")
        self.now.clicked.connect(lambda on: self.set(now=on))
        self.locked = PrivacyChoice()
        self.locked.setAccessibleName("When my computer locks")
        for key, text in LOCKED.items():
            self.locked.addItem(text, key)
        self.locked.activated.connect(self.locking)
        self.show_what = PrivacyChoice()
        self.show_what.setAccessibleName("While hidden now, show")
        for key, text in SHOW.items():
            self.show_what.addItem(text, key)
        self.show_what.activated.connect(lambda _: self.set(show=self.show_what.currentData()))
        self.terminal = W.QCheckBox("Let my terminal stay visible while locked")
        self.terminal.setToolTip("Only a terminal you share. It also appears beside the date and time.")
        self.terminal.clicked.connect(self.allow_terminal)
        self.media = W.QCheckBox("Also show pictures, videos, music and the wallpaper")
        self.media.clicked.connect(lambda on: self.set(media=on))
        self.backdrop = W.QCheckBox("Show my wallpaper behind the clock")
        self.backdrop.setToolTip("Anyone who can see the panel can see the picture. A video keeps playing.")
        self.backdrop.clicked.connect(lambda on: self.set(backdrop=on))
        self.line(ui.label("When my computer locks"), self.locked)
        self.line(self.terminal)
        self.line(self.now, ui.label("and show"), self.show_what)
        self.line(self.media)
        self.line(self.backdrop)
        self.note = ui.label("", "hint")
        self.note.setTextFormat(C.Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.layout().addWidget(self.note)
        if preview:
            button = W.QPushButton("Preview…")
            button.clicked.connect(lambda: page.attempt(preview))
            self.line(button)

    def locking(self, *_):
        choice = self.locked.currentData()
        self.set(locked=choice != "keep", lock_show=None if choice == "keep" else choice)

    def allow_terminal(self, on):
        if not on:
            self.set(terminal=False)
            return
        allow_terminal(self)
        self.page.show_privacy()

    def show_policy(self, policy):
        self.filling = True
        self.now.setChecked(policy["now"])
        choice = policy["lock_show"] or policy["show"] if policy["locked"] else "keep"
        older = self.locked.findData("rules")
        if choice == "rules" and older < 0:
            self.locked.addItem(OLDER, "rules")
        elif choice != "rules" and older >= 0:
            self.locked.removeItem(older)
        self.locked.setCurrentIndex(self.locked.findData(choice))
        self.show_what.setCurrentIndex(self.show_what.findData(policy["show"]))
        self.backdrop.setChecked(policy["backdrop"])
        # Only what makes a difference with the choices above.
        self.backdrop.setVisible("clock" in (policy["show"], choice))
        self.terminal.setChecked(policy["terminal"])
        self.media.setChecked(policy["media"])
        self.media.setVisible("widgets" in (policy["show"], choice))
        self.terminal.setVisible(choice != "off")
        self.filling = False
        if not policy["locked"]:
            self.finish()
            self.stamp = None
        elif self.stamp is None:
            self.stamp = "asking"
            self.watch = lock.Lock().begin()
        if self.watch and self.watch.ready:
            self.stamp = "known" if self.watch.known else "unknown"
            self.finish()
        self.note.setText(self.words(choice, policy["terminal"]))

    def words(self, choice, terminal):
        """What the chosen answer means on this computer."""
        unknown = self.stamp == "unknown"
        if choice == "rules":
            if unknown:
                return "Scry88 cannot tell whether the screen is locked. Only the clock is shown until detection returns."
            if terminal:
                return "Widget visibility rules apply. A terminal you share stays visible. Private widgets stay hidden."
            return "Widget visibility rules apply. The terminal and private widgets stay hidden. Public media and wallpaper can remain visible."
        if unknown:
            return "Scry88 cannot tell when your screen is locked on this desktop, so the panel acts as if it were locked all the time. Choose Keep displaying, or see Setup for anything missing."
        if choice == "off":
            return "The panel turns off while locked."
        if terminal:
            return "A terminal you share stays visible while locked. Hide private content now still hides it."
        return "The terminal is always private, and hidden while locked. To hide another widget, check Private under All options, When to show."

    def finish(self):
        if self.watch:
            self.watch.end()
            self.watch = None


class Care(Settings):
    def __init__(self, page):
        super().__init__(page)
        self.ceiling = W.QSpinBox()
        self.ceiling.setRange(10, 100)
        self.ceiling.setSuffix("%")
        self.ceiling.setKeyboardTracking(False)
        self.ceiling.setAccessibleName("Never brighter than")
        self.ceiling.valueChanged.connect(lambda n: self.set(ceiling=n))
        self.shift = W.QCheckBox("Move the picture by a few pixels now and then")
        self.shift.setToolTip("Every two minutes, only as far as no text is cut off")
        self.shift.clicked.connect(lambda on: self.set(shift=on))
        self.dim = W.QCheckBox("Dim to")
        self.dim.setAccessibleName("Dim when I am away")
        self.level = W.QSpinBox()
        self.level.setRange(1, 100)
        self.level.setSuffix("%")
        self.level.setAccessibleName("Brightness when away")
        self.minutes = W.QSpinBox()
        self.minutes.setRange(1, 1440)
        self.minutes.setSuffix(" minutes")
        self.minutes.setAccessibleName("Minutes away before dimming")
        self.dim.clicked.connect(self.dimming)
        for field in (self.level, self.minutes):
            field.setKeyboardTracking(False)
            field.valueChanged.connect(self.dimming)
        self.level.setValue(20)
        self.minutes.setValue(10)
        self.line(ui.label("Never brighter than"), self.ceiling)
        self.line(self.dim, self.level, ui.label("after I am away for"), self.minutes)
        self.line(self.shift)
        self.note = ui.label("", "hint")
        self.note.setWordWrap(True)
        self.layout().addWidget(self.note)

    def dimming(self, *_):
        if self.dim.isChecked() or self.sender() is self.dim:
            on = self.dim.isChecked()
            self.set(dim=dict(minutes=self.minutes.value(), level=self.level.value()) if on else None)

    def show_policy(self, policy):
        self.filling = True
        self.ceiling.setValue(policy["ceiling"])
        self.shift.setChecked(policy["shift"])
        self.dim.setChecked(bool(policy["dim"]))
        if policy["dim"]:
            self.level.setValue(policy["dim"]["level"])
            self.minutes.setValue(policy["dim"]["minutes"])
        self.filling = False
        if not policy["dim"]:
            self.stamp = None
        elif self.stamp is None:
            self.stamp = idle_known()
        self.note.setText(
            "Your desktop does not report when you are away, so the panel will not dim here. Use Schedule, Brightness instead."
            if self.stamp is False
            else "These only ever lower the brightness. They never turn the screen on."
        )


class Preview(W.QDialog):
    """Draws with the panel's own code, so it shows what the panel would."""

    def __init__(self, parent, file):
        super().__init__(parent)
        self.setWindowTitle("Privacy preview")
        self.resize(ui.px(900), ui.px(560))
        self.plan = profile.Playlist(file)
        self.sensors = render.Sensors()
        box = W.QVBoxLayout(self)
        line = W.QHBoxLayout()
        box.addLayout(line)
        self.choice = W.QComboBox()
        self.choice.setAccessibleName("Dashboard")
        for name in self.plan.docs:
            self.choice.addItem(title(name), name)
        self.choice.currentIndexChanged.connect(self.draw)
        line.addWidget(self.choice, 1)
        self.moment = W.QComboBox()
        self.moment.setAccessibleName("Compare with")
        self.moment.addItem("While hidden", "now")
        self.moment.addItem("While locked", "locked")
        self.moment.setCurrentIndex(int(privacy.load()["locked"]))
        self.moment.activated.connect(self.draw)
        line.addWidget(self.moment)
        self.alert = W.QCheckBox("With a critical alert")
        self.alert.clicked.connect(self.draw)
        line.addWidget(self.alert)
        self.pictures = []
        for text in ("Normal", "While hidden"):
            self.heading = ui.label(text, "section")
            box.addWidget(self.heading)
            picture = W.QLabel()
            picture.setAccessibleName(text)
            picture.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
            picture.setMinimumSize(ui.px(200), ui.px(120))
            picture.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Ignored)
            box.addWidget(picture, 1)
            self.pictures.append(picture)
        self.words = ui.label("", "hint")
        self.words.setWordWrap(True)
        box.addWidget(self.words)
        line = W.QHBoxLayout()
        box.addLayout(line)
        line.addStretch()
        close = W.QPushButton("Close")
        close.clicked.connect(self.accept)
        line.addWidget(close)
        self.images = []
        self.draw()

    def picture(self, file, doc, wallpaper, banner):
        page = runtime.Page(file, doc, wallpaper=wallpaper)
        try:
            # Nothing decides conditions here, so show every widget that may appear.
            page.switches, page.off = {}, frozenset()
            page.pick()
            page.sync()
            image = page.frame(self.sensors, 0).copy()
        finally:
            page.close()
        if banner:
            strip = alerts.draw(page.size, banner)
            image.paste(strip, (12, 12), strip)
        return image.convert("RGB")

    def draw(self, *_):
        policy = privacy.load()
        locked = self.moment.currentData() == "locked"
        self.heading.setText(self.moment.currentText())
        self.pictures[1].setAccessibleName(self.moment.currentText())
        if not locked:
            policy["terminal"] = False  # Hiding by hand always hides it
        if locked and policy["locked"]:
            policy["show"] = policy["lock_show"] or policy["show"]
        file, doc = self.plan.docs[self.choice.currentData()]
        banner = ("critical", "Your alert's name", "Now 96°C", 0) if self.alert.isChecked() else None
        normal = self.picture(file, doc, True, banner)
        if locked and not policy["locked"]:
            self.images = [normal, normal]
            self.words.setText("Your dashboard keeps showing" + (", with a terminal you share." if policy["terminal"] else ". Only the terminal is hidden."))
            self.fit()
            return
        if policy["show"] == "off":
            hidden = privacy.black(doc["rotation"])
        else:
            hidden = self.picture(
                file, privacy.view(doc, policy), privacy.wallpaper(policy), privacy.banner(banner)
            )
        self.images = [normal, hidden]
        gone = [
            w for w in doc["widgets"] if privacy.private(w, policy["media"]) and not w.get("hidden")
            and not (w["source"] == "terminal" and policy["terminal"])
        ]
        self.words.setText(
            "The screen turns off."
            if policy["show"] == "off"
            else ("The date and time and a terminal you share are shown" if privacy.terminals(doc, policy) else "Only the date and time are shown") + (", over the wallpaper if there is one." if policy["backdrop"] else ".")
            if policy["show"] == "clock"
            else "Widget rules apply. A terminal you share can appear. Private widgets are hidden."
            if policy["show"] == "rules" and policy["terminal"]
            else "Widget rules apply. The terminal and private widgets are hidden. Public media and wallpaper may appear."
            if policy["show"] == "rules"
            else f"{len(gone)} private widget{'' if len(gone) == 1 else 's'} hidden."
            + ("" if policy["media"] else " Pictures, videos, music and the wallpaper are hidden too.")
            + " Labels and text stay unless you mark the widget as private."
        )
        self.fit()

    def fit(self):
        for label, image in zip(self.pictures, self.images):
            label.setPixmap(
                pixmap(image).scaled(
                    label.size(),
                    C.Qt.AspectRatioMode.KeepAspectRatio,
                    C.Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()
