import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import arrange, library, media, portable, recovery, theme
from scry88 import designer as d

try:
    from PySide6.QtTest import QTest
except ImportError:
    from PyQt6.QtTest import QTest


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = d.W.QApplication.instance() or d.W.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(
            os.environ,
            XDG_STATE_HOME=folder.name,
            XDG_CONFIG_HOME=folder.name,
            XDG_DATA_HOME=folder.name,
        )
        env.start()
        self.addCleanup(env.stop)
        self.e = d.Editor(theme.read("examples/landscape.yaml"))
        self.e.show()
        self.app.processEvents()

    def tearDown(self):
        self.e.original = self.e.snapshot()
        self.e.close()

    def test_widget_clipboard_and_saved_style(self):
        from scry88 import looks, matching, findsetting, wizard
        e = self.e
        e.select({0, 1})
        e.group()
        n = len(e.tiles)
        e.copy_widgets()
        old = e.selected()[0]["group"]
        e.paste_widgets()
        self.assertEqual(len(e.tiles), n + 2)
        self.assertEqual(len(e.selected()), 2)
        self.assertNotEqual(e.selected()[0]["group"], old)
        e.undo()
        self.assertEqual(len(e.tiles), n)
        e.select(0)
        e.ungroup()
        e.select(0)
        look = matching.style_of(e.selected()[0]) | {"uses": {}}
        looks.save({"Ocean": look})
        self.assertEqual(looks.load()["Ocean"], look)
        e.select(1)
        before = e.snapshot()
        with patch.object(d.W.QInputDialog, "getItem", return_value=("Ocean", True)):
            looks.manage(e, "Apply")
        self.assertEqual(e.selected()[0]["accent"], look["accent"])
        self.assertEqual(e.selected()[0]["source"], before[0]["widgets"][1]["source"])
        dlg = wizard.Wizard(e, e.selected()[0])
        self.assertTrue(any("font" in name.lower() for name, _, _ in findsetting.entries(dlg, dlg.tabs)))
        dlg.reject()

    def test_grip(self):
        e = self.e
        e.select({0, 1})
        e.group()
        before = e.snapshot()
        grip = e.grips[-1]
        p = e.view.mapFromScene(grip.sceneBoundingRect().center())
        end = p - d.C.QPoint(80, 50)
        left = d.C.Qt.MouseButton.LeftButton
        view = e.view.viewport()
        QTest.mousePress(view, left, pos=p)
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, left, pos=end)
        a, b = e.selected()
        self.assertLess(a["width"], 440)
        self.assertLess(b["height"], 440)
        self.assertEqual(a["x"], 20)
        self.assertLess(b["x"], 500)
        theme.validate(e.doc)
        e.undo()
        self.assertEqual(e.snapshot(), before)
        e.toggle("locked")
        self.assertFalse(any(t.isVisible() for t in e.grips))

    def test_bounds(self):
        for layout in ("styled-16", "portrait", "landscape"):
            doc = theme.read("examples/" + layout + ".yaml")
            items = doc["widgets"]
            size = theme.validate(doc)
            for corner in ((True, True), (True, False), (False, True), (False, False)):
                for delta in ((9999, 9999), (-9999, -9999), (157, -224)):
                    boxes = arrange.resized(items, size, corner, delta)
                    theme.validate(
                        {
                            **doc,
                            "widgets": [dict(w, **box) for w, box in zip(items, boxes)],
                        }
                    )

    def test_proportions_and_display(self):
        e = self.e
        e.select({0, 1})
        boxes = arrange.resized(
            e.selected(), e.size_px, (False, False), (-230, 0), True
        )
        self.assertEqual(arrange.extent(boxes, 0)[1], 690)
        self.assertEqual(arrange.extent(boxes, 1)[1], 330)
        e.align_display(0, 0.5)
        self.assertEqual([w["x"] for w in e.selected()], [500, 980])
        e.align_display(1, 1)
        self.assertEqual([w["y"] for w in e.selected()], [40, 40])

    def test_arrange(self):
        e = self.e
        e.select({0, 1})
        e.group()
        e.select({0, 1, 2, 3})
        e.tiles[2].setPos(1000, 10)
        e.arrange(0, "space")
        self.assertEqual([w["x"] for w in e.selected()], [20, 500, 980, 1460])
        e.arrange(1, 0)
        self.assertEqual({w["y"] for w in e.selected()}, {10})
        e.arrange(0, 1)
        self.assertEqual([w["x"] for w in e.selected()], [980, 1460, 1460, 1460])
        e.undo()
        self.assertEqual(e.doc["widgets"][0]["x"], 20)

    def test_crash_recovery(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                """
import os
from scry88 import designer as d,theme
app=d.W.QApplication([])
e=d.Editor(theme.read("examples/landscape.yaml"))
e.select({0,1})
e.group()
e.toggle("locked")
d.C.QTimer.singleShot(2700,lambda:os._exit(42))
app.exec()
""",
            ],
            timeout=10,
        )
        self.assertEqual(result.returncode, 42)
        with patch.object(
            d.W.QMessageBox, "question", return_value=d.W.QMessageBox.StandardButton.Yes
        ):
            recovery.offer(self.e)
        self.assertTrue(self.e.tiles[0].widget["locked"])
        self.assertEqual(self.e.rows, {0, 1})
        path = self.e.draft.file
        self.assertTrue(path.exists())
        self.e.undo()
        self.e.save_draft()
        self.assertFalse(path.exists())

    def test_live_and_atomic(self):
        e = self.e
        e.select({0, 1})
        e.group()
        e.save_draft()
        before = e.draft.read()
        with patch.object(d.W.QMessageBox, "question") as ask:
            recovery.offer(e)
            ask.assert_not_called()
        with patch("os.replace", side_effect=OSError("no space")):
            e.toggle("locked")
            e.save_draft()
        self.assertEqual(before, e.draft.read())
        self.assertFalse(e.draft.file.stat().st_mode & 0o077)
        with patch.object(
            d.W.QFileDialog,
            "getSaveFileName",
            return_value=(str(self.root / "saved.yaml"), ""),
        ):
            e.save()
        self.assertIsNone(e.draft)

    def test_portable(self):
        wall = self.root / "private-photo.png"
        Image.new("RGB", (32, 64), "red").save(wall)
        crop = media.Crop(1.8, 0.1, 0.7)
        dest = self.root / "share.scrytheme"
        portable.export(dest, self.e.doc, wall, crop)
        wall.unlink()
        self.assertNotIn(b"private-photo", dest.read_bytes())
        assets = self.root / "assets"
        self.assertIsNone(portable.unpack(dest, assets, lambda *_: False))
        self.assertFalse(assets.exists())
        doc, path, c = portable.unpack(dest, assets, lambda *_: True)
        self.assertEqual((doc, c), (self.e.doc, crop))
        self.assertEqual(path.parent, assets)
        with Image.open(path) as im:
            self.assertEqual(im.size, (32, 64))
        portable.unpack(dest, assets, lambda *_: True)
        self.assertEqual(len(list(assets.iterdir())), 1)
        portable.export(dest, doc)
        self.assertEqual(portable.unpack(dest, assets, None), (doc, None, media.Crop()))

    def test_hostile_entries(self):
        path = self.root / "bad.scrytheme"
        for name in (
            "../wallpaper.png",
            "/wallpaper.png",
            "wallpaper.py",
            "wallpaper.png",
        ):
            portable.export(path, self.e.doc)
            with zipfile.ZipFile(path, "a") as z:
                z.writestr(name, b"not a picture")
            with self.assertRaises((ValueError, OSError)):
                portable.unpack(path, self.root / "assets", lambda *_: True)
            self.assertFalse((self.root / "wallpaper.png").exists())
            self.assertFalse(list((self.root / "assets").glob("*")))

    def test_bundle_limits(self):
        dest = self.root / "test.scrytheme"
        for kind in ("compressed", "link", "size", "extra"):
            portable.export(dest, self.e.doc)
            with zipfile.ZipFile(dest, "a") as z:
                info = zipfile.ZipInfo("wallpaper.png")
                if kind == "compressed":
                    info.compress_type = zipfile.ZIP_DEFLATED
                if kind == "link":
                    info.external_attr = 0o120777 << 16
                z.writestr(info, b"123456")
                if kind == "extra":
                    z.writestr("ignored", "x")
            with patch.object(portable, "MAX_ASSET", 5 if kind == "size" else 99999):
                with self.assertRaises(ValueError):
                    portable.unpack(
                        dest,
                        self.root / "assets",
                        lambda *_: self.fail("Unsafe media requested consent"),
                    )
        self.assertFalse((self.root / "assets").exists())

    def test_recover_without_wallpaper(self):
        draft = recovery.Draft()
        self.e.select({0, 1})
        self.e.group()
        draft.save(self.e.doc, self.root / "missing.png", media.Crop(2))
        draft.close()
        self.e.undo()
        with patch.object(
            d.W.QMessageBox, "question", return_value=d.W.QMessageBox.StandardButton.Yes
        ):
            recovery.offer(self.e)
        self.assertEqual(self.e.rows, {0, 1})
        self.assertIsNone(self.e.source)
        self.assertEqual(self.e.crop, media.Crop())

    def test_bundle_dialog(self):
        e = self.e
        wall = self.root / "private.png"
        Image.new("RGB", (64, 64), "red").save(wall)
        e.set_wall(media.Background(wall), media.Crop(1.2))
        dlg = library.ThemeManager(e)
        dlg.reload(library.save_copy("Local", *e.snapshot()))
        path = str(self.root / "travel.scrytheme")
        with (
            patch.object(
                d.W.QMessageBox,
                "question",
                return_value=d.W.QMessageBox.StandardButton.Yes,
            ),
            patch.object(d.W.QFileDialog, "getSaveFileName", return_value=(path, "")),
            patch.object(d.W.QFileDialog, "getOpenFileName", return_value=(path, "")),
            patch.object(d.W.QInputDialog, "getText", return_value=("Imported", True)),
        ):
            dlg.export_bundle()
            dlg.import_bundle()
        self.assertEqual(dlg.path.stem, "Imported")
        self.assertNotEqual(dlg.binding()[0], str(wall))
        wall.unlink()
        dlg.apply()
        self.assertEqual(e.crop, media.Crop(1.2))
        self.assertEqual(e.wall.getpixel((0, 0)), (255, 0, 0))
