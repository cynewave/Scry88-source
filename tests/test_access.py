import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import (
    application, console, designer, devices, onboard, render, runtime, sensors,
    service, styles, theme, ui, units, welcome, wizard,
)
from scry88.qt import C, G, W

FIELDS = (
    W.QAbstractButton, W.QLineEdit, W.QComboBox, W.QAbstractSpinBox, W.QSlider,
    W.QAbstractItemView,
)


def press(widget, key, mods=C.Qt.KeyboardModifier.NoModifier):
    for kind in (C.QEvent.Type.KeyPress, C.QEvent.Type.KeyRelease):
        W.QApplication.sendEvent(widget, G.QKeyEvent(kind, key, mods))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        os.mkdir(root + "/run", 0o700)
        env = {f"XDG_{k}_HOME": root for k in ("CONFIG", "STATE", "DATA")}
        self.enterContext(patch.dict(os.environ, env, XDG_RUNTIME_DIR=root + "/run"))
        self.enterContext(patch.object(service, "active", return_value=None))
        self.enterContext(patch.object(onboard, "state", return_value=(False, False)))
        self.found = self.enterContext(patch.object(devices, "discover", return_value=[]))

    @staticmethod
    def discard(editor):
        """Close without the question about unsaved changes, also after a failure."""
        editor.original = editor.snapshot()
        editor.close()


class Keyboard(Base):
    def window(self):
        onboard.create("simple", 90)
        w = application.Workspace()

        def close():
            w.editor.original = w.editor.snapshot()
            w.exiting = True
            w.close()

        w.reveal("design")
        self.addCleanup(close)
        return w

    def unnamed(self, top):
        self.app.processEvents()
        labelled = {l.buddy() for l in top.findChildren(W.QLabel) if l.buddy()}
        bad = []
        for x in top.findChildren(W.QWidget):
            parent = x.parentWidget()
            if (
                not isinstance(x, FIELDS)
                or not x.isVisibleTo(top)
                or isinstance(x, W.QHeaderView)
                or isinstance(parent, (W.QComboBox, W.QAbstractSpinBox, W.QTabBar, W.QTableView))
                or x.objectName().startswith("qt_")
            ):
                continue
            text = x.text() if isinstance(x, W.QAbstractButton) else ""
            if not (x.accessibleName() or text or x in labelled):
                bad.append((type(x).__name__, x.toolTip()))
        return bad

    def test_every_field_can_be_spoken(self):
        w = self.window()
        for small in (False, True):
            w.editor.set_compact(small)
            for tab in (0, 1):
                w.editor.tabs.setCurrentIndex(tab)
                self.assertEqual(self.unnamed(w), [])
        w.reveal("playback")
        p = w.playback
        for i in range(4):
            p.tabs.setCurrentIndex(i)
            if i == 2:
                p.mapping("cpu", "memory")
            else:
                p.insert(i, {"layout": "dashboard.yaml", "level": 5})
            row = p.tables[i].cellWidget(0, 1)
            self.assertTrue(row.accessibleName())
            self.assertFalse(p.tables[i].tabKeyNavigation(), "Tab can leave the table")
            self.assertEqual(self.unnamed(w), [])
        p.saved = p.collect()
        for page in ("themes", "manager"):
            w.reveal(page)
            self.assertEqual(self.unnamed(w), [])
        for box in (welcome.Setup(w), wizard.Wizard(w.editor)):
            self.assertEqual(self.unnamed(box), [])
            box.deleteLater()
        self.assertIn("Not running", w.display.accessibleName())

    def test_canvas_and_pages_without_a_mouse(self):
        w = self.window()
        e = w.editor
        e.select(0)
        key = C.Qt.Key
        for k, row in ((key.Key_PageDown, 1), (key.Key_PageUp, 0), (key.Key_PageUp, len(e.tiles) - 1)):
            press(e.view, k)
            self.assertEqual(e.rows, {row})
        before = e.current().widget["x"]
        press(e.view, key.Key_Left)
        self.assertLess(e.current().widget["x"], before)
        for page, b in w.rail.items():
            self.assertFalse(b.shortcut().isEmpty())
        for action in e.placement.modes.values():
            button = e.placement.widgetForAction(action)
            self.assertTrue(button.focusPolicy() & C.Qt.FocusPolicy.TabFocus)

    def test_leaving_the_terminal(self):
        c = console.Console(lambda: (20, 5), lambda: None)
        self.addCleanup(c.stop)
        with patch.object(console, "shell", return_value="/bin/sh"):
            c.start()
        flag = C.Qt.KeyboardModifier
        with patch.object(c.share, "setFocus") as focus, patch.object(c.session, "send") as send:
            press(c.view, C.Qt.Key.Key_Tab)
            focus.assert_not_called()
            send.assert_called_once()
            press(c.view, C.Qt.Key.Key_Backtab, flag.ControlModifier | flag.ShiftModifier)
            focus.assert_called_once()

    def test_narrow_window(self):
        w = self.window()
        w.resize(960, 560)
        self.app.processEvents()
        self.assertLessEqual(w.minimumSizeHint().width(), 960)
        self.assertEqual(w.width(), 960)
        self.assertEqual(w.editor.facing.text(), "")
        self.assertTrue(w.editor.facing.accessibleName().startswith("Landscape"))
        w.resize(1300, 700)
        self.app.processEvents()
        self.assertEqual(w.editor.facing.text(), "Landscape")

    def test_large_desktop_text(self):
        old = self.app.font(), self.app.styleSheet()
        self.addCleanup(lambda: (self.app.setFont(old[0]), self.app.setStyleSheet(old[1]), setattr(ui, "SCALE", 1)))
        for pixels, wanted in ((12, 100), (13, 100), (17, 131), (40, 160)):
            font = G.QFont(self.app.font())
            font.setPixelSize(pixels)
            self.app.setFont(font)
            ui.apply(self.app)
            self.assertAlmostEqual(ui.px(100), wanted, delta=1)
        self.assertIn("font-size: 21px", self.app.styleSheet())


class Help(Base):
    def test_panel_states(self):
        for states, words in (
            ([], "simulator"),
            (["Access available"], "ready"),
            (["Interface in use"], "another program"),
            (["Permission needed"], "administrator password"),
            (["Access available"] * 2, "2 panels"),
        ):
            self.found.return_value = [(f"1-{i}", "/dev/x", s) for i, s in enumerate(states)]
            with patch.object(onboard, "rule_installed", return_value=False):
                box = welcome.Setup()
            self.assertIn(words, box.panel.text())
            self.assertEqual(box.allow.isVisibleTo(box), states == ["Permission needed"])
            box.deleteLater()
        self.found.return_value = [("1-3", "/dev/x", "Interface in use")]
        with patch.object(service, "active", return_value=(1, "x", "1-3")):
            box = welcome.Setup()
            self.assertIn("already showing", box.panel.text())

    def test_optional_extras(self):
        with patch.object(onboard, "found", return_value=False):
            for info, start in (
                ({"ID": "ubuntu"}, "sudo apt install "),
                ({"ID": "linuxmint", "ID_LIKE": "ubuntu debian"}, "sudo apt install "),
                ({"ID": "fedora"}, "sudo dnf install "),
                ({"ID": "cachyos", "ID_LIKE": "arch"}, "sudo pacman -S "),
                ({"ID": "nixos"}, ""),
            ):
                with (
                    patch.object(onboard.platform, "freedesktop_os_release", return_value=info),
                    patch.object(sys, "prefix", sys.base_prefix),
                ):
                    uses, command = onboard.missing()
                self.assertGreaterEqual(len(uses), 2)
                self.assertTrue(command.startswith(start) if start else not command)
            with patch.object(sys, "prefix", "/venv"):
                self.assertEqual(onboard.missing()[1], "")
            with patch.object(onboard, "missing", return_value=(["Videos"], "sudo apt install ffmpeg")):
                box = welcome.Setup()
                box.copy_command()
                self.assertEqual(self.app.clipboard().text(), "sudo apt install ffmpeg")
        with patch.object(onboard, "missing", return_value=([], "")):
            self.assertFalse(hasattr(welcome.Setup(), "command"))


class Widgets(Base):
    def test_date_and_time_together(self):
        w = dict(
            source="datetime", label="NOW", x=0, y=0, width=348, height=228,
            accent="#53ead6", opacity=1, background_opacity=1, style={"kind": "value"},
        )
        theme.validate(dict(version=1, rotation=90, background="#000000", widgets=[w]))
        now = sensors.Sensors(basic=True).sample({"datetime"})
        self.assertEqual(now["datetime"], now["time"] + units.SPLIT + now["date"])
        values = {"datetime": "14:45" + units.SPLIT + "Fri 25 Dec"}
        self.assertEqual(units.together(w, values), ("14:45", "Fri 25 Dec"))
        self.assertEqual(units.together({**w, "clock": 12}, values), ("2:45 PM", "Fri 25 Dec"))
        self.assertEqual(units.together(w, {"time": "14:45", "date": "Fri 25 Dec"}), ("14:45", "Fri 25 Dec"))
        self.assertEqual(units.reading(w, {}), "—")
        self.assertIsNone(styles.number("datetime", values["datetime"]))
        for item in (w, {k: v for k, v in w.items() if k != "style"}):
            first = render.tile(item, values).tobytes()
            for other in ("14:46" + units.SPLIT + "Fri 25 Dec", "14:45" + units.SPLIT + "Sat 26 Dec"):
                self.assertNotEqual(first, render.tile(item, {"datetime": other}).tobytes())
        self.assertNotEqual(first, render.tile({**item, "clock": 12}, values).tobytes())
        e = designer.Editor(dict(version=1, rotation=90, background="#000000", widgets=[]))
        self.addCleanup(self.discard, e)
        e.add_kind("datetime")
        self.assertEqual(e.doc["widgets"][0]["source"], "datetime")
        e.set_clock(e.clock_field.findData(12))
        self.assertEqual(e.doc["widgets"][0]["clock"], 12)

    def test_leaving_out_value_or_picture(self):
        values = {"memory": 52, "_history": {"memory": (10, 90, 52)}}
        other = {"memory": 53, "_history": {"memory": (10, 90, 52)}}
        base = dict(
            source="memory", label="RAM", x=0, y=0, width=300, height=200,
            accent="#53ead6", opacity=1, background_opacity=1,
        )

        def draw(kind, readings=values, label="RAM", **flags):
            w = dict(base, label=label, style=dict(kind=kind, **flags))
            theme.validate(dict(version=1, rotation=90, background="#000000", widgets=[w]))
            return render.tile(w, readings).tobytes()

        number = draw("value")
        for kind in ("bar", "gauge", "graph"):
            full = draw(kind)
            self.assertEqual(full, draw(kind, show_value=True, show_graphic=True))
            quiet = draw(kind, show_value=False)
            self.assertNotIn(quiet, (full, number, draw(kind, label="", show_value=False)))
            # Only the picture may depend on the reading.
            changed = quiet != draw(kind, other, show_value=False)
            self.assertEqual(changed, kind != "graph")
            self.assertEqual(draw(kind, show_graphic=False), number)
            self.assertEqual(draw(kind, show_graphic=False, show_value=False), draw("text"))
        self.assertEqual(draw("auto", show_value=False), draw("bar", show_value=False))
        for bad in (1, "no", None):
            with self.assertRaises(ValueError):
                draw("bar", show_value=bad)

        e = designer.Editor(dict(version=1, rotation=90, background="#000000", widgets=[]))
        self.addCleanup(self.discard, e)
        e.add_kind("clock")
        self.assertFalse(e.shown["show_value"].isVisibleTo(e))
        for kind in ("bar", "gauge", "graph"):
            e.add_kind(kind)
            self.assertEqual(e.shown["show_graphic"].text(), f"Show {kind}")
            self.assertTrue(e.shown["show_value"].isVisibleTo(e))
            before = e.snapshot()
            e.shown["show_value"].click()
            w = e.current().widget
            self.assertIs(w["style"]["show_value"], False)
            # A look changes the colors, not what is shown.
            styles.restyle(w, "Neon")
            self.assertIs(w["style"]["show_value"], False)
            e.undo()
            self.assertEqual(e.snapshot(), before)
            self.assertTrue(e.shown["show_value"].isChecked())
        e.shown["show_graphic"].click()
        box = wizard.Wizard(e, e.current().widget)
        self.addCleanup(box.deleteLater)
        self.assertFalse(box.fields["show_graphic"].isChecked())
        box.fields["show_value"].setChecked(False)
        self.assertIs(box.draft["style"]["show_value"], False)
        box.reset_widget()
        self.assertNotIn("show_value", box.draft["style"])
        # An unstyled widget from an older file.
        e.load_doc(dict(version=1, rotation=90, background="#000000", widgets=[dict(base)]))
        e.shown["show_value"].click()
        theme.validate(e.doc)
        self.assertIs(e.current().widget["style"]["show_value"], False)

    def test_labels_say_what_is_shown(self):
        names = dict(
            sensors.BASE,
            **{
                "cpu3": "CPU · core 3 usage",
                "disk.data": "Storage · /mnt/data usage",
                "gpu0.vram": "GPU 0 · Card · VRAM",
                "gpu1.temperature": "GPU 1 · Card · TEMPERATURE",
                "hw.k10temp.0.temp1": "k10temp #1 · Tctl (temp1)",
                "hw.nct_x.1.fan2": "nct_x #2 · fan2 (fan2)",
                "net.eth0.rx": "eth0 · download",
            },
        )
        for source, wanted in {
            "cpu3": "CORE 3", "disk.data": "STORAGE /MNT/DATA", "gpu0.vram": "VRAM",
            "gpu1.temperature": "GPU 1 TEMP", "hw.k10temp.0.temp1": "K10TEMP TCTL TEMP",
            "hw.nct_x.1.fan2": "NCT X 2 FAN 2", "net.eth0.rx": "ETH0 DOWNLOAD",
            "memory": "MEMORY",
        }.items():
            self.assertEqual(sensors.caption(source, names), wanted)
        e = designer.Editor(dict(version=1, rotation=90, background="#000000", widgets=[]))
        self.addCleanup(self.discard, e)
        self.enterContext(patch.object(e.sensors, "names", names))
        field, label = e.controls["source"], e.controls["label"]
        for name in names:
            if field.findData(name) < 0:
                field.addItem(name, name)

        def show(source):
            field.setCurrentIndex(field.findData(source))
            return e.current().widget["label"], label.text()

        for kind in ("number", "gauge", "bar", "graph"):
            e.add_kind(kind)
            self.assertEqual(show("disk"), ("STORAGE",) * 2)
            self.assertEqual(show("net.eth0.rx"), ("ETH0 DOWNLOAD",) * 2)
        e.undo()
        self.assertEqual(e.current().widget["label"], "STORAGE")
        # Whatever the user typed stays, and so does an empty label.
        for typed in ("My disk", ""):
            label.setText(typed)
            label.textEdited.emit(typed)
            self.assertEqual(show("memory"), (typed, typed))
            self.assertEqual(show("cpu"), (typed, typed))
        box = wizard.Wizard(e, e.current().widget)
        self.addCleanup(box.deleteLater)
        pick = lambda s: box.source.setCurrentIndex(box.source.findData(s))
        box.label.setText("Mine")
        pick("memory")
        self.assertEqual(box.label.text(), "Mine")
        box.label.setText("MEMORY")
        pick("cpu3")
        self.assertEqual((box.label.text(), box.draft["label"]), ("CORE 3", "CORE 3"))

    def test_many_widgets(self):
        doc = theme.read("examples/styled-16.yaml")
        e = designer.Editor(deepcopy(doc))
        self.addCleanup(self.discard, e)
        for _ in range(3):
            e.select(set(range(len(e.tiles))))
            e.duplicate()
        self.assertEqual(len(e.tiles), 128)
        e.add_kind("clock")
        self.assertEqual(e.count.text(), "129")
        e.group_button.click()
        path = Path(os.environ["XDG_STATE_HOME"], "many.yaml")
        theme.write(path, e.doc)
        self.assertEqual(len(theme.read(path)["widgets"]), 129)
        page = runtime.Page(path, theme.read(path))
        self.addCleanup(page.close)
        self.assertEqual(page.frame(sensors.Sensors(basic=True), 0).size, (1920, 480))
        # The file size still protects against a hostile theme.
        with patch.object(theme, "LIMIT", 1000):
            e.add_kind("clock")
            self.assertIn("size limit", e.statusBar().currentMessage())
            e.select(0)
            e.duplicate()
        self.assertEqual(len(e.tiles), 129)
        path.write_bytes(b"#" * (theme.LIMIT + 1))
        with self.assertRaisesRegex(ValueError, "256 KiB"):
            theme.read(path)


if __name__ == "__main__":
    unittest.main()
