"""Local profile editor. Opening this dialog never starts USB output."""

from pathlib import Path


from . import alerting, alerts, backup, clips, context, devices, media, profile, safety, showing, store, styles, theme, ui
from .dialogs import conflict, named
from .qt import C, W


class Playback(W.QDialog):
    def __init__(self, editor, workspace=None):
        super().__init__(editor)
        self.workspace = workspace
        if workspace:
            self.setWindowFlags(C.Qt.WindowType.Widget)
        self.setWindowTitle("Schedule")
        self.resize(780, 480)
        self.sensors = editor.sensors.names
        self.folder = None
        self.path = None
        self.tables = []
        outer = W.QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(10)
        top = W.QHBoxLayout()
        outer.addLayout(top)
        top.addWidget(ui.label("Schedule", "page"))
        top.addSpacing(10)
        self.title = W.QLabel("New schedule")
        self.title.setObjectName("muted")
        self.title.setWordWrap(True)
        self.title.setTextFormat(C.Qt.TextFormat.PlainText)
        top.addWidget(self.title, 1)

        def button(layout, label, fn):
            b = W.QPushButton(label)
            b.setAutoDefault(False)
            b.clicked.connect(lambda: self.attempt(fn))
            layout.addWidget(b)
            return b

        self.undo_button = button(top, "Undo remove", self.undo)
        self.undo_button.setToolTip("Bring back the row you removed last")
        self.undo_button.setEnabled(False)
        self.removed = []
        button(top, "Next 24 hours…", self.outlook)
        button(top, "New", self.new)
        button(top, "Open…", self.open_file)
        button(top, "Save as…", self.save)
        button(top, "Save", self.save_now)
        self.tabs = tabs = W.QTabWidget()
        outer.addWidget(tabs)
        for i, (name, cols, hint) in enumerate(
            [
                (
                    "Dashboards",
                    ["Dashboard", "Seconds on screen"],
                    "The panel shows these in order, then starts again. With one dashboard it stays on screen.",
                ),
                (
                    "Set times",
                    ["Show this instead", "Days", "From", "Until"],
                    "Show a different dashboard at certain times. Overnight times start on the days listed.",
                ),
                (
                    "Sensor swaps",
                    ["When a dashboard asks for", "Show this sensor"],
                    "For dashboards made on another computer. Pick the matching sensor on this one.",
                ),
                (
                    "Brightness",
                    ["Brightness", "Days", "From", "Until"],
                    "Dim the panel or turn the screen off at certain times. Overnight times start on the days listed.",
                ),
                (
                    "Alerts",
                    ["Alert", "Shows when", "Importance"],
                    "Show a banner on the panel when something needs attention. It uses the sensors on this computer.",
                ),
                (
                    "Switching",
                    ["Show this dashboard", "While"],
                    "Show a dashboard while something is happening, such as a game or music. The first rule that applies wins, ahead of set times.",
                ),
            ]
        ):
            tab = W.QWidget()
            tabs.addTab(tab, name)
            layout = W.QVBoxLayout(tab)
            layout.setContentsMargins(0, 12, 0, 0)
            layout.addWidget(ui.label(hint, "hint"))
            if i == 0:
                self.fade = W.QCheckBox("Fade between dashboards")
                self.fade.setToolTip("A quarter of a second. Off while Reduce motion is on.")
                layout.addWidget(self.fade)
            if i == 3:
                self.normal = W.QSpinBox()
                self.normal.setRange(0, 100)
                self.normal.setAccessibleName("Usual brightness")
                self.normal.setPrefix("Usual brightness   ")
                self.normal.setSuffix("%")
                self.normal.setSpecialValueText("Leave brightness unchanged")
                layout.addWidget(self.normal)
            table = W.QTableWidget(0, len(cols))
            table.setHorizontalHeaderLabels(cols)
            table.setAccessibleName(name)
            # Tab must be able to leave the table again.
            table.setTabKeyNavigation(False)
            table.horizontalHeader().setSectionResizeMode(
                W.QHeaderView.ResizeMode.Stretch
            )
            if i in (1, 3):
                header = table.horizontalHeader()
                header.setSectionResizeMode(1, W.QHeaderView.ResizeMode.ResizeToContents)
            if i == 4:
                header = table.horizontalHeader()
                header.setSectionResizeMode(0, W.QHeaderView.ResizeMode.ResizeToContents)
                header.setSectionResizeMode(2, W.QHeaderView.ResizeMode.ResizeToContents)
            if i == 5:
                header = table.horizontalHeader()
                header.setSectionResizeMode(0, W.QHeaderView.ResizeMode.ResizeToContents)
            table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
            table.verticalHeader().hide()
            table.verticalHeader().setDefaultSectionSize(40)
            table.setShowGrid(False)
            table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.tables.append(table)
            layout.addWidget(table)
            line = W.QHBoxLayout()
            layout.addLayout(line)
            if i == 3:
                button(line, "Add dim time", lambda: self.add_period(25))
                button(line, "Add screen-off time", lambda: self.add_period(0))
            elif i == 2:
                button(line, "Add swap", self.add_mapping)
            elif i == 4:
                button(line, "Add alert…", self.add_alert)
                button(line, "Edit…", self.edit_alert)
                table.doubleClicked.connect(lambda *_: self.attempt(self.edit_alert))
            elif i == 5:
                button(line, "Add rule…", self.add_rule)
                button(line, "Edit…", self.edit_rule)
                table.doubleClicked.connect(lambda *_: self.attempt(self.edit_rule))
                for step, label in [(-1, "Move up"), (1, "Move down")]:
                    button(line, label, lambda step=step: self.move_rule(step))
            else:
                button(line, "Add dashboard file…", lambda i=i: self.add_layout(i))
                button(line, "Add saved theme…", lambda i=i: self.add_theme(i))
            button(line, "Remove", lambda t=table: self.remove(t))
            if i == 0:
                if workspace:
                    button(line, "Add my open dashboard", workspace.add_design)
                    button(line, "Edit", workspace.edit_page)
                for step, label in [(-1, "Move up"), (1, "Move down")]:
                    button(line, label, lambda step=step: self.move(step))
            line.addStretch()
        bottom = W.QHBoxLayout()
        outer.addLayout(bottom)
        self.message = W.QLabel(
            "Changes reach the panel when you choose Save and use on panel."
        )
        self.message.setTextFormat(C.Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        bottom.addWidget(self.message, 1)
        button(bottom, "Check", self.check)
        if workspace:
            button(bottom, "Save and use on panel", workspace.use_profile).setObjectName("primary")
        else:
            button(bottom, "Close", self.reject)
        self.saved = self.collect()

    def confirm(self):
        if self.collect() == self.saved:
            return True
        choice = W.QMessageBox.StandardButton
        return (
            W.QMessageBox.question(
                self,
                "Unsaved schedule",
                "Discard changes to this schedule?",
                choice.Discard | choice.Cancel,
                choice.Cancel,
            )
            == choice.Discard
        )

    def reject(self):
        if not self.workspace and self.confirm():
            super().reject()

    def new(self):
        if self.confirm():
            self.populate({"pages": []}, None)

    def attempt(self, fn):
        try:
            fn()
        except safety.ERRORS as exc:
            W.QMessageBox.warning(self, "Schedule", str(exc))

    def remove(self, table):
        r = table.currentRow()
        if r < 0:
            return
        i = self.tables.index(table)
        plan = self.collect()
        key = ("pages", "schedule", "remap", "power", "alerts", "switch")[i]
        row = (table.item(r, 0).text(), table.cellWidget(r, 1).currentData()) if i == 2 else plan[key][r]
        self.removed = [*self.removed[-19:], (i, r, row)]
        table.removeRow(r)
        self.undo_button.setEnabled(True)

    def undo(self):
        """Put the row that was removed last back in its place."""
        i, r, row = self.removed[-1]
        table = self.tables[i]
        # Rows cannot move with their fields, so the ones below are written again.
        plan = self.collect()
        rows = list(plan["remap"].items()) if i == 2 else plan.get(("pages", "schedule", "", "power", "alerts", "switch")[i], [])
        if len(rows) >= self.limit(i):
            raise ValueError("This list is full.")
        if i == 2 and row[0] in plan["remap"]:
            self.removed.pop()
            self.undo_button.setEnabled(bool(self.removed))
            raise ValueError("That sensor has a new swap already.")
        r = min(r, len(rows))
        rows.insert(r, row)
        while table.rowCount() > r:
            table.removeRow(table.rowCount() - 1)
        for data in rows[r:]:
            self.put(i, data)
        table.selectRow(r)
        self.tabs.setCurrentIndex(i)
        self.removed.pop()
        self.undo_button.setEnabled(bool(self.removed))

    def put(self, i, data):
        if i == 2:
            self.mapping(*data)
        elif i == 4:
            self.put_alert(self.append(4, ""), data)
        elif i == 5:
            self.put_rule(self.append(5, ""), data)
        else:
            self.insert(i, data)

    @staticmethod
    def limit(i):
        return {2: 128, 4: alerts.LIMIT, 5: context.LIMIT}.get(i, 32)

    def append(self, i, name):
        table = self.tables[i]
        if table.rowCount() >= self.limit(i):
            raise ValueError("This list is full.")
        r = table.rowCount()
        table.insertRow(r)
        table.setItem(r, 0, W.QTableWidgetItem(name))
        table.selectRow(r)
        return r

    def add_period(self, level):
        if not self.normal.value():
            self.normal.setValue(70)
        self.insert(3, {"level": level})

    def put_alert(self, r, rule):
        table = self.tables[4]
        words = (rule["name"], alerting.sentence(rule, self.sensors), alerting.LEVELS[rule["level"]])
        for column, text in enumerate(words):
            item = W.QTableWidgetItem(text)
            item.setToolTip(ui.tip(text))
            table.setItem(r, column, item)
        table.item(r, 0).setData(C.Qt.ItemDataRole.UserRole, rule)

    def alert(self, r):
        return dict(self.tables[4].item(r, 0).data(C.Qt.ItemDataRole.UserRole))

    def add_alert(self):
        if self.tables[4].rowCount() >= alerts.LIMIT:
            raise ValueError("This list is full.")
        dialog = alerting.Editor(self, self.sensors)
        if dialog.exec():
            self.put_alert(self.append(4, ""), dialog.rule())

    def edit_alert(self):
        r = self.tables[4].currentRow()
        if r < 0:
            raise ValueError("Select an alert first.")
        dialog = alerting.Editor(self, self.sensors, self.alert(r))
        if dialog.exec():
            self.put_alert(r, dialog.rule())

    def put_rule(self, r, rule):
        table = self.tables[5]
        for column, text in enumerate((rule["layout"], context.words(rule["while"], self.sensors))):
            item = W.QTableWidgetItem(text)
            item.setToolTip(ui.tip(text))
            table.setItem(r, column, item)
        table.item(r, 0).setData(C.Qt.ItemDataRole.UserRole, rule)

    def switching(self, r):
        return dict(self.tables[5].item(r, 0).data(C.Qt.ItemDataRole.UserRole))

    def rule_dialog(self, rule=None):
        if not self.folder:
            raise ValueError("Add a dashboard under Dashboards first.")
        files = sorted(
            f.name
            for f in self.folder.iterdir()
            if f.suffix in (".yaml", ".yml") and f.is_file() and not f.is_symlink()
        )
        return showing.Rule(self, self.sensors, files, rule)

    def add_rule(self):
        if self.tables[5].rowCount() >= context.LIMIT:
            raise ValueError("This list is full.")
        dialog = self.rule_dialog()
        if dialog.exec():
            self.put_rule(self.append(5, ""), dialog.rule())

    def edit_rule(self):
        r = self.tables[5].currentRow()
        if r < 0:
            raise ValueError("Select a rule first.")
        dialog = self.rule_dialog(self.switching(r))
        if dialog.exec():
            self.put_rule(r, dialog.rule())

    def move_rule(self, step):
        t = self.tables[5]
        i = t.currentRow()
        j = i + step
        if i < 0 or not 0 <= j < t.rowCount():
            return
        a, b = self.switching(i), self.switching(j)
        self.put_rule(i, b)
        self.put_rule(j, a)
        t.selectRow(j)

    @staticmethod
    def cell(table, row, column, field):
        """Fields in a table have no label of their own. Speak the column title."""
        field.setAccessibleName(table.horizontalHeaderItem(column).text())
        table.setCellWidget(row, column, field)

    def insert(self, i, data):
        table = self.tables[i]
        r = self.append(i, data.get("layout", ""))
        if i == 3:
            level = W.QSpinBox()
            level.setRange(0, 100)
            level.setSpecialValueText("Screen off")
            level.setSuffix("%")
            level.setValue(data["level"])
            self.cell(table, r, 0, level)
        if i == 0:
            seconds = W.QSpinBox()
            seconds.setRange(1, 86400)
            seconds.setValue(data.get("seconds", 30))
            self.cell(table, r, 1, seconds)
        else:
            self.cell(table, r, 1, showing.Days(data.get("days", profile.DAYS)))
            for col, key, default in [(2, "start", "22:00"), (3, "end", "07:00")]:
                clock = W.QTimeEdit()
                clock.setDisplayFormat("HH:mm")
                clock.setTime(C.QTime.fromString(data.get(key, default), "HH:mm"))
                self.cell(table, r, col, clock)

    def add_theme(self, index):
        from .library import directory

        folder = directory().resolve()
        names = sorted(
            p.name for p in folder.glob("*.yaml") if p.is_file() and not p.is_symlink()
        )
        if not names:
            raise ValueError("Save a theme in Themes first.")
        name, ok = W.QInputDialog.getItem(
            self, "Add saved theme", "Local theme", names, 0, False
        )
        if ok:
            self.choose(index, folder / name)

    def add_layout(self, index):
        path = W.QFileDialog.getOpenFileName(
            self, "Choose dashboard", str(self.folder or ""), "Dashboard (*.yaml *.yml)"
        )[0]
        if not path:
            return
        self.choose(index, Path(path))

    def beside(self, file):
        """The same dashboard in this schedule's folder. One from elsewhere is copied there."""
        from .library import TEMPLATES, directory

        doc = theme.read(file)
        folder = self.folder
        if not folder:
            if file.parent.resolve() not in (directory().resolve(), TEMPLATES.resolve()):
                return file
            # Themes stay as they are, so a new schedule belongs in the usual folder.
            folder = devices.config() / "scry88"
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if file.parent.resolve() == folder.resolve():
            return folder / file.name
        parts = doc, clips.load(file, doc), *media.load_binding(file)

        def same(copy):
            if copy.is_symlink() or store.fingerprint(copy) != store.digest(theme.encode(doc)):
                return False
            return parts[1:] == (clips.load(copy, doc), *media.load_binding(copy))

        copy, n = folder / f"{file.stem}.yaml", 1
        while copy.exists() and not same(copy):
            n += 1
            copy = folder / f"{file.stem}-{n}.yaml"
        if not copy.exists():
            clips.save_all(copy, *parts)
        self.message.setText(f"Added a copy as {copy.name}. Later changes to the original do not reach it.")
        return copy

    def choose(self, index, file):
        if file.is_symlink():
            raise ValueError("Choose the dashboard file itself, not a link to it.")
        file = self.beside(file)
        self.insert(index, {"layout": file.name})
        self.folder = file.parent
        self.title.setText(self.folder.name)
        self.title.setToolTip(ui.tip(str(self.folder)))

    def move(self, step):
        t = self.tables[0]
        i = t.currentRow()
        j = i + step
        if i < 0 or not 0 <= j < t.rowCount():
            return
        a, b = t.item(i, 0), t.item(j, 0)
        left, right = a.text(), b.text()
        a.setText(right)
        b.setText(left)
        x, y = t.cellWidget(i, 1), t.cellWidget(j, 1)
        first = x.value()
        x.setValue(y.value())
        y.setValue(first)
        t.selectRow(j)

    def mapping(self, key, value):
        t = self.tables[2]
        r = self.append(2, key)
        combo = W.QComboBox()
        for k, v in self.sensors.items():
            if profile.metric(k):
                combo.addItem(f"{k}   ·   {v}", k)
        if combo.findData(value) < 0:
            combo.addItem(value + "   ·   unavailable", value)
        combo.setCurrentIndex(combo.findData(value))
        self.cell(t, r, 1, combo)

    def add_mapping(self):
        keys = set()
        for t in self.tables[:2]:
            for r in range(t.rowCount()):
                doc = theme.read(self.folder / t.item(r, 0).text())
                keys.update(
                    w["source"] for w in doc["widgets"] if profile.metric(w["source"])
                )
        t = self.tables[2]
        keys -= {t.item(r, 0).text() for r in range(t.rowCount())}
        if not keys:
            raise ValueError("Add a dashboard with a sensor to swap first.")
        keys = sorted(keys, key=lambda k: (k in self.sensors, k))
        key, ok = W.QInputDialog.getItem(
            self,
            "Swap a sensor",
            "Sensor the dashboard asks for (missing ones first)",
            keys,
            0,
            False,
        )
        if ok:
            self.mapping(key, key)

    def populate(self, plan, path):
        for table in self.tables:
            table.setRowCount(0)
        self.path = path
        self.disk = store.fingerprint(path) if path else None
        self.folder = path.parent if path else None
        self.title.setText(path.stem if path else "New schedule")
        self.title.setToolTip(ui.tip(str(path or "")))
        self.removed = []
        self.undo_button.setEnabled(False)
        for i, key in enumerate(("pages", "schedule")):
            for row in plan.get(key, []):
                self.put(i, row)
        self.normal.setValue(plan.get("brightness", 0))
        self.fade.setChecked("transition" in plan)
        for row in plan.get("power", []):
            self.put(3, row)
        for swap in plan.get("remap", {}).items():
            self.put(2, swap)
        for rule in plan.get("alerts", []):
            self.put(4, rule)
        for rule in plan.get("switch", []):
            self.put(5, rule)
        self.saved = self.collect()
        self.message.setText(
            "Changes reach the panel when you choose Save and use on panel."
        )

    def open_file(self):
        path = W.QFileDialog.getOpenFileName(
            self, "Open schedule", "", "Schedule (*.scryprofile)"
        )[0]
        if path and self.confirm():
            self.populate(profile.read(path), Path(path))

    def collect(self):
        pages, rules, maps, power, watched, switches = self.tables
        plan = {"version": 1, "pages": [], "schedule": [], "remap": {}}
        for r in range(pages.rowCount()):
            plan["pages"].append(
                dict(
                    layout=pages.item(r, 0).text(),
                    seconds=pages.cellWidget(r, 1).value(),
                )
            )
        for r in range(rules.rowCount()):
            plan["schedule"].append(
                dict(
                    layout=rules.item(r, 0).text(),
                    days=rules.cellWidget(r, 1).value(),
                    start=rules.cellWidget(r, 2).time().toString("HH:mm"),
                    end=rules.cellWidget(r, 3).time().toString("HH:mm"),
                )
            )
        for r in range(maps.rowCount()):
            plan["remap"][maps.item(r, 0).text()] = maps.cellWidget(r, 1).currentData()
        if self.fade.isChecked():
            plan["transition"] = "fade"
        if self.normal.value():
            plan["brightness"] = self.normal.value()
        if power.rowCount():
            plan["power"] = [
                dict(
                    level=power.cellWidget(r, 0).value(),
                    days=power.cellWidget(r, 1).value(),
                    start=power.cellWidget(r, 2).time().toString("HH:mm"),
                    end=power.cellWidget(r, 3).time().toString("HH:mm"),
                )
                for r in range(power.rowCount())
            ]
        if watched.rowCount():
            plan["alerts"] = [self.alert(r) for r in range(watched.rowCount())]
        if switches.rowCount():
            plan["switch"] = [self.switching(r) for r in range(switches.rowCount())]
        return plan

    def check(self):
        plan = self.collect()
        profile.validate(plan)
        missing = set()
        for name in profile.layouts(plan):
            file = self.folder / name
            if file.is_symlink() or not file.is_file():
                raise ValueError(f"Dashboard file is missing: {file.name}")
            for w in theme.read(file)["widgets"]:
                k = plan["remap"].get(w["source"], w["source"])
                if not w.get("hidden") and k not in self.sensors and k not in styles.SPECIAL:
                    missing.add(k)
                watched = w.get("visible", {}).get("source")
                if watched and plan["remap"].get(watched, watched) not in self.sensors:
                    missing.add(watched)
        for rule in plan.get("alerts", []) + [r["while"] for r in plan.get("switch", [])]:
            if rule.get("source", "cpu") not in self.sensors:
                missing.add(rule["source"])
        self.message.setText(
            "Not available on this computer: " + ", ".join(sorted(missing))
            if missing
            else "Everything checks out."
        )
        return plan

    def save(self):
        plan = self.check()
        path = W.QFileDialog.getSaveFileName(
            self,
            "Save schedule",
            str(self.path or self.folder / "dashboard.scryprofile"),
            "Schedule (*.scryprofile)",
        )[0]
        if not path:
            return
        dest = named(path, ".scryprofile")
        if dest.parent != self.folder:
            raise ValueError("Save the .scryprofile file in the same folder as its dashboards.")
        self.write(dest, plan)

    def outlook(self):
        """The day ahead, with the changes on this page that are not saved yet."""
        from . import outlook

        outlook.Outlook(self, profile.Timetable(self.check())).exec()

    def save_now(self):
        """Save to the open file, or ask for a name."""
        if self.path:
            self.write(self.path, self.check())
        else:
            self.save()

    def write(self, dest, plan):
        if self.path and dest.resolve() == Path(self.path).resolve():
            now = store.fingerprint(dest)
            if now is not None and now != self.disk:
                answer = conflict(
                    self,
                    dest.name,
                    "Loading it discards your unsaved changes here. To keep both, cancel and choose Save as.",
                )
                if answer == "theirs":
                    self.populate(profile.read(dest), dest)
                    self.message.setText("Loaded the changed file.")
                if answer != "mine":
                    return
        note = backup.before_saving(dest)
        store.commit({dest: theme.encode(plan)})
        self.disk = store.digest(theme.encode(plan))
        self.saved = plan
        self.path = dest
        self.title.setText(dest.stem)
        self.title.setToolTip(ui.tip(str(dest)))
        self.message.setText(f"Saved. {note} {self.message.text()}".replace("  ", " "))
