"""Edit a private widget draft. Only accepting the dialog changes the layout."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from . import fontbox, typefaces
from . import alerts, clips, clocks, context, health, media, privacy, render, sensors, showing, sound, styles, terminal, theme, tuner, ui, units, widgetbox, widgetfile
from .dialogs import Framing
from .qt import C, G, W, pixmap

KINDS = {
    "auto": "Automatic",
    "value": "Value / clock",
    "gauge": "Radial gauge",
    "bar": "Progress bar",
    "graph": "History graph",
    "text": "Text",
    "video": "Video playlist",
    "photo": "Photo slideshow",
    "terminal": "Terminal",
    "playing": "Now playing",
    "levels": "Sound levels",
    "calendar": "Calendar",
    "reminders": "Reminders",
    "cores": "Processor cores",
    "top": "Busy programs",
    "jobs": "Jobs",
}
BOARD_TIPS = {
    "calendar": "This month, with today marked.",
    "reminders": "Your next reminders. Add them under Panel, Timers and reminders. They stay on this computer and are always private.",
    "cores": "One bar for each processor core.",
    "top": "The programs that use the most processor time. Their names are always private.",
    "jobs": "Jobs of programs you turned on under Panel, Data from other programs. Always private.",
}
PACES = (("As often as it is read", 0), ("Every second", 1000), ("Every 2 seconds", 2000), ("Every 5 seconds", 5000), ("Every 10 seconds", 10000), ("Every 30 seconds", 30000), ("Every minute", 60000))
# dialog.exec() result: open again with dialog.other
AGAIN = 2
NUMERIC = {"graph", "bar", "gauge"}
FILTERS = {
    "video": "Videos and animated images",
    "photo": "Photos",
}


class Wizard(W.QDialog):
    def __init__(self, parent, widget=None, kind=None, draft=None):
        super().__init__(parent)
        self.editor = parent
        self.creating = widget is None
        self.setWindowTitle("Build a widget" if self.creating else "Widget options")
        look, accent, fill = styles.matching([w for w in parent.doc["widgets"] if w is not widget])
        self.fresh = look, accent, fill
        self.resize(940, 620)
        self.draft = (
            deepcopy(draft or widget)
            if draft or widget
            else dict(
                source="cpu",
                label="CPU LOAD",
                x=0,
                y=0,
                width=300,
                height=240,
                accent=accent,
                opacity=1,
                background_opacity=fill,
                style={**look, "kind": kind or "gauge"},
            )
        )
        self.original_widget = widget
        self.paper_image = parent.players.papers.get(self.draft.get("paper"))
        self.clip_id = self.draft.get("clip", uuid4().hex)
        self.clip_path = parent.players.paths.get(self.clip_id)
        self.media_kind = self.draft["source"]
        self.preview_source = None
        self.style = styles.DEFAULTS | self.draft.get("style", {})
        self.fields = {}
        self.colors = {}
        self.loading = True
        root = W.QVBoxLayout(self)
        body = W.QHBoxLayout()
        root.addLayout(body, 1)
        left = W.QVBoxLayout()
        body.addLayout(left, 4)
        title = W.QLabel("Preview")
        title.setObjectName("section")
        left.addWidget(title)
        self.preview = W.QLabel()
        self.preview.setMinimumSize(240, 240)
        self.preview.setSizePolicy(
            W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Ignored
        )
        self.preview.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.preview, 1)
        self.samples = W.QWidget()
        line = W.QHBoxLayout(self.samples)
        line.setContentsMargins(0, 0, 0, 0)
        self.pretend = W.QCheckBox("Sample data")
        self.pretend.setToolTip("Preview made-up readings instead of real ones")
        line.addWidget(self.pretend)
        self.amount = W.QSlider(C.Qt.Orientation.Horizontal)
        self.amount.setAccessibleName("Sample value")
        self.amount.setRange(0, 100)
        self.amount.setValue(60)
        self.amount.setEnabled(False)
        line.addWidget(self.amount, 1)
        self.pretend.toggled.connect(self.amount.setEnabled)
        self.pretend.toggled.connect(lambda *_: self.redraw())
        self.amount.valueChanged.connect(lambda *_: self.redraw())
        left.addWidget(self.samples)
        self.note = W.QLabel()
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(44)
        left.addWidget(self.note)
        self.tabs = W.QTabWidget()
        from . import findsetting
        options = W.QVBoxLayout()
        body.addLayout(options, 5)
        options.addWidget(findsetting.button(self, self.tabs))
        options.addWidget(self.tabs, 1)

        def tab(name):
            page = W.QWidget()
            # On a small or enlarged screen the options scroll, and the buttons stay in sight.
            area = W.QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(W.QFrame.Shape.NoFrame)
            area.setWidget(page)
            self.tabs.addTab(area, name)
            form = W.QFormLayout(page)
            form.setFieldGrowthPolicy(
                W.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
            )
            form.setVerticalSpacing(10)
            return form

        def combo(form, key, title, values):
            field = W.QComboBox()
            for k, v in values.items():
                field.addItem(v, k)
            field.setCurrentIndex(field.findData(self.style[key]))
            field.currentIndexChanged.connect(self.changed)
            self.fields[key] = field
            form.addRow(title, field)

        def spin(form, key, title, bounds=None, value=None):
            field = W.QSpinBox()
            field.setRange(*(bounds or styles.LIMITS[key]))
            field.setValue(self.style[key] if value is None else value)
            if "opacity" in key:
                field.setSuffix(" %")
            if key == "font_size":
                field.setSpecialValueText("Auto fit")
            if key == "warning":
                field.setSpecialValueText("Off")
            field.valueChanged.connect(self.changed)
            self.fields[key] = field
            form.addRow(title, field)

        def color(form, key, title):
            btn = W.QPushButton()
            btn.setAccessibleName(title)
            btn.clicked.connect(lambda checked=False, k=key: self.pick(k))
            form.addRow(title, btn)
            self.colors[key] = btn

        data = tab("Content")
        combo(data, "kind", "Widget", KINDS)
        self.source = W.QComboBox()
        self.source.setMaximumWidth(300)
        self.source.setSizeAdjustPolicy(
            W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.source.setMinimumContentsLength(15)
        self.source.setEditable(True)
        self.source.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        for k, label in parent.sensors.names.items():
            if k != "text":
                self.source.addItem(label + "  /  " + k, k)
        if (
            self.draft["source"] not in ("text", *styles.SPECIAL)
            and self.source.findData(self.draft["source"]) < 0
        ):
            key = self.draft["source"]
            self.source.addItem(clocks.title(key) if clocks.known(key) else key, key)
        self.source.setCurrentIndex(max(0, self.source.findData(self.draft["source"])))
        self.source.completer().setFilterMode(C.Qt.MatchFlag.MatchContains)
        self.source.currentIndexChanged.connect(self.source_changed)
        self.source.lineEdit().textEdited.connect(self.changed)
        data.addRow("Sensor", self.source)
        self.clock = W.QComboBox()
        for hours, text in units.CLOCKS:
            self.clock.addItem(text, hours)
        self.clock.setCurrentIndex(self.clock.findData(self.draft.get("clock")))
        self.clock.setToolTip("App setting follows Clock and temperature on the Panel page.")
        self.clock.currentIndexChanged.connect(self.changed)
        data.addRow("Time format", self.clock)
        self.until_field = tuner.Until()
        self.until_field.chosen.connect(self.set_until)
        data.addRow("Counts down to", self.until_field)
        self.data_form = data
        combo(
            data,
            "fit",
            "Framing",
            {
                "cover": "Fill and crop",
                "contain": "Fit entire frame",
                "stretch": "Stretch",
            },
        )

        self.frame_button = W.QPushButton("Move && zoom…")
        self.frame_button.clicked.connect(self.frame_video)
        data.addRow("Position", self.frame_button)
        self.fields["sound"] = W.QCheckBox("Play sound")
        self.fields["sound"].setChecked(self.style["sound"])
        self.fields["sound"].toggled.connect(self.changed)
        data.addRow("Sound", self.fields["sound"])
        slider = self.fields["volume"] = W.QSlider(C.Qt.Orientation.Horizontal)
        slider.setAccessibleName("Volume")
        slider.setRange(*styles.LIMITS["volume"])
        slider.setPageStep(10)
        slider.setValue(self.style["volume"])
        slider.valueChanged.connect(self.changed)
        self.loudness = W.QWidget()
        line = W.QHBoxLayout(self.loudness)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(slider, 1)
        self.percent = W.QLabel()
        self.percent.setMinimumWidth(ui.px(40))
        line.addWidget(self.percent)
        self.listen = W.QPushButton("Listen")
        self.listen.setCheckable(True)
        self.listen.setToolTip("Hear this video here while you set the volume")
        self.listen.toggled.connect(self.listening)
        line.addWidget(self.listen)
        data.addRow("Volume", self.loudness)
        self.player_field = tuner.Player(lambda _: self.changed())
        self.player_field.show_choice(self.draft.get("player", ""))
        data.addRow("Player", self.player_field)
        self.output_field = tuner.Output(self.changed)
        data.addRow("Listens to", self.output_field)
        combo(data, "meter", "Shown as", {v: k for k, v in tuner.METERS})
        self.label = W.QLineEdit(self.draft["label"])
        self.label.setMaxLength(64)
        self.label.textChanged.connect(self.changed)
        data.addRow("Label / text", self.label)
        for key in styles.FLAGS:
            self.fields[key] = box = W.QCheckBox("Show value")
            box.setChecked(self.style[key])
            box.toggled.connect(self.changed)
            data.addRow("", box)
        width, height = parent.size_px
        self.sizes = W.QComboBox()
        self.sizes.addItem("Custom")
        for name, a, b in [
            ("Mini", 96, 96),
            ("Small", 160, 160),
            ("Square", 240, 240),
            ("Standard", 300, 240),
            ("Large", 440, 440),
            ("Wide 16∶9", 448, 252),
            ("Tall 9∶16", 252, 448),
            ("Full width", width, 160),
            ("Full height", 160, height),
            ("Half screen", width // 2, height)
            if width > height
            else ("Half screen", width, height // 2),
            ("Full screen", width, height),
        ]:
            self.sizes.addItem(f"{name}  ·  {a} × {b}", (a, b))
        self.sizes.currentIndexChanged.connect(self.apply_size)
        data.addRow("Size preset", self.sizes)
        self.ratio = W.QCheckBox("Lock proportions")
        self.ratio.toggled.connect(self.lock_ratio)
        self.aspect = None
        for key, i in [("width", 0), ("height", 1)]:
            spin(data, key, key.title(), (64, parent.size_px[i]), self.draft[key])
            self.fields[key].setSuffix(" px")
            self.fields[key].setKeyboardTracking(False)
        self.ratio.setChecked(self.draft.get("lock_ratio", False))
        data.addRow("", self.ratio)
        spin(data, "history", "History length")
        spin(data, "stroke", "Line width")
        tip = W.QLabel(
            "Filter the sensor list by typing. Gauges and graphs use numeric readings. Alerts change the accent color."
        )
        self.tip = tip
        self.default_tip = tip.text()
        tip.setWordWrap(True)
        data.addRow(tip)
        self.files_page(tab("Files"))
        scale = tab("Scale")
        spin(scale, "minimum", "Lowest value")
        spin(scale, "maximum", "Highest value")
        self.unit = W.QLineEdit(self.style["unit"])
        self.unit.setMaxLength(8)
        self.unit.setPlaceholderText("The sensor's own")
        self.unit.textChanged.connect(self.changed)
        scale.addRow("Unit", self.unit)
        self.pace = W.QComboBox()
        for words, n in PACES:
            self.pace.addItem(words, n)
        now = self.draft.get("refresh", 0)
        if self.pace.findData(now) < 0:
            self.pace.addItem(f"Every {now / 1000:g} seconds", now)
        self.pace.setCurrentIndex(self.pace.findData(now))
        self.pace.setToolTip("How often this widget may change. The performance mode on the Panel page sets how often readings are taken.")
        self.pace.currentIndexChanged.connect(self.changed)
        scale.addRow("Changes", self.pace)
        self.bands = widgetbox.Bands(self.style["thresholds"], self.changed)
        scale.addRow("Colors by value", self.bands)
        self.scale_form = scale
        spin(scale, "warning", "Alert at or above")
        typo = tab("Text and color")
        self.typo_form = typo
        self.presets = W.QComboBox()
        self.presets.addItems(["Current", *styles.PRESETS])
        self.presets.activated.connect(self.preset)
        typo.addRow("Look", self.presets)
        self.type_button = W.QPushButton()
        self.type_button.setAccessibleName("System font")
        self.type_button.clicked.connect(self.choose_typeface)
        self.type_button.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Fixed)
        typo.addRow("System font", self.type_button)
        for key, title in [
            ("font", "Built-in font"),
            ("weight", "Built-in weight"),
            ("align", "Alignment"),
        ]:
            combo(typo, key, title, {s: s.title() for s in styles.CHOICES[key]})
        spin(typo, "font_size", "Text size")
        spin(typo, "text_opacity", "Text opacity")
        for key, title in [
            ("accent", "Accent"),
            ("foreground", "Value"),
            ("track", "Track"),
            ("warning_color", "Alert"),
        ]:
            color(typo, key, title)
        frame = tab("Background")
        spin(
            frame,
            "opacity",
            "Widget opacity",
            (0, 100),
            round(self.draft["opacity"] * 100),
        )
        spin(
            frame,
            "background_opacity",
            "Fill opacity",
            (0, 100),
            round(self.draft["background_opacity"] * 100),
        )
        self.paper_button = W.QPushButton("Choose image…")
        self.paper_button.setAccessibleName("Choose widget background image")
        self.paper_button.clicked.connect(self.choose_paper)
        self.remove_paper = W.QPushButton("Remove")
        self.remove_paper.setAccessibleName("Remove widget background image")
        self.remove_paper.clicked.connect(self.clear_paper)
        paper_line = W.QHBoxLayout()
        paper_line.addWidget(self.paper_button, 1)
        self.move_paper = W.QPushButton("Move and zoom…")
        self.move_paper.setAccessibleName("Move and zoom widget background")
        self.move_paper.clicked.connect(self.frame_paper)
        paper_line.addWidget(self.move_paper)
        paper_line.addWidget(self.remove_paper)
        frame.addRow("Still image", paper_line)
        self.paper_note = ui.label("", "hint")
        self.paper_note.setWordWrap(True)
        frame.addRow(self.paper_note)
        self.paper_state()
        color(frame, "fill", "Fill")
        combo(
            frame,
            "gradient",
            "Gradient",
            {s: s.title() for s in styles.CHOICES["gradient"]},
        )
        color(frame, "end", "Gradient end")
        for key, title in [
            ("radius", "Corner radius"),
            ("padding", "Padding"),
            ("shadow", "Shadow"),
            ("border", "Border width"),
            ("border_opacity", "Border opacity"),
        ]:
            spin(frame, key, title)
        color(frame, "outline", "Border")
        self.showing_page(tab("When to show"))
        self.showing_tab = self.tabs.count() - 1
        nav = W.QHBoxLayout()
        root.addLayout(nav)

        def button(label, fn):
            b = W.QPushButton(label)
            b.clicked.connect(fn)
            nav.addWidget(b)
            return b

        button("Cancel", self.reject)
        self.reset_button = button("Reset", self.reset_widget)
        self.reset_button.setToolTip(
            "Go back to this dashboard's look. Keeps the size, position, label and content."
        )
        self.more = W.QPushButton("Presets and files")
        self.more.setMenu(W.QMenu(self.more))
        self.more.menu().aboutToShow.connect(self.fill_menu)
        nav.addWidget(self.more)
        nav.addStretch()
        self.back = button(
            "Back", lambda: self.tabs.setCurrentIndex(self.step(-1))
        )
        self.next = button(
            "Next", lambda: self.tabs.setCurrentIndex(self.step(1))
        )
        self.finish = button(
            "Add widget" if self.creating else "Apply", self.accept
        )
        self.finish.setDefault(True)
        self.finish.setObjectName("primary")
        self.tabs.currentChanged.connect(self.changed)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.redraw)
        self.timer.start(1000)
        self.loading = False
        if self.draft["source"] == "text":
            self.fields["kind"].setCurrentIndex(self.fields["kind"].findData("text"))
        self.changed()
        if self.media():
            self.tabs.setCurrentIndex(1)

    def showing_page(self, form):
        self.way = W.QComboBox()
        self.way.setAccessibleName("This widget")
        for name, value in (
            ("Always show", None),
            ("Show only when…", False),
            ("Hide when…", True),
            ("Show only when the computer is locked", "locked"),
            ("Hide when the computer is locked", "unlocked"),
        ):
            self.way.addItem(name, value)
        form.addRow("This widget", self.way)
        self.condition = showing.Fields(form, self.editor.sensors.names, self.changed)
        c = self.draft.get("visible")
        if c:
            index = 2 if c.get("invert") else 1
            self.way.setCurrentIndex(index + 2 if c["when"] == "locked" else index)
            self.condition.fill(c)
        self.way.currentIndexChanged.connect(self.changed)
        self.stay = W.QCheckBox("Stay visible while the computer is locked")
        self.stay.setChecked(privacy.load()["terminal"])
        self.stay.clicked.connect(self.stay_visible)
        form.addRow(self.stay)
        self.show_form = form
        self.when_words = ui.label("", "hint")
        self.when_words.setTextFormat(C.Qt.TextFormat.PlainText)
        self.when_words.setWordWrap(True)
        form.addRow(self.when_words)
        self.private = W.QCheckBox("Private: hide it while private content is hidden")
        self.private.setChecked(self.draft.get("private", False))
        self.private.toggled.connect(self.changed)
        form.addRow("Privacy", self.private)
        self.private_words = ui.label("", "hint")
        self.private_words.setWordWrap(True)
        form.addRow(self.private_words)

    def set_private(self):
        kind = self.style["kind"]
        self.private.setEnabled(kind not in ("terminal", *styles.PERSONAL))
        self.private_words.setText(
            "This is always private."
            if kind in styles.PERSONAL
            else "Pictures, videos and music are hidden anyway unless you allow them under Panel, Privacy."
            if kind in (*styles.MEDIA, *styles.MUSIC)
            else "Panel, Privacy decides when private content is hidden."
        )
        for row in (self.private, self.private_words):
            self.show_form.setRowVisible(row, kind != "terminal")
        if self.private.isChecked() and kind != "terminal":
            self.draft["private"] = True
        else:
            self.draft.pop("private", None)

    def stay_visible(self, on):
        """The same choice as in Panel, Privacy. Saved with the widget, so that Cancel undoes it."""
        from . import shield

        if on and not privacy.load()["terminal"] and not shield.confirm_terminal(self):
            self.stay.setChecked(False)
        self.changed()

    def accept(self):
        on = self.stay.isChecked()
        try:
            if self.style["kind"] == "terminal" and on != privacy.load()["terminal"]:
                privacy.change(terminal=on)
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, self.windowTitle(), f"This could not be saved. {exc}")
            return
        super().accept()

    def set_condition(self):
        """Put the condition into the draft. Return what is wrong with it, if anything."""
        way = self.way.currentData()
        terminal = self.style["kind"] == "terminal"
        self.tabs.setTabText(self.showing_tab, "While locked" if terminal else "When to show")
        self.show_form.setRowVisible(self.stay, terminal)
        self.show_form.setRowVisible(self.way, not terminal)
        if terminal:
            policy = privacy.load()
            self.condition.show_rows(False)
            self.draft.pop("visible", None)
            shared = isinstance(self.editor.sensors.terminal.read(), dict)
            self.when_words.setText(
                "The terminal is hidden while the computer is locked."
                if not self.stay.isChecked()
                else "Your panel is set to turn off when the computer locks, so nothing shows then. Change that under Panel, Privacy."
                if policy["locked"] and policy["lock_show"] == "off"
                else "Private content is hidden right now, so the terminal is too. Change that under Panel, Privacy."
                if policy["now"]
                else ("Ready. Your terminal is shared, and it stays on the panel while the computer is locked."
                      if shared else
                      "Your terminal is not shared yet, so the widget is empty. Double-click the widget to open the terminal, then check Show on dashboards.")
                + " This choice applies to all your terminal widgets."
            )
            return ""
        shortcut = way in ("locked", "unlocked")
        self.condition.show_rows(way is not None and not shortcut)
        if way is None:
            self.draft.pop("visible", None)
            self.when_words.setText(
                "Panel privacy settings still apply."
            )
            return ""
        if shortcut:
            c = {"when": "locked"}
            if way == "unlocked":
                c["invert"] = True
        else:
            c = self.condition.read(way)
        if c["when"] == "locked":
            self.draft["visible"] = c
            self.when_words.setText(
                "Hidden when locked. Visible when unlocked if other settings allow it."
                if c.get("invert") else
                self.lock_words()
            )
            return ""
        problem = self.condition.problem(c)
        if problem:
            self.draft.pop("visible", None)
        else:
            self.draft["visible"] = c
        plain = {k: v for k, v in c.items() if k != "invert"}
        self.when_words.setText(
            problem
            or f"{'Hides' if way else 'Shows'} while {context.words(plain, self.editor.sensors.names)}."
            + self.condition.note(c)
            + " The designer always shows it, so that you can edit it."
        )
        return problem

    def lock_words(self):
        """What Panel, Privacy leaves of a widget that shows only while locked."""
        policy = privacy.load()
        shows = policy["lock_show"] if policy["locked"] else "keep"
        words = {
            "off": "The panel turns off when the computer locks, so this widget will never show.",
            "clock": "The panel shows only the date and time while the computer is locked, so this widget will never show.",
        }.get(shows)
        if not words and shows != "keep" and privacy.private(self.draft, policy["media"] or shows == "rules"):
            words = "Private widgets are hidden while the computer is locked, so this one will never show."
        return words + " Change that under Panel, Privacy." if words else "Hidden until the computer locks."

    def paper_state(self):
        used = "paper" in self.draft
        self.remove_paper.setEnabled(used)
        self.move_paper.setEnabled(self.paper_image is not None or
                                   self.draft.get("paper") in self.editor.players.paths)
        self.paper_button.setText("Replace image…" if used else "Choose image…")
        self.paper_note.setText(
            "Drag and zoom to frame the image. Fill opacity controls its visibility."
            if self.paper_image else "Image unavailable. Using the fill color."
            if used else "Still images only. Animation is available for the panel wallpaper."
        )
        self.paper_button.setToolTip(ui.tip(Path(self.paper_image.path).name) if self.paper_image else "")

    def paper_foreground(self):
        """Freeze the preview once. Dragging only moves the image beneath this layer."""
        if self.draft["source"] == "terminal":
            return None
        values = self.redraw()
        if values is None:
            return None
        widget = dict(typefaces.inherit(self.draft, self.editor.doc),
                      background_opacity=0, _foreground_only=True)
        return pixmap(render.tile(widget, {**values, "_papers": {}}))

    def frame_paper(self):
        key = self.draft.get("paper")
        if self.paper_image is None:
            path = self.editor.players.paths.get(key)
            if not path:
                return
            try:
                self.paper_image = clips.Paper(path)
            except (OSError, ValueError) as exc:
                W.QMessageBox.warning(self, "Cannot use background", str(exc))
                return
            self.paper_state()
        source = SimpleNamespace(frame=self.paper_image.image, path=Path(self.paper_image.path),
                                 animated=False, paused=False)
        dialog = Framing(self, source, media.paper_crop(self.draft),
                         widget_size=(self.draft["width"], self.draft["height"]),
                         foreground=self.paper_foreground())
        if self.draft["source"] in styles.MEDIA:
            # A full-frame photo or video can hide the entire background.
            dialog.overlay.setChecked(False)
        self.timer.stop()
        try:
            if dialog.exec():
                crop = dialog.crop
                if crop == media.Crop():
                    self.draft.pop("paper_crop", None)
                else:
                    self.draft["paper_crop"] = dict(zoom=crop.zoom, x=crop.x, y=crop.y)
                self.changed()
        finally:
            self.timer.start()
            dialog.deleteLater()

    def choose_paper(self):
        path = W.QFileDialog.getOpenFileName(
            self, "Choose a still background", "",
            "Still images (*.jpg *.jpeg *.png *.webp *.gif *.JPG *.JPEG *.PNG *.WEBP *.GIF)"
        )[0]
        if not path:
            return
        path = str(Path(path).resolve())
        try:
            image = clips.Paper(path)
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Cannot use background", str(exc))
            return
        others = {w["paper"] for w in self.editor.doc["widgets"]
                  if "paper" in w and w is not self.original_widget}
        key = next((k for k in others if self.editor.players.paths.get(k) == path), None)
        if key is None and len(others) >= theme.MAX_PAPERS:
            W.QMessageBox.warning(self, "Widget backgrounds", "Use at most 16 different images per dashboard.")
            return
        self.draft.pop("paper_crop", None)
        self.draft["paper"] = key or uuid4().hex
        self.paper_image = image
        self.paper_state()
        if not self.fields["background_opacity"].value():
            self.fields["background_opacity"].setValue(100)
        self.changed()

    def clear_paper(self):
        self.draft.pop("paper", None)
        self.draft.pop("paper_crop", None)
        self.paper_image = None
        self.paper_state()
        self.changed()

    def choose_typeface(self):
        picker = fontbox.Picker(self, self.draft.get("typeface"), mono=self.style["kind"] == "terminal",
                                default=self.editor.doc.get("typeface"))
        if picker.exec():
            if picker.choice:
                self.draft["typeface"] = picker.choice
            else:
                self.draft.pop("typeface", None)
            self.changed()
        picker.deleteLater()

    def update_typeface(self, kind):
        mono = kind == "terminal"
        own = self.draft.get("typeface")
        default = self.editor.doc.get("typeface")
        choice = own or default
        label = fontbox.caption(choice, mono)
        if not own and default:
            label = "Dashboard · " + label
        self.type_button.setText(label + "…")
        self.type_button.setToolTip(label + ". Choose a system font or restore the dashboard default.")
        for key in ("font", "weight"):
            self.fields[key].setEnabled(not choice and not mono)

    def reset_widget(self):
        self.loading = True
        self.clear_paper()
        self.draft.pop("typeface", None)
        kind = self.fields["kind"].currentData()
        look, accent, fill = self.fresh
        self.style = styles.DEFAULTS | look | {"kind": kind}
        self.draft["accent"] = accent
        self.presets.setCurrentIndex(0)
        defaults = self.style | dict(opacity=100, background_opacity=round(fill * 100))
        defaults |= {key: self.fields[key].value() for key in ("width", "height")}
        for row in list(self.bands.rows):
            self.bands.drop(row)
        self.unit.clear()
        self.pace.setCurrentIndex(0)
        for key, field in self.fields.items():
            if isinstance(field, W.QComboBox):
                field.setCurrentIndex(field.findData(defaults[key]))
            elif isinstance(field, W.QCheckBox):
                field.setChecked(defaults[key])
            else:
                field.setValue(defaults[key])
        self.loading = False
        self.changed()

    def frame_video(self):
        player = self.player()
        if not player or player.frame is None:
            return
        photo = self.style["kind"] == "photo"
        if photo:
            # Hold this picture while it is being placed.
            player.paused = True
        size = render.content_box(self.draft, self.style)[2:]
        dialog = Framing(
            self,
            player,
            render.video_crop(self.style),
            video_size=size,
            fit=self.style["fit"],
        )
        self.timer.stop()
        try:
            if dialog.exec():
                crop = dialog.crop
                self.style.update(
                    zoom=round(crop.zoom * 100),
                    pan_x=round(crop.x * 10000),
                    pan_y=round(crop.y * 10000),
                )
                field = self.fields["fit"]
                field.setCurrentIndex(field.findData(dialog.fit_mode))
                self.changed()
        finally:
            self.timer.start()
            dialog.deleteLater()

    def set_until(self, source):
        """Another moment for the countdown, in place of the old one in the list."""
        old = self.source.currentIndex()
        if self.source.findData(source) < 0:
            self.source.addItem(clocks.title(source), source)
        replaced = not dict.__contains__(self.editor.sensors.names, self.source.itemData(old))
        self.source.setCurrentIndex(self.source.findData(source))
        if replaced and old != self.source.currentIndex():
            self.source.blockSignals(True)
            self.source.removeItem(old)
            self.source.blockSignals(False)

    def offer(self, used, src):
        """Show only the options that make a difference for this widget."""
        for key in ("fit", "history", "stroke"):
            self.data_form.setRowVisible(self.fields[key], key in used)
        for field, key in ((self.fields["minimum"], "minimum"), (self.fields["maximum"], "maximum"),
                           (self.unit, "unit"), (self.bands, "thresholds"), (self.fields["warning"], "warning")):
            self.scale_form.setRowVisible(field, key in used)
        self.tabs.setTabVisible(2, bool(used & {"unit", "thresholds"}))
        for key in ("font", "weight", "align", "font_size", "text_opacity"):
            self.typo_form.setRowVisible(self.fields[key], key in used)
        for key in ("accent", "foreground", "track", "warning_color"):
            self.typo_form.setRowVisible(self.colors[key], key in used)
        self.tabs.setTabVisible(3, "accent" in used)
        # Not drawn, but it is the widget's name in the list of layers.
        drawn = src != "terminal" and src not in styles.MEDIA
        self.data_form.labelForField(self.label).setText("Label / text" if drawn else "Name")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.loading:
            self.redraw()

    def lock_ratio(self, checked):
        self.aspect = self.draft["width"] / self.draft["height"] if checked else None
        if checked:
            self.draft["lock_ratio"] = True
        else:
            self.draft.pop("lock_ratio", None)

    def apply_size(self, index):
        if self.loading or index < 1:
            return
        self.loading = True
        width, height = self.sizes.itemData(index)
        self.fields["width"].setValue(width)
        self.fields["height"].setValue(height)
        self.aspect = width / height if self.ratio.isChecked() else None
        self.loading = False
        self.changed()

    def sync_size(self):
        width, height = self.fields["width"], self.fields["height"]
        self.loading = True
        if self.aspect and self.sender() in (width, height):
            # Clamp both dimensions together at either edge of the canvas.
            a = (
                width.value()
                if self.sender() is width
                else height.value() * self.aspect
            )
            a = max(
                64,
                64 * self.aspect,
                min(a, width.maximum(), height.maximum() * self.aspect),
            )
            width.setValue(round(a))
            height.setValue(round(a / self.aspect))
        size = (width.value(), height.value())
        index = next(
            (i for i in range(1, self.sizes.count()) if self.sizes.itemData(i) == size),
            0,
        )
        self.sizes.setCurrentIndex(index)
        self.loading = False

    def listening(self, on):
        """Open the preview again, with or without sound."""
        if self.clip_path and not self.loading:
            if self.preview_source:
                self.preview_source.close()
                self.preview_source = None
            try:
                self.preview_source = clips.player(
                    self.clip_path, volume=self.style["volume"] if on else 0
                )
            except (ValueError, OSError) as exc:
                W.QMessageBox.warning(self, "Cannot open file", str(exc))
        self.redraw()

    def sound_rows(self):
        on = self.style["kind"] == "video"
        self.data_form.setRowVisible(self.fields["sound"], on)
        self.data_form.setRowVisible(self.loudness, on)
        # Always in sight, so that it can be found before sound is on.
        self.loudness.setEnabled(self.style["sound"])
        self.percent.setText(f"{self.style['volume']}%")
        self.fields["sound"].setToolTip(
            "Sound plays from this computer while the panel shows the video"
            if sound.command(1)
            else "To hear videos, install pulseaudio-utils or pipewire"
        )
        if self.listen.isChecked():
            if not on or not self.style["sound"]:
                self.listen.setChecked(False)
            elif self.preview_source:
                self.preview_source.volume = self.style["volume"]

    def media(self):
        return self.style["kind"] in styles.MEDIA

    def player(self):
        return self.preview_source or self.editor.players.active.get(self.clip_path)

    def step(self, way):
        i = self.tabs.currentIndex() + way
        while 0 <= i < self.tabs.count():
            if self.tabs.isTabVisible(i):
                return i
            i += way
        return None

    def files_page(self, form):
        """Choose files or a folder. Their order is the playing order."""
        value = self.clip_path
        reel = value if isinstance(value, clips.Reel) else None
        self.folder = reel.folder if reel else ""
        row = W.QHBoxLayout()
        for name, fn in (
            ("Add files…", self.choose_file),
            ("Use a folder…", self.choose_folder),
        ):
            b = W.QPushButton(name)
            b.clicked.connect(lambda checked=False, f=fn: f())
            row.addWidget(b)
        form.addRow(row)
        self.files = W.QListWidget()
        self.files.setAccessibleName("Files in playing order")
        self.files.setSelectionMode(
            W.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.files.setDragDropMode(W.QAbstractItemView.DragDropMode.InternalMove)
        self.files.setTextElideMode(C.Qt.TextElideMode.ElideMiddle)
        self.files.setMinimumHeight(210)
        self.files.model().rowsMoved.connect(lambda *_: self.set_media())
        self.files.itemSelectionChanged.connect(self.files_state)
        form.addRow(self.files)
        tools = W.QHBoxLayout()
        self.files_hint = ui.label("", "muted")
        tools.addWidget(self.files_hint, 1)
        self.drop_button = W.QPushButton("Remove")
        self.drop_button.clicked.connect(self.remove_files)
        tools.addWidget(self.drop_button)
        form.addRow(tools)
        self.shuffle = W.QCheckBox("Play in random order")
        self.shuffle.setChecked(bool(reel and reel.shuffle))
        self.shuffle.toggled.connect(lambda *_: self.set_media(False))
        form.addRow(self.shuffle)
        self.seconds = W.QSpinBox()
        self.seconds.setRange(1, 86400)
        self.seconds.setSuffix(" seconds")
        self.seconds.setValue(reel.seconds if reel else 10)
        self.seconds.valueChanged.connect(lambda *_: self.set_media(False))
        self.files_form = form
        form.addRow("Show each for", self.seconds)
        self.show_files((reel.files if reel else (value,)) if value else ())
        self.files_state()

    def show_files(self, names):
        self.files.clear()
        for name in [self.folder] if self.folder else names:
            item = W.QListWidgetItem(
                ui.icon("file"), name if self.folder else Path(name).name
            )
            item.setData(C.Qt.ItemDataRole.UserRole, name)
            item.setToolTip(ui.tip(name))
            self.files.addItem(item)

    def file_names(self):
        role = C.Qt.ItemDataRole.UserRole
        return tuple(self.files.item(i).data(role) for i in range(self.files.count()))

    def files_state(self):
        count = self.files.count()
        self.drop_button.setEnabled(bool(self.files.selectedItems()))
        if self.folder:
            total = len(clips.Reel((), self.folder, kind=self.media_kind).list())
            hint = f"{total} found. New files are picked up automatically."
        else:
            hint = "Drag to change the order." if count > 1 else ""
        self.files_hint.setText(hint)
        self.shuffle.setEnabled(count > 1 or bool(self.folder))

    def seconds_row(self, kind):
        self.files_form.setRowVisible(self.seconds, kind == "photo")

    def remove_files(self):
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))
        if not self.files.count():
            self.folder = ""
        self.set_media()

    def choose_file(self):
        kind = self.media_kind
        pattern = " ".join("*" + s for s in sorted(clips.SUFFIXES[kind]))
        names = W.QFileDialog.getOpenFileNames(
            self, f"Choose {kind}s", "", f"{FILTERS[kind]} ({pattern});;All files (*)"
        )[0]
        if not names:
            return
        old = () if self.folder else self.file_names()
        names = [str(Path(n).resolve()) for n in names]
        if len(old) + len(names) == 1:
            # Explain at once why a single file does not work.
            try:
                media.Background(names[0], widget=True).close()
            except (ValueError, OSError) as exc:
                W.QMessageBox.warning(self, "Cannot open file", str(exc))
                return
        self.folder = ""
        self.show_files([*old, *names][: clips.FILES])
        self.set_media()

    def choose_folder(self):
        name = W.QFileDialog.getExistingDirectory(self, "Choose a folder")
        if name:
            self.folder = str(Path(name).resolve())
            self.show_files(())
            self.set_media()

    def set_media(self, reopen=True):
        """Apply the Files page. Settings alone do not restart the preview."""
        if self.loading:
            return
        kind = self.media_kind
        names = self.file_names()
        if not names:
            value = None
        elif len(names) == 1 and not self.folder and kind == "video":
            value = names[0]
        else:
            value = clips.Reel(
                () if self.folder else names,
                self.folder,
                self.shuffle.isChecked(),
                self.seconds.value(),
                kind,
            )
        self.clip_path = value
        linked = clips.ids(self.editor.doc)
        self.clip_id = next(
            (
                key
                for key, known in self.editor.players.paths.items()
                if known == value and linked.get(key) == kind
            ),
            uuid4().hex,
        )
        if (
            not reopen
            and isinstance(value, clips.Reel)
            and isinstance(self.preview_source, clips.Show)
        ):
            self.preview_source.reel = value
        else:
            if self.preview_source:
                self.preview_source.close()
                self.preview_source = None
            if value:
                try:
                    self.preview_source = clips.player(
                        value, volume=self.style["volume"] * self.listen.isChecked()
                    )
                except (ValueError, OSError) as exc:
                    W.QMessageBox.warning(self, "Cannot open file", str(exc))
        self.files_state()
        if self.creating:
            self.label.setText(kind.upper())
        self.changed()

    def source_changed(self):
        if self.loading:
            return
        key = self.source.currentData()
        names = self.editor.sensors.names
        if key and sensors.automatic(self.label.text(), self.draft["source"], names):
            self.label.setText(sensors.caption(key, names))
        self.changed()

    def pick(self, key):
        color = self.draft[key] if key == "accent" else self.style[key]
        selected = W.QColorDialog.getColor(G.QColor(color), self)
        if selected.isValid():
            (self.draft if key == "accent" else self.style)[key] = selected.name()
            self.changed()

    def preset(self, index):
        name = self.presets.itemText(index)
        if name not in styles.PRESETS:
            return
        self.loading = True
        defaults = styles.DEFAULTS | styles.PRESETS[name]
        for key in (
            *styles.COLORS,
            "font",
            "gradient",
            "radius",
            "shadow",
            "border",
            "border_opacity",
        ):
            self.style[key] = defaults[key]
            field = self.fields.get(key)
            if isinstance(field, W.QComboBox):
                field.setCurrentIndex(field.findData(defaults[key]))
            elif field is not None:
                field.setValue(defaults[key])
        self.draft["accent"] = styles.ACCENTS[name]
        self.loading = False
        self.changed()

    def changed(self, *args):
        if self.loading:
            return
        self.sync_size()
        for key, field in self.fields.items():
            if key in ("width", "height"):
                self.draft[key] = field.value()
            elif key in ("opacity", "background_opacity"):
                self.draft[key] = field.value() / 100
            else:
                self.style[key] = (
                    field.currentData()
                    if isinstance(field, W.QComboBox)
                    else field.isChecked()
                    if isinstance(field, W.QCheckBox)
                    else field.value()
                )
        self.style["unit"] = self.unit.text().strip()
        self.style["thresholds"] = self.bands.text()
        self.draft.pop("refresh", None)
        if self.pace.currentData():
            self.draft["refresh"] = self.pace.currentData()
        kind = self.style["kind"]
        self.update_typeface(kind)
        video = kind in styles.MEDIA
        special = kind in styles.SPECIAL
        if video and kind != self.media_kind:
            self.media_kind = kind
            self.set_media()
        self.tabs.setTabVisible(1, video)
        src = kind if kind == "text" or special else self.source.currentData()
        used = styles.draws(src or "", kind, self.style["meter"])
        self.offer(used, src or "")
        self.samples.setVisible(kind != "text" and not special)
        self.seconds_row(kind)
        self.back.setEnabled(self.step(-1) is not None)
        self.next.setVisible(self.step(1) is not None)
        self.source.setEnabled(kind != "text" and not special)
        self.data_form.setRowVisible(self.source, not special)
        self.data_form.setRowVisible(self.player_field, kind == "playing")
        self.data_form.setRowVisible(self.output_field, kind == "levels")
        self.data_form.setRowVisible(self.fields["meter"], kind == "levels")
        self.data_form.setRowVisible(self.fields["fit"], video)
        self.data_form.setRowVisible(self.frame_button, video)
        self.tip.setText(
            "Choose files or a folder under Files. They stay on this computer."
            if video
            else "Shows the terminal you open in Scry88. The widget itself cannot run anything. Set the text size under Text and color."
            if kind == "terminal"
            else "Shows what your media players report. Covers appear when the player offers them as a file. Nothing is downloaded."
            if kind == "playing"
            else "Follows the sound of the output you choose, never a microphone. Nothing is recorded."
            if kind == "levels"
            else BOARD_TIPS[kind]
            if kind in styles.BOARDS
            else self.default_tip
        )
        if video:
            self.draft["clip"] = self.clip_id
        else:
            self.draft.pop("clip", None)
        if self.preview_source:
            self.preview_source.paused = not video
        self.sound_rows()
        self.timer.setInterval(
            round(1000 / media.FPS) if kind in ("video", "levels") else 250 if special else 1000
        )
        self.data_form.setRowVisible(self.clock, src in units.TIMES)
        until = bool(src) and src.startswith("until.")
        self.data_form.setRowVisible(self.until_field, until)
        if until:
            self.until_field.show_source(src)
        parts = styles.parts(src or "", kind)
        for key in styles.FLAGS:
            self.data_form.setRowVisible(self.fields[key], key in parts)
            self.fields[key].setText(parts.get(key, ""))
        self.draft.pop("player", None)
        if kind == "playing" and self.player_field.currentData():
            self.draft["player"] = self.player_field.currentData()
        self.draft.pop("clock", None)
        if src in units.TIMES and self.clock.currentData():
            self.draft["clock"] = self.clock.currentData()
        # Kept for when the widget becomes a gauge again. But a mistake nobody can see or change must not stay.
        broken = {
            k for keys, bad in (
                (("minimum", "maximum"), self.style["minimum"] >= self.style["maximum"]),
                (("unit",), not self.style["unit"].isprintable()),
                (("thresholds",), not styles.ordered(self.style["thresholds"])),
            ) if bad for k in keys if k not in used
        }
        self.editor.pending_source = src
        self.editor.draft_graph = src if kind == "graph" else None
        self.draft.update(
            source=src,
            label=self.label.text(),
            style={
                k: v
                for k, v in self.style.items()
                if (v != styles.DEFAULTS[k] or k == "kind")
                and k not in broken
            },
        )
        for key, btn in self.colors.items():
            color = self.draft[key] if key == "accent" else self.style[key]
            btn.setText(color)
            swatch = G.QPixmap(32, 14)
            swatch.fill(G.QColor(color))
            btn.setIcon(G.QIcon(swatch))
        for i, (pos, dim) in enumerate([("x", "width"), ("y", "height")]):
            self.draft[pos] = min(
                self.editor.size_px[i] - self.draft[dim],
                (self.original_widget or self.draft)[pos],
            )
        self.when_problem = self.set_condition()
        self.set_private()
        self.redraw()

    def redraw(self):
        w = self.draft
        key = w["source"]
        kind = self.style["kind"]
        issue = ""
        culprit = None
        if kind in styles.MEDIA:
            existing = {
                item["clip"]
                for item in self.editor.doc["widgets"]
                if item is not self.original_widget and item["source"] == kind
            }
            limit = theme.CLIPS[kind]
            if len(existing | {self.clip_id}) > limit:
                issue = f"This dashboard already has {limit} different {kind} widgets. Change one of those instead."
            elif not self.clip_path:
                issue = f"Choose {kind}s, or a folder of them."
            elif self.preview_source and self.preview_source.error:
                issue = self.preview_source.error
            elif (
                isinstance(self.clip_path, str)
                and not self.preview_source
                and self.clip_path not in self.editor.players.active
            ):
                issue = "This clip is unavailable. Select the file again."
        elif kind not in ("text", *styles.SPECIAL) and self.source.currentText() != self.source.itemText(
            self.source.currentIndex()
        ):
            issue, culprit = "Select a sensor from the filtered list.", self.source
        elif kind in NUMERIC and isinstance(key, str) and styles.wordy(key):
            issue, culprit = "This sensor has no number to draw. Choose another one, or use Value / clock.", self.fields["kind"]
        if not styles.printable(w["label"]) or (kind == "text" and not w["label"].strip()):
            issue, culprit = "Enter printable text.", self.label
        used = styles.draws(key if isinstance(key, str) else "", kind)
        if not issue and "minimum" in used and self.style["minimum"] >= self.style["maximum"]:
            issue, culprit = "Scale: the lowest value must be below the highest.", self.fields["minimum"]
        if not issue and "unit" in used and not self.style["unit"].isprintable():
            issue, culprit = "Scale: the unit has a character that cannot be shown.", self.unit
        if not issue and "thresholds" in used and not styles.ordered(self.style["thresholds"]):
            issue, culprit = "Scale: put the lowest color first, and use each value once.", self.bands
        issue = issue or self.when_problem
        self.point(culprit)
        self.finish.setEnabled(not issue)
        self.more.setEnabled(not issue or self.creating)
        if issue == "Enter printable text.":
            self.note.setText(issue)
            return
        if not issue:
            theme.validate({**self.editor.doc, "widgets": [w]})
        vals = self.editor.values
        if kind in styles.MEDIA:
            player = self.player()
            frame = player.frame if player else None
            vals = {**vals, "_clips": {self.clip_id: frame} if frame else {}}
            name = (
                self.clip_path.title
                if isinstance(self.clip_path, clips.Reel)
                else Path(self.clip_path or "").name
            )
            self.note.setText(
                issue
                or (
                    f"{name} · {w['width']} × {w['height']} px"
                    if frame
                    else f"No {kind}s can be shown from {name} right now."
                )
            )
            self.frame_button.setEnabled(bool(frame))
        elif kind == "terminal":
            cols, rows = terminal.grid(typefaces.inherit(w, self.editor.doc))
            shared = isinstance(vals.get("terminal"), dict)
            self.note.setText(issue or f"{cols} columns × {rows} rows of text" + ("" if shared else ". Empty until you share your terminal"))
        elif kind in styles.MUSIC:
            feed = getattr(self.editor.sensors, kind)
            found = feed.read({w.get("player", "")} if kind == "playing" else {self.style["meter"]})
            vals = {**vals, kind: found}
            self.note.setText(issue or f"{w['width']} × {w['height']} px")
        else:
            if self.pretend.isChecked() and kind != "text":
                vals = self.pretended(key, vals)
            self.sensor_note(issue, key, vals, w)
        self.draw_preview(w, vals)
        return vals

    def point(self, culprit):
        """Outline the control that needs attention, and only that one."""
        for field in (self.source, self.fields["kind"], self.label, self.fields["minimum"], self.unit, self.bands):
            bad = field is culprit
            if bool(field.property("bad")) != bad:
                field.setProperty("bad", bad)
                for part in (field, *field.findChildren(W.QWidget)):
                    part.setProperty("bad", bad)
                    part.style().unpolish(part)
                    part.style().polish(part)

    def pretended(self, key, vals):
        """Made-up readings across the widget's scale."""
        if styles.wordy(key):
            return {**vals, key: health.SAMPLE.get(key, "Sample")}
        low, high = self.style["minimum"], max(self.style["maximum"], self.style["minimum"] + 1)
        amount = low + (high - low) * self.amount.value() / 100
        unit = alerts.unit(key)
        shown = round(amount) if unit == "%" else f"{amount:.0f}{unit}"
        wave = [amount * (0.55 + 0.45 * ((i * 7 + i // 3) % 11) / 10) for i in range(119)] + [amount]
        return {**vals, key: shown, "_history": {**vals.get("_history", {}), key: tuple(wave)}}

    def fill_menu(self):
        """Presets first, then files."""
        menu = self.more.menu()
        menu.clear()
        able = self.style["kind"] not in styles.SPECIAL and self.finish.isEnabled()
        have = widgetfile.presets()

        def add(where, words, fn, on=True):
            act = where.addAction(words.replace("&", "&&"))
            act.setEnabled(on)
            act.triggered.connect(lambda *_: self.attempt(fn))

        for name, file in have.items():
            add(menu, name, lambda f=file: self.adopt(widgetfile.read(f)))
        if have:
            menu.addSeparator()
        add(menu, "Save as preset…", self.save_preset, able)
        if have:
            gone = menu.addMenu("Delete preset")
            for name in have:
                add(gone, name, lambda n=name: widgetfile.forget(n))
        menu.addSeparator()
        add(menu, "Open widget file…", self.open_file)
        add(menu, "Save widget file…", self.save_file, able)
        add(menu, "Show as text…", self.show_text, able)

    def attempt(self, fn):
        try:
            fn()
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, self.windowTitle(), str(exc))

    def spec(self, name=""):
        return widgetfile.spec_of(typefaces.inherit(self.draft, self.editor.doc), self.editor.sensors.names, name)

    def save_preset(self):
        name, ok = W.QInputDialog.getText(self, "Save as preset", "Name", text=self.draft["label"])
        if ok and name.strip():
            widgetfile.keep(self.spec(name))
            self.note.setText("Saved as a preset. Find it under Presets and files.")

    def open_file(self):
        path = W.QFileDialog.getOpenFileName(self, "Open widget file", "", f"Widget (*{widgetfile.SUFFIX})")[0]
        if path:
            self.adopt(widgetfile.read(path))

    def save_file(self):
        self.editor.save_widget(self, self.draft)

    def show_text(self):
        box = widgetbox.Text(self, widgetfile.dump(self.spec()))
        if box.exec() and box.spec:
            self.adopt(box.spec)
        box.deleteLater()

    def adopt(self, spec):
        """Go on with another widget in this place."""
        w = widgetbox.adopt(self, spec, self.editor.sensors.names)
        if w is None:
            return
        for (pos, size), limit in zip((("x", "width"), ("y", "height")), self.editor.size_px):
            w[size] = min(w[size], limit)
            w[pos] = min(self.draft[pos], limit - w[size])
        for key in ("group", "locked", "visible", "lock_ratio", "private", "other", "linked", "paper", "paper_crop"):
            if key in self.draft:
                w[key] = self.draft[key]
        if "linked" in w:
            # Its partners would follow another size.
            w |= {k: self.draft[k] for k in ("x", "y", "width", "height")}
        # Dashboard colors stay linked where the new widget has the same color.
        old, new = ({"accent": d["accent"], **styles.DEFAULTS, **d.get("style", {})} for d in (self.draft, w))
        if uses := {k: v for k, v in self.draft.get("uses", {}).items() if old[k] == new[k]}:
            w["uses"] = uses
        self.other = w
        self.done(AGAIN)

    def sensor_note(self, issue, key, vals, w):
        self.note.setText(
            issue
            or (
                "Waiting for a reading…"
                if key != "text" and key not in vals
                else f"{w['width']} × {w['height']} px   ·   {key}"
            )
        )

    def draw_preview(self, w, vals):
        if self.paper_image is not None and "paper" in w:
            vals = {**vals, "_papers": {w["paper"]: self.paper_image}}
        tile = render.tile(typefaces.inherit(w, self.editor.doc), vals)
        bg = render.Image.new("RGB", tile.size, self.editor.doc["background"])
        if self.editor.wall is not None:
            x, y = w["x"], w["y"]
            bg = self.editor.wall.crop((x, y, x + w["width"], y + w["height"]))
        bg.paste(tile, mask=tile)
        self.preview.setPixmap(
            pixmap(bg).scaled(
                self.preview.size(),
                C.Qt.AspectRatioMode.KeepAspectRatio,
                C.Qt.TransformationMode.SmoothTransformation,
            )
        )

    def done(self, result):
        self.timer.stop()
        if self.preview_source:
            self.preview_source.close()
            self.preview_source = None
        self.editor.pending_source = None
        self.editor.draft_graph = None
        super().done(result)
