"""Parts of the design page: header, widget gallery, canvas and side panel."""

from . import arrange, clocks, grid, orient, render, sensors, styles, tuner, ui, units
from .qt import C, G, W, pixmap

MIME = "application/x-scry88-widget"
# key: name, icon, color, style kind, sensors by preference, size
KINDS = {
    "gauge": ("Gauge", "gauge", ui.TEAL, "gauge", ("cpu",), (228, 228)),
    "bar": ("Bar", "bar", ui.AMBER, "bar", ("memory",), (228, 228)),
    "graph": ("Graph", "graph", ui.BLUE, "graph", ("cpu",), (468, 228)),
    "number": ("Number", "number", ui.VIOLET, "value", ("gpu0.temperature", "cpu.temperature", "memory"), (228, 228)),
    "clock": ("Clock", "clock", ui.AMBER, "value", ("time",), (348, 168)),
    "date": ("Date", "date", ui.TEAL, "value", ("date",), (348, 168)),
    "datetime": ("Date and time", "datetime", ui.VIOLET, "value", ("datetime",), (348, 228)),
    "text": ("Text", "text", ui.BLUE, "text", ("text",), (348, 108)),
    "video": ("Video", "video", ui.VIOLET, "video", ("video",), (348, 228)),
    "photo": ("Photo", "photo", "#ff7d9c", "photo", ("photo",), (348, 228)),
    "terminal": ("Terminal", "terminal", "#7ee787", "terminal", ("terminal",), (948, 348)),
    "playing": ("Now playing", "playing", ui.TEAL, "playing", ("playing",), (588, 228)),
    "levels": ("Sound levels", "levels", ui.BLUE, "levels", ("levels",), (468, 228)),
    "world": ("World clock", "world", ui.TEAL, "value", ("zone.UTC",), (348, 168)),
    "countdown": ("Countdown", "countdown", ui.VIOLET, "value", ("until.",), (348, 168)),
    "timer": ("Timer", "stopwatch", ui.AMBER, "value", ("timer.1",), (348, 168)),
    "calendar": ("Calendar", "calendar", ui.BLUE, "calendar", ("calendar",), (408, 348)),
    "reminders": ("Reminders", "reminders", "#ff7d9c", "reminders", ("reminders",), (468, 228)),
    "network": ("Network", "network", ui.TEAL, "graph", ("net.",), (468, 228)),
    "cores": ("Cores", "cores", ui.BLUE, "cores", ("cores",), (468, 228)),
    "jobs": ("Jobs", "jobs", "#7ff0a0", "jobs", ("jobs",), (468, 228)),
    "top": ("Programs", "top", ui.AMBER, "top", ("top",), (468, 288)),
}
ACCENTS = (ui.TEAL, ui.BLUE, ui.AMBER, ui.VIOLET, "#ff7d9c", "#b6ff3c", "#ffffff")


def build(kind, editor):
    """A ready-to-use widget that matches the dashboard it joins."""
    name, _, _, shape, wanted, size = KINDS[kind]
    names = editor.sensors.names
    source = next((s for s in wanted if s in names), wanted[-1])
    shaped = {"kind": shape}
    if kind == "datetime":
        shaped["align"] = "center"
    elif kind == "network":
        source = next((k for k in names if k.startswith("net.") and k.endswith(".rx") and sensors.connected(k)), "net.eth0.rx")
        # In MB/s. A home connection rarely fills more.
        shaped["maximum"] = 20
    elif kind == "countdown":
        source = next(k for k in names if k.startswith("until."))
    style, accent, background = styles.matching(editor.doc["widgets"])
    return dict(
        source=source,
        label=sensors.caption(source, names),
        x=0,
        y=0,
        width=min(size[0], editor.size_px[0]),
        height=min(size[1], editor.size_px[1]),
        accent=accent,
        opacity=1,
        background_opacity=background,
        style={**style, **shaped},
    )


class Card(W.QToolButton):
    """Click to add a widget, or drag it to a spot on the canvas."""

    def __init__(self, editor, kind):
        super().__init__()
        self.kind = kind
        self.start = None
        name, symbol, color, *_ = KINDS[kind]
        self.setObjectName("kind")
        self.setText(name)
        self.setIcon(ui.icon(symbol, color))
        self.setIconSize(C.QSize(24, 24))
        self.setToolButtonStyle(C.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
        self.setToolTip(f"Click to add a {name.lower()}, or drag it onto the canvas")
        self.setAccessibleName(f"Add {name.lower()}")
        self.clicked.connect(lambda: editor.add_kind(kind))

    def mousePressEvent(self, event):
        self.start = event.position()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        far = (
            self.start is not None
            and (event.position() - self.start).manhattanLength()
            >= W.QApplication.startDragDistance()
        )
        if not far:
            super().mouseMoveEvent(event)
            return
        self.start = None
        self.setDown(False)
        drag = G.QDrag(self)
        data = C.QMimeData()
        data.setData(MIME, self.kind.encode())
        drag.setMimeData(data)
        drag.setPixmap(self.icon().pixmap(36, 36))
        drag.exec(C.Qt.DropAction.CopyAction)


class Canvas(W.QGraphicsView):
    """Accepts widgets from the gallery and zooms with Ctrl+wheel."""

    def __init__(self, scene, editor):
        super().__init__(scene)
        self.editor = editor
        self.setAcceptDrops(True)
        self.setFrameShape(W.QFrame.Shape.NoFrame)
        self.setAccessibleName("Dashboard canvas")
        self.setAccessibleDescription(
            "Page Up and Page Down select a widget. Arrow keys move it. Delete removes it."
        )

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        kind = bytes(event.mimeData().data(MIME)).decode(errors="replace")
        if kind not in KINDS:
            return
        event.acceptProposedAction()
        spot = self.mapToScene(event.position().toPoint())
        # Finish the drag before a dialog or a rebuild of the scene.
        C.QTimer.singleShot(0, lambda: self.editor.add_kind(kind, spot))

    def wheelEvent(self, event):
        if event.modifiers() & C.Qt.KeyboardModifier.ControlModifier:
            turn = event.angleDelta().y()
            if turn:
                self.editor.zoom_by(1.15 if turn > 0 else 1 / 1.15)
            event.accept()
        else:
            super().wheelEvent(event)


def actions(e):
    """Commands with shortcuts. The window owns them, so shortcuts always work."""
    e.actions_by_name = {}
    for name, fn, shortcut, symbol in [
        ("Themes", e.themes, "Ctrl+T", "themes"),
        ("Open…", e.load, "Ctrl+O", None),
        ("Save", e.save_now, "Ctrl+S", None),
        ("Save as…", e.save, "Ctrl+Shift+S", None),
        ("Save picture…", e.export, None, None),
        ("Backups…", e.backups, None, None),
        ("Check dashboard…", e.checkup, None, None),
        ("Dashboard font…", e.dashboard_font, None, None),
        ("Try for 15 seconds", lambda: e.on_try and e.on_try(15), None, None),
        ("Try for 30 seconds", lambda: e.on_try and e.on_try(30), None, None),
        ("Try for 1 minute", lambda: e.on_try and e.on_try(60), None, None),
        ("Send to panel", e.save_and_apply, "Ctrl+Return", "send"),
        ("Undo", e.undo, "Ctrl+Z", "undo"),
        ("Redo", e.redo, "Ctrl+Shift+Z", "redo"),
        ("Choose wallpaper…", e.wallpaper, None, None),
        ("Move and zoom…", e.reframe, None, None),
        ("Remove wallpaper", e.clear, None, None),
        ("Build a custom widget…", e.create_widget, "Ctrl+N", None),
        ("Open widget file…", e.import_widget, None, None),
        ("Save widget file…", e.export_widget, None, None),
        ("Copy widgets", e.copy_widgets, "Ctrl+C", None),
        ("Paste widgets", e.paste_widgets, "Ctrl+V", None),
        ("Duplicate", e.duplicate, "Ctrl+D", "copy"),
        ("Remove", e.remove, None, "trash"),
        ("Zoom in", lambda: e.zoom_by(1.25), "Ctrl+=", "plus"),
        ("Zoom out", lambda: e.zoom_by(0.8), "Ctrl+-", "minus"),
        ("Fit to window", lambda: e.set_zoom(None), "Ctrl+0", "fit"),
    ]:
        action = G.QAction(name, e)
        if symbol:
            action.setIcon(ui.icon(symbol))
        if shortcut:
            action.setShortcut(shortcut)
            action.setToolTip(f"{name.rstrip('…')} ({shortcut.replace('Return', 'Enter')})")
        action.triggered.connect(lambda checked=False, f=fn: f())
        e.addAction(action)
        e.actions_by_name[name] = action


def flat(e, name):
    b = W.QToolButton()
    b.setDefaultAction(e.actions_by_name[name])
    b.setIconSize(C.QSize(19, 19))
    b.setToolButtonStyle(C.Qt.ToolButtonStyle.ToolButtonIconOnly)
    b.setAccessibleName(name)
    return b


def drop_down(e, text, symbol, names):
    b = W.QPushButton(ui.icon(symbol), text)
    b.setObjectName("menu")
    menu = W.QMenu(b)
    for name in names:
        if name:
            menu.addAction(e.actions_by_name[name])
        else:
            menu.addSeparator()
    b.setMenu(menu)
    return b


class Fade(W.QSlider):
    """Wallpaper opacity inside a menu. The menu keeps the keyboard and passes on the keys that move a slider."""

    KEYS = {getattr(C.Qt.Key, "Key_" + k) for k in ("Left", "Right", "Home", "End", "PageUp", "PageDown")}

    def __init__(self, e, menu):
        super().__init__(C.Qt.Orientation.Horizontal)
        self.setRange(0, 100)
        self.setPageStep(10)
        self.setMinimumWidth(ui.px(130))
        self.setAccessibleName("Wallpaper opacity")
        self.setFocusPolicy(C.Qt.FocusPolicy.NoFocus)
        self.number = ui.label("")
        self.number.setMinimumWidth(self.number.fontMetrics().horizontalAdvance("100%") + 4)
        self.box = box = W.QWidget()
        box.setObjectName("fade")
        box.setAttribute(C.Qt.WidgetAttribute.WA_StyledBackground)
        # A click beside the slider must not close the menu.
        box.setAttribute(C.Qt.WidgetAttribute.WA_NoMousePropagation)
        box.setToolTip("Lower it to let the dashboard's background color show through")
        line = W.QHBoxLayout(box)
        line.setContentsMargins(14, 4, 14, 4)
        line.addWidget(W.QLabel("Opacity"))
        line.addWidget(self, 1)
        line.addWidget(self.number)
        self.action = W.QWidgetAction(menu)
        self.action.setDefaultWidget(box)
        self.valueChanged.connect(e.set_fade)
        menu.aboutToHide.connect(e.finish_fade)
        menu.aboutToHide.connect(lambda: self.mark(None))
        menu.hovered.connect(self.mark)
        menu.installEventFilter(self)

    def show_value(self, percent, usable):
        blocked = self.blockSignals(True)
        self.setValue(percent)
        self.blockSignals(blocked)
        self.number.setText(f"{percent}%")
        self.action.setEnabled(usable)

    def mark(self, action):
        """Show that the keyboard or pointer is on this row, as on the other rows."""
        self.box.setStyleSheet("#fade { background: %s; border-radius: 6px; }" % ("#26384f" if action is self.action else "transparent"))

    def eventFilter(self, menu, event):
        if event.type() == C.QEvent.Type.KeyPress and event.key() in self.KEYS and menu.activeAction() is self.action:
            self.keyPressEvent(event)
            return True
        return False


def facing(e):
    """Landscape or portrait, with the current choice on the button."""
    e.facing = W.QPushButton()
    e.facing.setObjectName("menu")
    e.facing.setToolTip("Match how your panel is mounted. Your widgets are rearranged to fit.")
    menu = W.QMenu(e.facing)
    group = G.QActionGroup(menu)
    e.angles = {}
    for angle, name in orient.NAMES.items():
        action = menu.addAction(
            ui.icon("landscape" if orient.landscape(angle) else "portrait"), name
        )
        action.setCheckable(True)
        action.triggered.connect(lambda checked=False, a=angle: e.turn(a))
        group.addAction(action)
        e.angles[angle] = action
    menu.addSeparator()
    again = menu.addAction("Arrange this side again from the other")
    again.triggered.connect(lambda checked=False: e.arrange_again())
    e.again_action = again
    e.facing.setMenu(menu)
    return e.facing


def header(e):
    frame = W.QFrame()
    frame.setObjectName("header")
    line = W.QHBoxLayout(frame)
    line.setContentsMargins(16, 9, 14, 9)
    line.setSpacing(8)
    e.name = ui.label("", "title")
    e.name.setTextFormat(C.Qt.TextFormat.PlainText)
    e.state = ui.label("")
    line.addWidget(e.name)
    line.addSpacing(4)
    line.addWidget(e.state)
    line.addStretch()
    line.addWidget(flat(e, "Undo"))
    line.addWidget(flat(e, "Redo"))
    line.addWidget(facing(e))
    b = W.QPushButton(ui.icon("arrange"), "Arrange")
    b.setObjectName("menu")
    b.setToolTip("Align and space the selected widgets")
    b.setMenu(arrange.menu(e))
    line.addWidget(b)
    paper = drop_down(e, "Wallpaper", "wallpaper", ("Choose wallpaper…", "Move and zoom…", None, "Remove wallpaper"))
    e.fade = Fade(e, paper.menu())
    paper.menu().insertAction(paper.menu().actions()[2], e.fade.action)
    line.addWidget(paper)
    line.addWidget(
        drop_down(
            e,
            "File",
            "file",
            (
                "Open…",
                "Save",
                "Save as…",
                "Backups…",
                "Check dashboard…",
                "Dashboard font…",
                None,
                "Try for 15 seconds",
                "Try for 30 seconds",
                "Try for 1 minute",
                None,
                "Build a custom widget…",
                "Open widget file…",
                "Save widget file…",
                None,
                "Save picture…",
            ),
        )
    )
    e.try_button = drop_down(e, "Try", "panel", ("Try for 15 seconds", "Try for 30 seconds", "Try for 1 minute"))
    e.try_button.setToolTip("Show this design on your panel for a moment, without saving it")
    e.try_button.hide()
    line.addWidget(e.try_button)
    e.header = line
    e.menus = [b for b in frame.findChildren(W.QPushButton) if b.objectName() == "menu"]
    for b in e.menus:
        b.setProperty("full", b.text())
        b.setAccessibleName(b.text())
    e.send_button = W.QPushButton(ui.icon("send", "#04231f"), "Send to panel")
    e.send_button.setObjectName("primary")
    e.send_button.setToolTip("Save this dashboard and show it on your panel (Ctrl+Enter)")
    e.send_button.clicked.connect(lambda: e.save_and_apply())
    e.send_button.hide()
    line.addWidget(e.send_button)
    return frame


def gallery(e):
    """Left side: widgets to add, and the layers already there."""
    side = W.QFrame()
    side.setObjectName("side")
    side.setFixedWidth(ui.px(236))
    box = W.QVBoxLayout(side)
    box.setContentsMargins(12, 12, 12, 12)
    box.setSpacing(8)
    line = W.QHBoxLayout()
    line.addWidget(ui.label("Add a widget", "section"))
    line.addStretch()
    e.count = ui.label("")
    e.count.setToolTip("Widgets on this dashboard")
    line.addWidget(e.count)
    box.addLayout(line)
    # In a short window the cards scroll, so that their names stay readable.
    shelf = W.QScrollArea()
    shelf.setWidgetResizable(True)
    shelf.setFrameShape(W.QFrame.Shape.NoFrame)
    shelf.setHorizontalScrollBarPolicy(C.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    shelf.setFocusPolicy(C.Qt.FocusPolicy.NoFocus)
    inside = W.QWidget()
    cards = W.QGridLayout(inside)
    cards.setContentsMargins(0, 0, 0, 0)
    cards.setSpacing(7)
    e.cards = {}
    for i, kind in enumerate(KINDS):
        e.cards[kind] = Card(e, kind)
        cards.addWidget(e.cards[kind], i // 2, i % 2)
    shelf.setWidget(inside)
    shelf.setMaximumHeight(inside.sizeHint().height() + 2)
    box.addWidget(shelf, 3)
    box.addSpacing(6)
    line = W.QHBoxLayout()
    line.setSpacing(2)
    line.addWidget(ui.label("Layers", "section"))
    line.addStretch()
    e.lower_button = ui.tool("back", "Send backward", lambda: e.move_layer(-1))
    e.raise_button = ui.tool("front", "Bring forward", lambda: e.move_layer(1))
    line.addWidget(e.lower_button)
    line.addWidget(e.raise_button)
    box.addLayout(line)
    e.list = W.QListWidget()
    e.list.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection)
    e.list.setHorizontalScrollBarPolicy(C.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    e.list.setAccessibleName("Layers, back to front")
    e.list.setToolTip(
        "The last layer is in front. Ctrl-click to select several. Double-click for all options."
    )
    e.list.setMinimumHeight(ui.px(90))
    e.list.itemDoubleClicked.connect(lambda *_: e.edit_widget())
    box.addWidget(e.list, 1)
    return side


def sample(name):
    """A small real rendering of a look."""
    w = dict(
        source="cpu", label="CPU", x=0, y=0, width=196, height=112,
        accent="#ffffff", opacity=1, background_opacity=1, style={"kind": "bar"},
    )
    styles.restyle(w, name)
    back = render.Image.new("RGB", (196, 112), "#1b2b45")
    tile = render.tile(w, {"cpu": 64})
    back.paste(tile, mask=tile)
    return G.QIcon(pixmap(back))


def style_page(e):
    page = W.QWidget()
    box = W.QVBoxLayout(page)
    box.setContentsMargins(0, 12, 0, 0)
    box.setSpacing(9)
    box.addWidget(ui.label("Look", "section"))
    line = W.QHBoxLayout()
    line.setSpacing(6)
    e.scope = W.QButtonGroup(page)
    for i, text in enumerate(("Selected", "All widgets")):
        b = W.QPushButton(text)
        b.setCheckable(True)
        b.setChecked(not i)
        e.scope.addButton(b, i)
        line.addWidget(b, 1)
    box.addLayout(line)
    looks = W.QGridLayout()
    looks.setSpacing(6)
    e.looks = {}
    for i, name in enumerate(styles.LOOKS):
        b = W.QToolButton()
        b.setObjectName("look")
        b.setText(name)
        b.setIcon(sample(name))
        b.setIconSize(C.QSize(68, 39))
        b.setToolButtonStyle(C.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        b.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
        b.setAccessibleName(f"{name} look")
        b.clicked.connect(lambda checked=False, n=name: e.apply_look(n))
        looks.addWidget(b, i // 3, i % 3)
        e.looks[name] = b
    box.addLayout(looks)
    box.addSpacing(4)
    box.addWidget(ui.label("Accent color", "section"))
    line = W.QHBoxLayout()
    line.setSpacing(1)
    e.swatches = []
    for color in ACCENTS:
        b = W.QToolButton()
        b.setIcon(ui.dot(color))
        b.setIconSize(C.QSize(22, 22))
        b.setToolTip(f"Use {color}")
        b.setAccessibleName(f"Accent {color}")
        b.clicked.connect(lambda checked=False, c=color: e.set_accent(c))
        line.addWidget(b)
        e.swatches.append(b)
    line.addStretch()
    box.addLayout(line)
    e.color = W.QPushButton("Custom color…")
    e.color.clicked.connect(lambda: e.pick())
    box.addWidget(e.color)
    form = W.QFormLayout()
    form.setVerticalSpacing(8)
    for key, text in (("opacity", "Opacity"), ("background_opacity", "Background")):
        field = W.QSpinBox()
        field.setSuffix("%")
        field.setRange(0, 100)
        field.valueChanged.connect(e.update_item)
        e.controls[key] = field
        form.addRow(text, field)
    box.addLayout(form)
    box.addStretch()
    return page


class SourcePicker(W.QComboBox):
    """Keep the combo's stable indices while searching a separate list."""

    def showPopup(self):
        popup = W.QDialog(self, C.Qt.WindowType.Popup)
        popup.setWindowTitle("Shows")
        layout = W.QVBoxLayout(popup)
        search = W.QLineEdit()
        search.setPlaceholderText("Search readings…")
        search.setAccessibleName("Search readings")
        results = W.QListWidget()
        results.setAccessibleName("Matching readings")
        layout.addWidget(search)
        layout.addWidget(results)
        names = []
        for i in range(self.count()):
            name, key = self.itemText(i), str(self.itemData(i))
            names.append((name + " " + key).casefold())
            results.addItem(name)
            results.item(i).setToolTip(key)

        def filter_rows(text):
            words = text.casefold().split()
            first = -1
            for i, name in enumerate(names):
                match = all(word in name for word in words)
                results.item(i).setHidden(not match)
                if match and first < 0:
                    first = i
            results.setCurrentRow(first if words else self.currentIndex())

        def choose(*_):
            row = results.currentRow()
            if row >= 0 and not results.item(row).isHidden():
                popup.accept()

        search.textChanged.connect(filter_rows)
        search.returnPressed.connect(choose)
        results.itemClicked.connect(choose)
        results.itemActivated.connect(choose)
        down = G.QShortcut(G.QKeySequence("Down"), search)
        down.setContext(C.Qt.ShortcutContext.WidgetShortcut)
        down.activated.connect(lambda: results.setFocus())
        area = self.screen().availableGeometry()
        top = self.mapToGlobal(C.QPoint(0, 0))
        below = top.y() + self.height()
        space = area.bottom() + 1 - below
        width = min(area.width(), max(360, self.width()))
        height = min(380, max(space, top.y() - area.top()), area.height())
        x = max(area.left(), min(top.x(), area.right() + 1 - width))
        y = below if space >= height else top.y() - height
        popup.setGeometry(x, max(area.top(), min(y, area.bottom() + 1 - height)), width, height)
        filter_rows("")
        search.setFocus()
        if popup.exec():
            self.setCurrentIndex(results.currentRow())
        popup.deleteLater()
        self.hidePopup()


def data_page(e):
    page = W.QWidget()
    box = W.QVBoxLayout(page)
    box.setContentsMargins(0, 12, 0, 0)
    box.setSpacing(9)
    e.data_form = form = W.QFormLayout()
    form.setVerticalSpacing(9)
    form.setRowWrapPolicy(W.QFormLayout.RowWrapPolicy.WrapAllRows)
    source = SourcePicker()
    source.setSizeAdjustPolicy(
        W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
    )
    source.setMinimumContentsLength(12)
    for key, text in e.sensors.names.items():
        source.addItem(text, key)
    source.currentIndexChanged.connect(e.update_item)
    e.controls["source"] = source
    form.addRow("Shows", source)
    e.clock_field = W.QComboBox()
    e.clock_field.setToolTip("App setting follows Clock and temperature on the Panel page.")
    for hours, text in units.CLOCKS:
        e.clock_field.addItem(text, hours)
    e.clock_field.activated.connect(e.set_clock)
    form.addRow("Time format", e.clock_field)
    e.clock_align = W.QComboBox()
    for alignment in styles.CHOICES["align"]:
        e.clock_align.addItem(alignment.title(), alignment)
    e.clock_align.activated.connect(e.set_clock_alignment)
    form.addRow("Text alignment", e.clock_align)
    e.zone_field = W.QComboBox()
    e.zone_field.setEditable(True)
    e.zone_field.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
    e.zone_field.setToolTip("Choose a place, or type a time zone such as Europe/Rome")
    e.zone_field.addItems(clocks.CITIES)
    e.zone_field.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    e.zone_field.setMinimumContentsLength(12)
    e.zone_field.textActivated.connect(e.set_zone)
    e.zone_field.lineEdit().editingFinished.connect(lambda: e.set_zone(e.zone_field.currentText()))
    form.addRow("Time zone", e.zone_field)
    e.until_field = tuner.Until()
    e.until_field.chosen.connect(e.set_until)
    form.addRow("Counts down to", e.until_field)
    e.timers_button = W.QPushButton("Timers and reminders…")
    e.timers_button.clicked.connect(e.open_timers)
    form.addRow(e.timers_button)
    e.browse = W.QPushButton("See live readings…")
    e.browse.clicked.connect(lambda: e.browser())
    form.addRow(e.browse)
    e.files_button = W.QPushButton()
    e.files_button.clicked.connect(lambda: e.edit_widget())
    form.addRow(e.files_button)
    e.sound_field = W.QCheckBox("Play sound")
    e.sound_field.setToolTip("Preview sound here. Send to panel to keep playing after closing the designer.")
    e.sound_field.clicked.connect(lambda on: e.set_sound("sound", on))
    form.addRow(e.sound_field)
    e.volume_field = W.QSlider(C.Qt.Orientation.Horizontal)
    e.volume_field.setAccessibleName("Volume")
    e.volume_field.setRange(*styles.LIMITS["volume"])
    e.volume_field.setPageStep(10)
    # One undo step per change, not one per pixel.
    e.volume_field.setTracking(False)
    e.volume_field.valueChanged.connect(lambda n: e.set_sound("volume", n))
    form.addRow("Volume", e.volume_field)
    e.terminal_button = W.QPushButton(ui.icon("terminal"), "Open terminal")
    e.terminal_button.setToolTip("Type here. Choose Show on dashboards to put it on your panel.")
    e.terminal_button.clicked.connect(e.open_terminal)
    form.addRow(e.terminal_button)
    e.player_field = tuner.Player(e.set_player)
    form.addRow("Player", e.player_field)
    e.output_field = tuner.Output()
    form.addRow("Listens to", e.output_field)
    e.meter_field = W.QComboBox()
    for text, value in tuner.METERS:
        e.meter_field.addItem(text, value)
    e.meter_field.activated.connect(e.set_meter)
    form.addRow("Shown as", e.meter_field)
    name = W.QLineEdit()
    name.setMaxLength(64)
    name.textEdited.connect(e.update_item)
    e.controls["label"] = name
    form.addRow("Label", name)
    e.shown = {}
    for key in styles.FLAGS:
        e.shown[key] = W.QCheckBox()
        e.shown[key].clicked.connect(lambda on, k=key: e.show_part(k, on))
        form.addRow(e.shown[key])
    e.shown["show_value"].setText("Show value")
    box.addLayout(form)
    box.addSpacing(4)
    box.addWidget(ui.label("Position and size", "section"))
    cells = W.QGridLayout()
    cells.setHorizontalSpacing(8)
    cells.setVerticalSpacing(6)
    for i, (key, text) in enumerate(
        (("x", "Left"), ("y", "Top"), ("width", "Width"), ("height", "Height"))
    ):
        field = W.QSpinBox()
        if key in ("width", "height"):
            field.setKeyboardTracking(False)
        field.valueChanged.connect(e.update_item)
        field.setAccessibleName(text)
        e.controls[key] = field
        cells.addWidget(ui.label(text), i // 2 * 2, i % 2)
        cells.addWidget(field, i // 2 * 2 + 1, i % 2)
    box.addLayout(cells)
    e.aspect_lock = W.QCheckBox("Lock proportions")
    e.aspect_lock.setToolTip(
        "Keep proportions when resizing. Shift-drag a corner for a temporary lock."
    )
    e.aspect_lock.clicked.connect(e.set_ratio_lock)
    box.addWidget(e.aspect_lock)
    box.addStretch()
    return page


def inspector(e):
    """Right side: only what applies to the current selection."""
    side = W.QFrame()
    side.setObjectName("side")
    side.setFixedWidth(ui.px(272))
    box = W.QVBoxLayout(side)
    box.setContentsMargins(14, 12, 14, 12)
    box.setSpacing(6)
    line = W.QHBoxLayout()
    line.setSpacing(1)
    e.selection = ui.label("", "title")
    e.selection.setTextFormat(C.Qt.TextFormat.PlainText)
    e.selection.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Preferred)
    line.addWidget(e.selection, 1)
    e.lock_button = ui.tool("unlock", "Lock", lambda: e.toggle("locked"))
    e.hide_button = ui.tool("show", "Hide", lambda: e.toggle("hidden"))
    for b in (e.lock_button, e.hide_button, flat(e, "Duplicate"), flat(e, "Remove")):
        line.addWidget(b)
    box.addLayout(line)
    e.empty = ui.label(
        "Click a widget to change it, or add one from the left. Drag to move, and drag a corner to resize.",
        "hint",
    )
    box.addWidget(e.empty)
    e.several = W.QWidget()
    line = W.QHBoxLayout(e.several)
    line.setContentsMargins(0, 2, 0, 2)
    e.group_button = W.QPushButton("Group")
    e.group_button.setShortcut("Ctrl+G")
    e.group_button.clicked.connect(lambda: e.group())
    e.ungroup_button = W.QPushButton("Ungroup")
    e.ungroup_button.setShortcut("Ctrl+Shift+G")
    e.ungroup_button.clicked.connect(lambda: e.ungroup())
    line.addWidget(e.group_button)
    line.addWidget(e.ungroup_button)
    box.addWidget(e.several)
    e.tabs = W.QTabWidget()
    e.tabs.setDocumentMode(True)
    e.tabs.tabBar().setDrawBase(False)
    e.tabs.addTab(style_page(e), "Style")
    e.tabs.addTab(data_page(e), "Data")
    box.addWidget(e.tabs, 1)
    e.style_button = W.QPushButton("All options…")
    e.style_button.setToolTip("Fonts, borders, alerts, video framing and more")
    e.style_button.clicked.connect(lambda: e.edit_widget())
    box.addWidget(e.style_button)
    scroll = W.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(C.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFixedWidth(ui.px(286))
    scroll.setWidget(side)
    side.setMinimumWidth(ui.px(272))
    side.setMaximumWidth(ui.px(286))
    return scroll


def bar(e):
    """How widgets move, directly above the canvas."""
    e.placement = grid.Bar(e)
    return e.placement


def zoom(e):
    """Always visible at the bottom right, whatever the window size."""
    box = W.QWidget()
    line = W.QHBoxLayout(box)
    line.setContentsMargins(0, 0, 6, 0)
    line.setSpacing(1)
    e.zoom_label = ui.label("100%")
    e.zoom_label.setMinimumWidth(42)
    e.zoom_label.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
    line.addWidget(flat(e, "Zoom out"))
    line.addWidget(e.zoom_label)
    line.addWidget(flat(e, "Zoom in"))
    line.addWidget(flat(e, "Fit to window"))
    e.statusBar().setSizeGripEnabled(False)
    e.statusBar().addPermanentWidget(box)


def assemble(e):
    actions(e)
    zoom(e)
    root = W.QWidget()
    outer = W.QVBoxLayout(root)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    outer.addWidget(header(e))
    body = W.QHBoxLayout()
    body.setSpacing(0)
    outer.addLayout(body, 1)
    body.addWidget(gallery(e))
    middle = W.QVBoxLayout()
    middle.setSpacing(0)
    middle.addWidget(bar(e))
    middle.addWidget(e.view, 1)
    body.addLayout(middle, 1)
    body.addWidget(inspector(e))
    e.setCentralWidget(root)
