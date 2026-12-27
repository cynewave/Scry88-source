"""Single desktop workspace. The USB worker and media decoders remain isolated."""

import fcntl
import json
import os
import signal as signals
import sys
import time
import traceback
import uuid
from pathlib import Path

from . import typefaces
from . import (
    backup,
    __version__,
    clips,
    devices,
    media,
    onboard,
    profile,
    recovery,
    render,
    safety,
    service,
    store,
    terminal,
    theme,
    ui,
    version,
)
from .designer import Editor
from .manager import Manager, describe, title
from .playback import Playback
from .qt import C, G, W

PAGES = ("design", "playback", "manager", "themes")
RAIL = (
    ("design", "Design", "design"),
    ("themes", "Themes", "themes"),
    ("playback", "Schedule", "schedule"),
    ("manager", "Panel", "panel"),
)
ERRORS = (*safety.ERRORS, render.Image.DecompressionBombError)


class Workspace(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Scry88")
        self.resize(1320, 850)
        # With large text the pages scroll, so that the window still fits a small screen.
        self.setMinimumSize(min(ui.px(960), 1000), 560)
        self.setObjectName("Scry88")
        root = W.QWidget()
        line = W.QHBoxLayout(root)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        rail = W.QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(ui.px(86))
        column = W.QVBoxLayout(rail)
        column.setContentsMargins(8, 14, 8, 14)
        column.setSpacing(8)
        column.addWidget(ui.wordmark(70))
        column.addSpacing(8)
        group = W.QButtonGroup(self)
        self.rail = {}
        for i, (page, name, symbol) in enumerate(RAIL):
            b = W.QToolButton()
            b.setText(name)
            b.setIcon(ui.icon(symbol, ui.MUTED, ui.TEAL))
            b.setIconSize(C.QSize(25, 25))
            b.setToolButtonStyle(C.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda checked=False, p=page: self.reveal(p))
            b.setShortcut(f"Alt+{i + 1}")
            b.setToolTip(f"{name} (Alt+{i + 1})")
            group.addButton(b)
            column.addWidget(b)
            self.rail[page] = b
        column.addStretch()

        def signal(symbol, color, fn):
            b = W.QToolButton()
            b.setIcon(ui.icon(symbol, color) if symbol else ui.dot(color))
            b.setIconSize(C.QSize(18, 18))
            b.setToolButtonStyle(C.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Fixed)
            b.setObjectName("signal")
            b.clicked.connect(fn)
            column.addWidget(b)
            return b

        self.sharing = signal("terminal", ui.AMBER, self.hide_terminal)
        self.sharing.setText("Hide\nterminal")
        self.sharing.setToolTip(
            "Your terminal is showing on your dashboards. Click to hide it. It keeps running."
        )
        self.sharing.setAccessibleName("Hide terminal")
        self.sharing.hide()
        self.newer = signal("send", ui.TEAL, self.restart)
        self.newer.setText("Restart\nto update")
        self.newer.setToolTip("A new version of Scry88 is installed. This window is still the old one.")
        self.newer.setAccessibleName("Restart to update")
        self.newer.hide()
        self.version = installed()
        self.checks = 0
        self.again = False
        self.display = signal(None, ui.AMBER, lambda: self.reveal("manager"))
        self.build = ui.label(__version__, "hint")
        self.build.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.build.setToolTip("Scry88 " + version())
        column.addWidget(self.build)
        line.addWidget(rail)
        self.tabs = W.QStackedWidget()
        line.addWidget(self.tabs, 1)
        self.setCentralWidget(root)
        self.editor = self.playback = self.themes = self.console = None
        self.manager = Manager(self)
        hide = G.QShortcut(G.QKeySequence("Ctrl+Shift+H"), self)
        hide.activated.connect(lambda: self.manager.attempt(self.manager.toggle_privacy))
        self.setWindowIcon(self.manager.windowIcon())
        self.manager.outputs.currentIndexChanged.connect(self.update_display)
        self.manager.child.stateChanged.connect(self.update_display)
        self.manager.refreshed.connect(self.update_display)
        self.manager.reported.connect(self.update_display)
        self.sent = None
        self.update_display()
        self.pulse = C.QTimer(self)
        self.pulse.timeout.connect(self.follow)
        self.pulse.timeout.connect(self.look_for_update)
        self.pulse.start(1000)
        for _ in PAGES:
            page = W.QWidget()
            layout = W.QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            self.tabs.addWidget(page)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.manager)
        self.tabs.widget(2).layout().addWidget(scroll)
        self.tabs.currentChanged.connect(self.changed)
        self.exiting = False
        self.suspended = False
        self.recovered = False
        self.terminal_doc = None
        self.terminal_grid = terminal.DEFAULT

    def update_display(self, *args):
        m = self.manager
        report = m.report()
        if self.running():
            label, color, tip = describe(report, m.simulated())
            editing = Path(self.editor.layout_path) if self.editor else None
            if (
                report
                and report["state"] == "showing"
                and editing
                and editing.name
                and editing.name != report["page"]
            ):
                tip += f".\nYou are editing {editing.stem}"
        else:
            label, color, tip = "Not running", ui.AMBER, "Nothing is on the panel"
        if (label, tip) == getattr(self, "signalled", None):
            return
        self.signalled = label, tip
        self.display.setText(label)
        self.display.setIcon(ui.dot(color))
        self.display.setToolTip(ui.tip(tip + ".\nClick to open the Panel page."))
        self.display.setAccessibleName("Panel status: " + label)
        self.display.setAccessibleDescription(tip)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.compact()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == C.QEvent.Type.WindowStateChange and self.editor:
            # Nobody sees a minimized window, so its videos need not play.
            self.preview(self.tabs.currentIndex() == 0 and self.isVisible() and not self.isMinimized())

    def compact(self):
        if self.editor:
            self.editor.set_compact(self.width() < ui.px(1180))

    def follow(self):
        """Keep the indicator honest, and finish reporting on what was sent."""
        if not (self.isVisible() or self.sent or self.manager.icon.isVisible()):
            return
        self.manager.watch()
        self.update_display()
        if self.sent:
            self.confirm_sent()

    def confirm_sent(self):
        layout, request, deadline = self.sent
        report = self.manager.report() if self.running() else None
        # Only the answer to this very request counts, not to an earlier one.
        done = bool(report) and report.get("request") == request
        waiting = not report or not (report["stale"] or report["state"] == "retrying")
        if not done and waiting and time.monotonic() <= deadline:
            return
        self.finish_sent(self.outcome(layout, report, done), layout is None)

    def outcome(self, layout, report, done):
        if report is None:
            return "Saved, but the panel has not confirmed it. See the Panel page."
        if report["stale"]:
            return "Saved, but the panel program is not responding. See the Panel page."
        if report["state"] == "retrying":
            return "Saved. The panel is not responding. It will update once it reconnects."
        if not done:
            return "Saved, but the panel has not confirmed it yet."
        if layout is None and not report.get("safe") and not report["problem"]:
            return "Saved. The panel is using this schedule." + (" The screen is off now." if report["state"] == "sleeping" else "")
        if report.get("safe"):
            return "Saved, but this dashboard could not be shown. The panel is in safe mode. See the Panel page."
        if report["problem"]:
            return f"Saved, but the panel kept its previous dashboard. {report['problem']}"
        if report["state"] == "sleeping":
            return "Saved. The screen is off now. It will update when it turns on."
        if report["page"] != layout:
            now = title(report["page"])
            if report.get("reason") == "manual":
                return f"Saved. The panel is showing {now} because you chose it for a while."
            if report.get("reason") == "rule":
                return f"Saved. The panel is showing {now} because {report.get('why')}."
            return (
                f"Saved. The schedule is showing {now} right now."
                if report["scheduled"]
                else f"Saved. The panel is showing {now} and will reach this one in turn."
            )
        if self.manager.simulated():
            return "Saved and shown in the simulator. Your panel has not changed."
        return "Saved and shown on your panel."

    def finish_sent(self, message, schedule=False):
        self.sent = None
        self.pulse.setInterval(1000)
        if schedule:
            self.playback.message.setText(message)
            return
        if self.editor and not self.editor._closed:
            if found := self.editor.problems():
                what = "1 problem" if found == 1 else f"{found} problems"
                message += f" It has {what}. See File, Check dashboard."
            self.editor.statusBar().showMessage(message)

    def try_design(self, seconds):
        """Show the open design on the panel for a moment. Saves nothing.

        The panel's own program ends it, also if this window closes."""
        e, m = self.editor, self.manager
        m.refresh()
        if not self.running():
            e.statusBar().showMessage("The panel is not running. Start it on the Panel page first.")
            return
        report = m.report()
        if report and report["state"] == "sleeping":
            e.statusBar().showMessage("The screen is off. Trying a design never turns it on.")
            return
        try:
            theme.validate(e.doc)
            path = service.draft()
            devices.save(path, theme.encode(e.doc).decode())
            clips.save_all(path, e.doc, e.players.paths, e.source.path if e.source else None, e.crop)
            m.send(f"preview {seconds}")
            e.stop_listening()
        except ERRORS as exc:
            W.QMessageBox.warning(self, "Try on panel", str(exc))
            return
        e.statusBar().showMessage(f"On the panel for {seconds} seconds. Nothing was saved.")

    def restored(self, names):
        """Files of the schedule were put back or changed. Show them everywhere."""
        if self.editor and not self.editor._closed:
            self.editor.restored(names)
        p = self.playback
        if p and p.path and p.path.name in names and p.collect() == p.saved:
            p.populate(profile.read(p.path), p.path)
        if self.running():
            self.manager.send("reload")

    def hide_terminal(self):
        if self.console:
            self.console.share.setChecked(False)

    def terminal_ended(self):
        if self.manager.icon.isVisible():
            self.manager.icon.showMessage(
                "The terminal is off your panel",
                "To leave it there after closing its window, check Keep showing when this window is closed.",
                W.QSystemTrayIcon.MessageIcon.Information, 8000,
            )

    def terminal_shared(self, on):
        self.sharing.setVisible(on)
        self.manager.terminal_action.setVisible(on)

    def profile_path(self):
        text = self.manager.path.text()
        return (
            Path(text) if text else devices.config() / "scry88/dashboard.scryprofile"
        )

    def default_layout(self):
        path = self.profile_path()
        try:
            name = profile.read(path)["pages"][0]["layout"]
            layout = path.parent / name
            if layout.is_file() and not layout.is_symlink():
                return layout
        except ERRORS:
            pass
        return Path(__file__).with_name("templates") / "simple.yaml"

    def design(self, path=None, wall=None):
        if self.editor:
            e = self.editor
            if not path and not wall:
                return
            if path and str(path) != e.layout_path:
                if not e.confirm():
                    return
                e.action("open", str(path))
                if e.layout_path != str(path):
                    return
            if wall:
                e.frame_dialog(media.Background(wall), media.Crop())
            return
        layout = Path(path) if path else self.default_layout()
        found = store.fingerprint(layout)
        doc = theme.read(layout)
        saved, crop = media.load_binding(layout)
        if wall:
            saved, crop = wall, media.Crop()
        e = Editor(doc)
        if saved:
            e.set_wall(media.wallpaper(saved), crop)
            e.original = e.snapshot()
        self.editor = e
        e.allow_apply(self.apply_design)
        e.on_terminal = self.terminal
        self.compact()
        e.on_swaps = self.show_swaps
        e.on_themes = lambda: self.reveal("themes")
        e.on_restored = self.restored
        e.on_try = self.try_design
        e.on_swapped = lambda: self.restored([self.profile_path().name])
        if layout.parent != Path(__file__).with_name("templates"):
            e.layout_path = str(layout)
            e.known(found)
            e.players.paths = clips.load(layout, doc)
            e.sync_video()
        e.show_state()
        self.tabs.widget(0).layout().addWidget(e)
        e.show()
        C.QTimer.singleShot(0, self.recover)

    def terminal_size(self):
        """Match the terminal widget in the open dashboard."""
        doc = self.editor.doc if self.editor else self.terminal_doc
        for w in doc["widgets"] if doc else ():
            if w["source"] == "terminal" and not w.get("hidden"):
                self.terminal_grid = terminal.grid(typefaces.inherit(w, doc))
                break
        return self.terminal_grid

    def terminal(self):
        from .console import Console

        if not self.console:
            self.console = Console(self.terminal_size, self.terminal_hidden)
            self.console.setWindowIcon(self.windowIcon())
            self.console.sharing.connect(self.terminal_shared)
            self.console.ended.connect(self.terminal_ended)
        c = self.console
        if not self.editor:
            try:
                self.terminal_doc = theme.read(self.default_layout())
            except ERRORS:
                self.terminal_doc = None
        try:
            c.start()
        except (OSError, ValueError, KeyError) as exc:
            W.QMessageBox.warning(self, "Terminal", str(exc))
            self.terminal_hidden()
            return
        c.showNormal() if c.isMinimized() else c.show()
        c.raise_()
        c.activateWindow()
        c.view.setFocus()

    def terminal_hidden(self):
        # Never keep running with no window and no tray icon to return to.
        if not self.isVisible() and not self.manager.icon.isVisible():
            self.quit()

    def recovered_saves(self, fixed, stuck):
        if stuck:
            W.QMessageBox.warning(
                self,
                "Interrupted save",
                "A save was interrupted, and these files could not be put back:\n\n"
                + "\n".join(stuck)
                + "\n\nCheck your dashboard before sending it to the panel.",
            )
        else:
            W.QMessageBox.information(
                self,
                "Interrupted save",
                "A save was interrupted last time. Your previous version was restored.",
            )

    def recover(self):
        if (
            not self.recovered
            and self.editor
            and not self.editor._closed
            and self.isVisible()
            and self.tabs.currentIndex() == 0
        ):
            self.recovered = True
            try:
                recovery.offer(self.editor)
            except OSError as exc:
                self.editor.statusBar().showMessage(str(exc))

    def show_swaps(self):
        self.reveal("playback")
        if self.playback:
            self.playback.sensors = self.editor.sensors.names
            self.playback.tabs.setCurrentIndex(2)

    def profiles(self):
        if self.playback:
            return
        self.sensors = self.editor.sensors if self.editor else render.Sensors()
        self.playback = Playback(self, self)
        area = W.QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.playback)
        self.tabs.widget(1).layout().addWidget(area)
        area.show()
        self.playback.show()
        path = self.profile_path()
        if path.is_file():
            self.playback.populate(profile.read(path), path)

    def gallery(self):
        from .library import ThemeManager

        self.design()
        if not self.themes:
            self.themes = ThemeManager(self.editor, self)
            self.tabs.widget(3).layout().addWidget(self.themes)
            self.themes.show()
        else:
            self.themes.reload(self.themes.path)

    def changed(self, index):
        self.rail[PAGES[index]].setChecked(True)
        try:
            if index == 0:
                self.design()
                C.QTimer.singleShot(0, self.recover)
            elif index == 1:
                self.profiles()
            elif index == 3:
                self.gallery()
            else:
                self.manager.refresh()
                self.update_display()
        except ERRORS as exc:
            if index == 0 and not self.editor:
                self.design(Path(__file__).with_name("templates") / "simple.yaml")
            W.QMessageBox.warning(self, "Scry88", str(exc))
        self.preview(index == 0 and self.isVisible())

    def preview(self, enabled):
        e = self.editor
        if not e or e._closed or self.suspended == (not enabled):
            return
        self.suspended = not enabled
        if e.source:
            e.source.paused = not enabled
        if enabled:
            e.timer.start()
            if e.source and e.source.animated:
                e.motion.start()
            e.sync_video()
            e.refresh()
            C.QTimer.singleShot(0, e.fit)
        else:
            e.timer.stop()
            e.motion.stop()
            e.video_timer.stop()
            e.players.close()
            e.values.pop("_clips", None)

    def reveal(self, page="design", path=None, wall=None):
        if page == "terminal":
            self.terminal()
            return
        if page not in PAGES:
            return
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        if page == "design" and (path or wall):
            try:
                self.design(path, wall)
            except ERRORS as exc:
                W.QMessageBox.warning(self, "Cannot open dashboard", str(exc))
        idx = PAGES.index(page)
        if self.tabs.currentIndex() == idx:
            self.changed(idx)
        else:
            self.tabs.setCurrentIndex(idx)

    def add_design(self):
        e = self.editor
        if not e or not e.layout_path or e.snapshot() != e.original:
            raise ValueError("Save your current dashboard before adding it to the schedule.")
        self.playback.choose(0, Path(e.layout_path))

    def running(self):
        m = self.manager
        return m.attached() or m.child.state() != C.QProcess.ProcessState.NotRunning

    def apply_design(self):
        """Save the open design and show it on the panel in one step."""
        try:
            self.put_on_display()
        except ERRORS as exc:
            W.QMessageBox.warning(self, "Send to panel", str(exc))

    def put_on_display(self):
        e = self.editor
        m = self.manager
        # The background service may have started or restarted since.
        m.refresh()
        target = self.profile_path().resolve()
        if not e.layout_path and target.parent.is_dir():
            # A new design has no file yet. Suggest one beside the profile.
            e.layout_path = str(self.free_name(target.parent, "dashboard"))
            suggested = True
        else:
            suggested = False
        try:
            saved = e.save_now()
        finally:
            if suggested and not Path(e.layout_path).exists():
                e.layout_path = ""
        if not saved:
            return
        layout = Path(e.layout_path).resolve()
        p = self.playback
        if p and p.path and p.path.resolve() == target and p.collect() != p.saved:
            raise ValueError(
                "Your dashboard is saved. The Schedule page has unsaved changes. Save or discard them, then send again."
            )
        plan = (
            profile.read(target)
            if target.is_file()
            else {"version": 1, "pages": [], "brightness": 70}
        )
        used = profile.layouts(plan)
        if layout.parent != target.parent or layout.name not in used:
            choice = "only"
            if plan["pages"]:
                choice = self.placement(len(plan["pages"]))
            if not choice:
                e.statusBar().showMessage("Saved. The panel was not changed.")
                return
            if layout.parent != target.parent:
                layout = self.bring(layout, target.parent)
            row = {"layout": layout.name, "seconds": 60}
            plan["pages"] = [row] if choice == "only" else [*plan["pages"], row]
            profile.validate(plan)
            backup.before_saving(target)
            theme.write_yaml(target, plan)
        if p and p.path and p.path.resolve() == target:
            p.populate(profile.read(target), target)
        if not m.path.text():
            m.path.setText(str(target))
        if self.running():
            self.ask_reload(layout.name)
            e.stop_listening()
            e.statusBar().showMessage("Saved. Waiting for the panel…")
            return
        e.statusBar().showMessage("Saved. The panel is not running yet.")
        choice = W.QMessageBox.StandardButton
        if (
            W.QMessageBox.question(
                self,
                "Panel not running",
                "Your dashboard is saved, but the panel is not running. Open setup to start it?",
            )
            == choice.Yes
        ):
            self.setup()

    def ask_reload(self, layout):
        """Have the panel read its files again, and follow its answer. Without a layout, the schedule asked."""
        report = self.manager.report()
        # A service from before requests had names only knows a plain reload.
        named = report is not None and "request" in report
        request = uuid.uuid4().hex[:8]
        self.manager.send(f"reload {request}" if named else "reload")
        self.sent = layout, request, time.monotonic() + 8
        self.pulse.setInterval(150)

    @staticmethod
    def free_name(folder, stem):
        path = folder / (stem + ".yaml")
        n = 1
        while path.exists():
            n += 1
            path = folder / f"{stem}-{n}.yaml"
        return path

    def bring(self, layout, folder):
        """Copy a design from elsewhere beside the profile and continue there."""
        e = self.editor
        dest = self.free_name(folder, layout.stem)
        if not e.action("save", str(dest)):
            raise ValueError("Could not copy this dashboard to your Scry88 folder.")
        return dest

    def placement(self, pages):
        box = W.QMessageBox(self)
        box.setWindowTitle("Send to panel")
        box.setText("This dashboard is not on your panel yet.")
        box.setInformativeText(
            f"Your panel currently shows {pages} dashboard{'s' if pages > 1 else ''}. Existing files are kept either way."
        )
        role = W.QMessageBox.ButtonRole
        extra = box.addButton("Add to the rotation", role.AcceptRole)
        only = box.addButton("Show only this one", role.AcceptRole)
        box.addButton(W.QMessageBox.StandardButton.Cancel)
        box.exec()
        return {extra: "add", only: "only"}.get(box.clickedButton())

    def setup(self):
        from .welcome import Setup

        dialog = Setup(self)
        done = dialog.exec()
        dialog.deleteLater()
        m = self.manager
        m.load_units()
        if done:
            m.path.setText(str(self.profile_path()))
        m.refresh()
        self.update_display()
        if done:
            # The background service needs a moment to appear.
            C.QTimer.singleShot(1500, m.refresh)
        e = self.editor
        if done and not e:
            self.reveal("design")
        elif done and not e.layout_path and e.original == e.snapshot():
            # The editor opened before there was a dashboard. Show the new one.
            self.reveal("design", self.default_layout())

    def edit_page(self):
        p = self.playback
        row = p.tables[0].currentRow()
        if row < 0 or not p.folder:
            raise ValueError("Select a dashboard first.")
        path = p.folder / p.tables[0].item(row, 0).text()
        if path.is_symlink() or path.parent != p.folder:
            raise ValueError("Choose a dashboard in the schedule's folder.")
        self.reveal("design", path)

    def edit_profile(self):
        path = self.profile_path()
        self.profiles()
        p = self.playback
        if path.is_file() and p.path != path and p.confirm():
            p.populate(profile.read(path), path)
        self.reveal("playback")

    def edit_alerts(self):
        self.edit_profile()
        self.playback.tabs.setCurrentIndex(4)

    def use_profile(self):
        """Save the schedule and show it on the panel in one step."""
        p, m = self.playback, self.manager
        if not p.path or p.collect() != p.saved:
            p.save_now()
            if not p.path or p.collect() != p.saved:
                return
        p.check()
        m.refresh()
        if not self.running():
            m.path.setText(str(p.path))
            p.message.setText("Saved. The panel is not running. Choose Start on the Panel page.")
            self.reveal("manager")
            return
        shown = Path(m.running_file()).resolve()
        if Path(p.path).resolve() != shown and not self.replace_schedule(shown):
            return
        self.ask_reload(None)
        p.message.setText("Saved. Waiting for the panel…")

    def replace_schedule(self, target):
        """Put the open schedule in the place of the one the panel uses. True if done."""
        p, choice = self.playback, W.QMessageBox.StandardButton
        if (
            W.QMessageBox.question(
                self,
                "Use on panel",
                f"Your panel follows {target.name}. Replace its schedule with {Path(p.path).name}?\n\nDashboards from another folder are copied there. Earlier versions stay under Panel, Backups.",
                choice.Yes | choice.Cancel,
                choice.Cancel,
            )
            != choice.Yes
        ):
            p.message.setText("Saved. The panel was not changed.")
            return False
        plan, source = profile.read(p.path), p.folder
        p.folder, names = target.parent, {}
        try:
            for name in profile.layouts(plan):
                names[name] = p.beside(source / name).name
        finally:
            p.folder = source
        for row in plan["pages"] + plan.get("schedule", []) + plan.get("switch", []):
            row["layout"] = names[row["layout"]]
        profile.validate(plan)
        backup.before_saving(target)
        store.commit({target: theme.encode(plan)})
        p.populate(profile.read(target), target)
        return True

    def look_for_update(self):
        self.checks += 1
        if self.checks % 5 == 0 and self.newer.isHidden():
            now = installed()
            self.newer.setVisible(now is not None and now != self.version)

    def restart(self):
        """Close as usual, with its questions about unsaved work, then open the new version."""
        self.again = True
        self.quit()
        if not self.exiting:
            self.again = False

    def quit(self):
        self.exiting = True
        self.close()

    def closeEvent(self, event):
        m = self.manager
        if (
            not self.exiting
            and m.icon.isVisible()
            and m.icon.isSystemTrayAvailable()
            and (
                m.login.isChecked()
                or m.child.state() != C.QProcess.ProcessState.NotRunning
                or (self.console and self.console.session)
            )
        ):
            self.preview(False)
            self.hide()
            event.ignore()
            return
        if (
            (self.console and not self.console.allowed("Quit"))
            or (self.playback and not self.playback.confirm())
            or (self.editor and not self.editor.close())
        ):
            self.exiting = False
            event.ignore()
            self.show()
            return
        if self.console:
            self.console.stop()
            self.console.hide()
        m.icon.hide()
        m.quitting = True
        if m.child.state() != C.QProcess.ProcessState.NotRunning:
            m.stop()
        else:
            W.QApplication.quit()
        event.accept()


def installed():
    """The version a new window would be. An update can come in place or behind a link."""
    entry = Path(sys.argv[0]).resolve()
    folder = entry.parent if entry.name == "launch.py" else Path(__file__).parent
    try:
        return (folder / "__init__.py").read_text()
    except OSError:
        return None


def holder(marker):
    """The process that has the workspace open: its number and when it began, or None."""
    try:
        inode = os.stat(marker).st_ino
        for line in Path("/proc/locks").read_text().splitlines():
            row = line.split()
            if "FLOCK" in row and row[-3].rpartition(":")[2] == str(inode) and "->" not in row:
                pid = int(row[-4])
                began = Path(f"/proc/{pid}").stat()
                if began.st_uid != os.getuid() or b"scry88" not in Path(f"/proc/{pid}/cmdline").read_bytes():
                    return None
                ticks = store.owner(pid)
                boot = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
                return pid, ticks, boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, TypeError):
        pass
    return None


def outdated(marker):
    """The open window's process if this version was installed after it began."""
    found = holder(marker)
    try:
        # Both ways to update count: new files in place, or a link to another folder.
        entry = Path(sys.argv[0])
        placed = max(Path(__file__).with_name("__init__.py").stat().st_ctime, entry.lstat().st_ctime)
    except OSError:
        return None
    return found if found and found[2] < placed else None


def replace_old(marker, fd):
    """Offer to end an outdated window. True if this program may open its own now."""
    found = outdated(marker)
    if not found:
        return False
    app = W.QApplication.instance() or W.QApplication([])
    app.setApplicationName("scry88")
    app.setDesktopFileName("scry88")
    ui.apply(app)
    box = W.QMessageBox(
        W.QMessageBox.Icon.Question,
        "Scry88 was updated",
        "The Scry88 window that is already open is still the old version. Close it and open the new one?",
    )
    box.setInformativeText(
        "Unsaved dashboard edits are kept as a draft that you can restore. Unsaved schedule changes and programs running in the Scry88 terminal end. Your panel keeps running."
    )
    new = box.addButton("Open the new version", W.QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Show the old window", W.QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(new)
    box.exec()
    if box.clickedButton() is not new:
        return False
    # Only if it is still the same program.
    if (holder(marker) or (0, 0))[:2] == found[:2]:
        os.kill(found[0], signals.SIGTERM)
    until = time.monotonic() + 8
    while time.monotonic() < until:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            time.sleep(0.05)
    return False


class Trouble:
    """Last resort for a mistake in this program: keep the work and say so, once for each place."""

    def __init__(self, window):
        self.window = window
        self.told = set()
        self.busy = False

    def __call__(self, kind, exc, trace):
        sys.__excepthook__(kind, exc, trace)
        if not issubclass(kind, Exception):
            return
        last = trace
        while last and last.tb_next:
            last = last.tb_next
        place = kind, last and (last.tb_frame.f_code.co_filename, last.tb_lineno)
        if self.busy or place in self.told:
            return
        self.told.add(place)
        self.busy = True
        try:
            e = self.window.editor
            if e and not e._closed:
                e.save_draft()
            box = W.QMessageBox(self.window)
            box.setIcon(W.QMessageBox.Icon.Warning)
            box.setWindowTitle("Something went wrong")
            box.setText("Scry88 made a mistake, and what you just did may not be finished.")
            box.setInformativeText(
                "A draft of your unsaved dashboard is kept. Your panel is not affected. If this happens again, save and restart Scry88."
            )
            box.setDetailedText("".join(traceback.format_exception(kind, exc, trace))[-4000:])
            box.exec()
            box.deleteLater()
        except Exception:
            sys.__excepthook__(*sys.exc_info())
        finally:
            self.busy = False


def run(page="design", layout=None, wall=None):
    again = start(page, layout, wall)
    if again is True:
        # The lock is free by now, so this becomes the new version's window.
        entry = Path(sys.argv[0]).absolute()
        if entry.resolve().name != "launch.py":
            entry = Path(__file__).with_name("launch.py")
        os.execv(sys.executable, [sys.executable, "-I", str(entry), "design"])
    return again


def start(page, layout, wall):
    """Return the exit status, or True to start again."""
    folder = (
        service.folder()
        if os.getenv("XDG_RUNTIME_DIR")
        else devices.config() / "scry88"
    )
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    marker = folder / "workspace.lock"
    request = folder / "workspace-request.json"
    fd = os.open(marker, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    args = [page, *[str(Path(p).absolute()) if p else None for p in (layout, wall)]]
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if page == "tray":
                return 0
            if not replace_old(marker, fd):
                devices.save(request, json.dumps(args))
                os.utime(fd)
                return 0
        app = W.QApplication.instance() or W.QApplication([])
        app.setApplicationName("scry88")
        ui.apply(app)
        app.setDesktopFileName("scry88")
        app.setQuitOnLastWindowClosed(False)
        fixed, stuck = store.recover()
        window = Workspace()
        sys.excepthook = Trouble(window)
        if fixed or stuck:
            C.QTimer.singleShot(0, lambda: window.recovered_saves(fixed, stuck))
        watcher = C.QFileSystemWatcher([str(marker)], window)

        def activate(*_):
            try:
                with request.open("rb") as f:
                    message = json.loads(f.read(32768))
                request.unlink()
                if (
                    isinstance(message, list)
                    and len(message) == 3
                    and message[0] in (*PAGES, "terminal")
                    and all(p is None or isinstance(p, str) for p in message[1:])
                ):
                    window.reveal(*message)
            except (OSError, ValueError, RecursionError):
                window.reveal("manager")

        watcher.fileChanged.connect(activate)
        if page == "tray":
            if not window.manager.icon.isVisible():
                window.reveal("manager")
            C.QTimer.singleShot(
                0, lambda: window.manager.attempt(window.manager.auto_start)
            )
        else:
            window.reveal(*args)
        if request.exists():
            activate()
        if page == "design" and not layout and not wall and onboard.needed():
            C.QTimer.singleShot(0, window.setup)
        status = app.exec()
        return True if window.again else status
    finally:
        os.close(fd)
