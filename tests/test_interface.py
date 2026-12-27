"""The redesigned workspace: gallery, looks, zoom, themes and navigation."""

import os
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from scry88 import devices, grid, library, onboard, panels, render, service, styles, theme, ui
from scry88.application import Workspace
from scry88.designer import Editor
from scry88.qt import C, G, W

NOKEY = C.Qt.KeyboardModifier.NoModifier


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        keys = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR")
        self.enterContext(patch.dict(os.environ, {k: str(self.root) for k in keys}))


class Design(Base):
    def setUp(self):
        super().setUp()
        self.e = e = Editor(theme.read("examples/landscape.yaml"))
        e.resize(1200, 760)
        e.show()
        self.app.processEvents()
        self.addCleanup(e.close)
        self.addCleanup(lambda: setattr(e, "original", e.snapshot()))

    def test_gallery_adds_each_kind(self):
        e = self.e
        for kind in panels.KINDS:
            if kind in ("video", "photo"):
                continue
            before = e.snapshot()
            e.cards[kind].click()
            theme.validate(e.doc)
            w = e.doc["widgets"][-1]
            self.assertEqual(w["style"]["kind"], panels.KINDS[kind][3])
            self.assertEqual(e.rows, {len(e.tiles) - 1})
            render.tile(w, {"cpu": 40, "memory": 40})
            e.undo()
            self.assertEqual(e.snapshot(), before)
        with patch.object(e, "widget_dialog") as dialog:
            e.cards["video"].click()
            dialog.assert_called_once_with(None, "video", None)

    def test_more_than_sixteen_widgets(self):
        while len(self.e.tiles) < 16:
            self.e.cards["text"].click()
        self.e.cards["gauge"].click()
        self.assertEqual(len(self.e.tiles), 17)
        self.assertEqual(self.e.count.text(), "17")

    def test_drop_lands_under_pointer(self):
        e = self.e
        data = C.QMimeData()
        data.setData(panels.MIME, b"clock")
        for mode in ("free", "grid"):
            e.placement.modes[mode].trigger()
            spot = e.view.mapFromScene(C.QPointF(960, 240))
            event = G.QDropEvent(
                C.QPointF(spot), C.Qt.DropAction.CopyAction, data,
                C.Qt.MouseButton.LeftButton, NOKEY,
            )
            count = len(e.tiles)
            e.view.dropEvent(event)
            self.app.processEvents()
            self.assertEqual(len(e.tiles), count + 1)
            w = e.doc["widgets"][-1]
            near = 4 if mode == "free" else 60
            self.assertLess(abs(w["x"] + w["width"] / 2 - 960), near)
            if mode == "grid":
                self.assertEqual((w["x"] - 6) % 60, 0)
        data.setData(panels.MIME, b"../unknown")
        e.view.dropEvent(event)
        self.app.processEvents()
        self.assertEqual(len(e.tiles), count + 1)

    def test_looks_keep_content(self):
        e = self.e
        e.doc["widgets"][1]["locked"] = True
        before = e.snapshot()
        fixed = ("source", "label", "x", "y", "width", "height", "opacity")
        for name in styles.LOOKS:
            e.select({0})
            e.scope.button(0).setChecked(True)
            e.looks[name].click()
            theme.validate(e.doc)
            self.assertEqual(e.doc["widgets"][2], before[0]["widgets"][2])
            e.undo()
            self.assertEqual(e.snapshot(), before)
            e.scope.button(1).setChecked(True)
            e.looks[name].click()
            theme.validate(e.doc)
            for old, new in zip(before[0]["widgets"], e.doc["widgets"]):
                self.assertEqual([old[k] for k in fixed], [new[k] for k in fixed])
            self.assertEqual(e.doc["widgets"][1], before[0]["widgets"][1])
            self.assertGreater(len({w["accent"] for w in e.doc["widgets"]}), 1)
            e.undo()

    def test_a_look_for_every_theme(self):
        titles = {t.split(",")[0] for t in onboard.THEMES.values()}
        self.assertEqual(set(styles.LOOKS), titles)
        self.assertEqual(set(self.e.looks), titles)

    def test_pastel_cards_match_their_accents(self):
        e = self.e
        e.scope.button(1).setChecked(True)
        e.looks["Pastel"].click()
        theme.validate(e.doc)
        tints = styles.LOOKS["Pastel"]["tints"]
        self.assertEqual(set(tints), set(styles.LOOKS["Pastel"]["accents"]))
        for w in e.doc["widgets"]:
            self.assertEqual(w["style"]["fill"], tints[w["accent"]]["fill"])

    def test_each_clock_has_its_own_format(self):
        e = self.e
        self.assertEqual(e.doc["widgets"][0]["source"], "time")
        e.select({0})
        self.assertFalse(e.clock_field.isHidden())
        self.assertEqual(e.clock_field.currentText(), "App setting")
        before = e.snapshot()
        picture = render.tile(e.doc["widgets"][0], {"time": "14:45"}).tobytes()
        e.clock_field.setCurrentIndex(e.clock_field.findData(12))
        e.clock_field.activated.emit(e.clock_field.currentIndex())
        w = e.doc["widgets"][0]
        self.assertEqual(w["clock"], 12)
        # No style appears, so the widget keeps its look.
        self.assertEqual(w.get("style"), before[0]["widgets"][0].get("style"))
        theme.validate(e.doc)
        self.assertNotEqual(render.tile(w, {"time": "14:45"}).tobytes(), picture)
        e.scope.button(1).setChecked(True)
        e.looks["Racing"].click()
        e.turn(0)
        self.assertEqual(e.doc["widgets"][0]["clock"], 12)
        for _ in range(3):
            e.undo()
        self.assertEqual(e.snapshot(), before)
        e.select({1})
        self.assertTrue(e.clock_field.isHidden())
        for bad in (13, "12", True, None):
            doc = e.snapshot()[0]
            doc["widgets"][0]["clock"] = bad
            with self.assertRaises(ValueError):
                theme.validate(doc)

    def test_clock_format_in_all_options(self):
        from scry88.wizard import Wizard

        e = self.e
        dialog = Wizard(e, {**e.doc["widgets"][0], "clock": 24})
        self.addCleanup(dialog.reject)
        self.assertEqual(dialog.clock.currentData(), 24)
        dialog.clock.setCurrentIndex(dialog.clock.findData(12))
        self.assertEqual(dialog.draft["clock"], 12)
        dialog.source.setCurrentIndex(dialog.source.findData("cpu"))
        self.assertNotIn("clock", dialog.draft)
        plain = Wizard(e, dict(e.doc["widgets"][0]))
        self.addCleanup(plain.reject)
        self.assertEqual(plain.clock.currentText(), "App setting")
        self.assertNotIn("clock", plain.draft)

    def test_accent_follows_neon_border(self):
        e = self.e
        e.select({0})
        e.looks["Neon"].click()
        e.set_accent("#ff0000")
        w = e.doc["widgets"][0]
        self.assertEqual((w["accent"], w["style"]["outline"]), ("#ff0000", "#ff0000"))
        e.select({0, 1})
        e.set_accent("#00ff00")
        self.assertEqual({w["accent"] for w in e.doc["widgets"][:2]}, {"#00ff00"})

    def test_side_panel_shows_what_applies(self):
        e = self.e
        e.select({0})
        self.assertFalse(e.several.isVisible())
        e.select({0, 1})
        self.assertTrue(e.several.isVisible())
        self.assertFalse(e.tabs.isTabEnabled(1))
        e.select(set())
        self.assertTrue(e.empty.isVisible())
        e.cards["text"].click()
        self.assertFalse(e.data_form.isRowVisible(e.controls["source"]))
        e.cards["gauge"].click()
        self.assertTrue(e.data_form.isRowVisible(e.controls["source"]))
        field = e.controls["source"]
        field.setCurrentIndex(field.findData("memory"))
        self.assertEqual(e.doc["widgets"][-1]["source"], "memory")

    def test_zoom_and_state(self):
        e = self.e
        fitted = e.view.transform().m11()
        self.assertTrue(e.zoom_label.isVisible())
        e.actions_by_name["Zoom in"].trigger()
        self.assertGreater(e.view.transform().m11(), fitted)
        e.resize(1100, 700)
        self.assertGreater(e.view.transform().m11(), fitted)
        e.set_zoom(1000)
        self.assertEqual(e.view.transform().m11(), 4)
        e.actions_by_name["Fit to window"].trigger()
        self.assertLessEqual(e.view.transform().m11(), fitted)
        self.assertNotEqual(e.state.text(), "Unsaved")
        e.cards["clock"].click()
        self.assertEqual(e.state.text(), "Unsaved")
        e.undo()
        self.assertNotEqual(e.state.text(), "Unsaved")

    def test_delete_key(self):
        self.e.select({0})
        self.app.sendEvent(
            self.e.view,
            G.QKeyEvent(C.QEvent.Type.KeyPress, C.Qt.Key.Key_Delete, NOKEY),
        )
        self.assertEqual(len(self.e.tiles), 3)

    def test_every_button_has_a_name(self):
        for b in self.e.findChildren(W.QAbstractButton):
            if b.isVisible() and not b.objectName().startswith("qt_"):
                self.assertTrue(b.accessibleName() or b.text(), b)


class Window(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(devices, "discover", return_value=[]))
        self.enterContext(patch.object(service, "active", return_value=None))
        self.enterContext(patch.object(onboard, "state", return_value=(False, False)))
        onboard.create("neon", 90)
        self.w = w = Workspace()
        w.reveal("design")

        def close():
            if w.editor:
                w.editor.original = w.editor.snapshot()
            w.quit()
            w.deleteLater()

        self.addCleanup(close)

    def test_navigation_and_themes(self):
        w = self.w
        for page in ("themes", "playback", "manager", "design"):
            w.rail[page].click()
            self.assertTrue(w.rail[page].isChecked())
            self.assertEqual(sum(b.isChecked() for b in w.rail.values()), 1)
        w.editor.themes()
        page = w.themes
        self.assertTrue(page.isVisible())
        for _ in range(len(page.paths) + 1):
            page.load_picture()
        self.assertFalse(page.waiting)
        before = w.editor.snapshot()
        page.search.setText("retro")
        page.apply_button.click()
        self.assertTrue(w.editor.isVisible())
        self.assertNotEqual(w.editor.doc, before[0])
        w.editor.undo()
        self.assertEqual(w.editor.snapshot(), before)

    def test_built_in_themes(self):
        for name in onboard.THEMES:
            doc = theme.read(library.TEMPLATES / (name + ".yaml"))
            size = theme.validate(doc)
            self.assertEqual(grid.overlaps(doc["widgets"]), 0, name)
            self.assertEqual(render.render(doc, {}).size, size)

    def test_status_chip(self):
        w = self.w
        self.assertEqual(w.display.text(), "Not running")
        with patch.object(service, "active", return_value=(1, "/x.scryprofile", "1-3")):
            w.manager.refresh()
            w.update_display()
            self.assertEqual(w.display.text(), "Panel running")
        w.manager.refresh()

    def test_schedule_saves_in_place(self):
        w = self.w
        w.reveal("playback")
        p = w.playback
        p.tables[0].cellWidget(0, 1).setValue(77)
        with patch.object(W.QFileDialog, "getSaveFileName") as ask:
            p.save_now()
            ask.assert_not_called()
        self.assertEqual(p.collect(), p.saved)
        self.assertIn("77", p.path.read_text())

    def test_style_sheet(self):
        with patch.object(self.app, "setStyle"):
            ui.apply(self.app)
        self.addCleanup(self.app.setStyleSheet, "")
        for path in re.findall(r'url\("(.+?)"\)', self.app.styleSheet()):
            self.assertTrue(Path(path).is_file(), path)
        for name in ui.SHAPES:
            self.assertFalse(ui.icon(name).isNull())


if __name__ == "__main__":
    unittest.main()
