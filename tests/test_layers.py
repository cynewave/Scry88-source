import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import designer as d
from scry88 import library, media, render, theme

try:
    from PySide6.QtTest import QTest
except ImportError:
    from PyQt6.QtTest import QTest


class Layers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = d.W.QApplication.instance() or d.W.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(
            os.environ, XDG_CONFIG_HOME=folder.name, XDG_DATA_HOME=folder.name
        )
        env.start()
        self.addCleanup(env.stop)
        self.e = d.Editor(theme.read("examples/landscape.yaml"))
        self.e.show()
        self.app.processEvents()

    def tearDown(self):
        self.e.original = self.e.snapshot()
        self.e.close()

    def test_canvas(self):
        e = self.e
        left = d.C.Qt.MouseButton.LeftButton
        ctrl = d.C.Qt.KeyboardModifier.ControlModifier
        view = e.view.viewport()
        point = e.view.mapFromScene(e.tiles[1].sceneBoundingRect().center())
        QTest.mouseClick(view, left, ctrl, point)
        self.assertEqual(e.rows, {0, 1})
        QTest.mousePress(view, left, pos=point)
        end = point - d.C.QPoint(65, 60)
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, left, pos=end)
        self.assertEqual([(w["x"], w["y"]) for w in e.selected()], [(0, 0), (480, 0)])
        e.undo()
        self.assertEqual(e.doc["widgets"][0]["x"], 20)

    def test_group(self):
        e = self.e
        e.list.item(1).setSelected(True)
        e.group_button.click()
        e.select(1)
        self.assertEqual(e.rows, {0, 1})
        QTest.keyClick(e.view, d.C.Qt.Key.Key_Right)
        self.assertEqual([w["x"] for w in e.selected()], [21, 501])
        e.move_layer(1)
        self.assertEqual(e.rows, {1, 2})
        e.duplicate()
        self.assertEqual(e.rows, {4, 5})
        self.assertNotEqual(e.selected()[0]["group"], e.tiles[1].widget["group"])
        e.ungroup()
        e.select(4)
        self.assertEqual(e.rows, {4})
        e.undo()
        self.assertEqual(e.rows, {4, 5})
        e.remove()
        self.assertEqual(len(e.tiles), 4)
        e.undo()
        self.assertEqual(len(e.tiles), 6)

    def test_lock_hide(self):
        e = self.e
        e.select({0, 1})
        e.group()
        e.lock_button.click()
        before = e.snapshot()
        e.remove()
        e.duplicate()
        e.move_layer(1)
        e.ungroup()
        e.controls["x"].setValue(5)
        QTest.keyClick(e.view, d.C.Qt.Key.Key_Right)
        self.assertEqual(before, e.snapshot())
        e.hide_button.click()
        self.assertFalse(e.tiles[0].isVisible())
        self.assertEqual(render.render(e.doc, {}).getpixel((200, 200)), (35, 53, 81))
        e.select(3)
        e.list.setCurrentRow(0)
        self.assertEqual(e.rows, {0, 1})
        e.hide_button.click()
        self.assertTrue(e.tiles[1].isVisible())
        e.lock_button.click()
        self.assertTrue(e.movable())
        e.undo()
        self.assertFalse(e.movable())

    def test_invalid_flags(self):
        for key, val in [
            ("hidden", 1),
            ("locked", "true"),
            ("group", True),
            ("group", 0),
            ("group", 1000),
        ]:
            doc = self.e.snapshot()[0]
            doc["widgets"][0][key] = val
            with self.assertRaises(ValueError):
                theme.validate(doc)

    def test_theme_library(self):
        e = self.e
        wall = self.root / "private.png"
        Image.new("RGB", (32, 32), "blue").save(wall)
        e.set_wall(media.Background(wall), media.Crop(2, 0.2, 0.3))
        e.select({0, 1})
        e.group()
        e.toggle("locked")
        before = e.snapshot()
        p = library.save_copy("One", *before)
        self.assertNotIn(str(wall), p.read_text())
        self.assertEqual(media.load_binding(p), (str(wall), before[2]))
        self.assertEqual(theme.read(p), before[0])
        for name in ["../x", "One", "", "x/y", "a" * 49]:
            with self.assertRaises(ValueError):
                library.save_copy(name, *before)
        dlg = library.ThemeManager(e)
        dlg.search.setText("glass")
        self.assertEqual(dlg.path.stem, "glass")
        with self.assertRaises(ValueError):
            library.remove_copy(dlg.path)
        dlg.apply()
        self.assertEqual(e.size_px, (1920, 480))
        self.assertIsNone(e.source)
        e.undo()
        self.assertEqual(e.snapshot(), before)
        self.assertEqual(e.wall.size, e.size_px)
        e.redo()
        dlg = library.ThemeManager(e)
        dlg.search.setText("One")
        dlg.apply()
        self.assertEqual(e.snapshot(), before)
        library.remove_copy(p)
        self.assertIsNone(media.load_binding(p)[0])
        self.assertTrue(wall.exists())

    def test_browse(self):
        e = self.e
        path = library.save_copy("Custom", *e.snapshot())
        (path.parent / "Broken.yaml").write_text("widgets: !!python/object:bad {}")
        with patch.object(theme, "read", wraps=theme.read) as read:
            dlg = library.ThemeManager(e)
            self.assertEqual(read.call_count, 1)
        dlg.search.setText("Broken")
        self.assertFalse(dlg.apply_button.isEnabled())
        dlg.search.setText("unknown")
        self.assertIsNone(dlg.doc)
        dlg.search.setText("Custom")
        self.assertTrue(dlg.apply_button.isEnabled())
        dlg.reject()

    def test_hidden_cli(self):
        from scry88.__main__ import main

        doc = self.e.snapshot()[0]
        for w in doc["widgets"]:
            w["hidden"] = True
        layout = self.root / "hidden.yaml"
        output = self.root / "preview.png"
        theme.write(layout, doc)
        with (
            patch(
                "sys.argv",
                ["scry88", "preview", str(layout), "--output", str(output)],
            ),
            patch.object(render, "Sensors") as sensors,
            patch.object(render, "tile") as tile,
        ):
            sensors.return_value.sample.return_value = {}
            self.assertEqual(main(), 0)
            sensors.return_value.sample.assert_called_once_with(set())
            self.assertEqual(library.thumbnail(doc, {}).size, (500, 125))
            tile.assert_not_called()
        with Image.open(output) as image:
            self.assertEqual(image.getpixel((200, 200)), (35, 53, 81))

    def test_limit_and_cache(self):
        e = self.e
        e.load_doc(theme.read("examples/styled-16.yaml"))
        e.select(set(range(16)))
        e.duplicate()
        self.assertEqual(len(e.tiles), 32)
        e.group()
        copies = sorted(e.rows)
        self.assertEqual(copies, list(range(16, 32)))
        e.tiles[16].pixmap()
        self.assertIsNotNone(e.tiles[16].cache)
        e.toggle("hidden")
        self.assertTrue(all(e.tiles[i].cache is None for i in copies))
        e.toggle("hidden")
        e.remove()
        self.assertEqual((len(e.tiles), e.rows), (16, {15}))
        e.undo()
        self.assertEqual(len(e.tiles), 32)

    def test_dialog_round_trip(self):
        dlg = library.ThemeManager(self.e)
        with patch.object(d.W.QInputDialog, "getText", return_value=("Mine", True)):
            dlg.save_current()
        self.assertEqual(dlg.path.stem, "Mine")
        target = self.root / "shared.yaml"
        with patch.object(
            d.W.QFileDialog, "getSaveFileName", return_value=(str(target), "")
        ):
            dlg.export()
        media.save_binding(target, self.root / "untrusted.jpg", media.Crop())
        with (
            patch.object(
                d.W.QFileDialog, "getOpenFileName", return_value=(str(target), "")
            ),
            patch.object(d.W.QInputDialog, "getText", return_value=("Imported", True)),
        ):
            dlg.import_layout()
        self.assertEqual(dlg.path.stem, "Imported")
        self.assertIsNone(dlg.binding()[0])
        self.assertEqual(dlg.doc, self.e.doc)
        with patch.object(d.W.QInputDialog, "getText", return_value=("Second", True)):
            dlg.duplicate()
        self.assertEqual(dlg.path.stem, "Second")
        saved = dlg.path
        with patch.object(
            d.W.QMessageBox, "question", return_value=d.W.QMessageBox.StandardButton.Yes
        ):
            dlg.delete()
        self.assertFalse(saved.exists())
        dlg.reject()
