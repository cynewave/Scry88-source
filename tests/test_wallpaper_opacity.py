import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image, ImageChops

from scry88 import backup, designer, media, orient, portable, privacy, render, runtime, theme
from scry88.qt import C, W

if C.__name__.startswith("PySide6"):
    from PySide6.QtTest import QTest
else:
    from PyQt6.QtTest import QTest


def doc(seen=None, background="#000000"):
    out = dict(version=1, rotation=90, background=background, widgets=[dict(
        source="text", label="HI", x=20, y=20, width=300, height=200, accent="#ff0000", opacity=1, background_opacity=0.5)])
    if seen is not None:
        out["wallpaper_opacity"] = seen
    return out


class Fading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.still = self.root / "wall.png"
        Image.new("RGB", (1920, 480), "#c86432").save(self.still)
        self.moving = self.root / "wall.gif"
        frames = [Image.new("RGB", (1920, 480), c) for c in ("#c86432", "#3264c8")]
        frames[0].save(self.moving, save_all=True, append_images=frames[1:], duration=200, loop=0)

    def page(self, d, wall):
        file = self.root / "a.yaml"
        file.write_bytes(theme.encode(d))
        media.save_binding(file, wall, media.Crop())
        page = runtime.Page(file, theme.read(file))
        self.addCleanup(page.close)
        return page

    def drawn(self, page):
        sensors = render.Sensors()
        for _ in range(100):
            out = page.frame(sensors, time.monotonic(), again=True)
            if out is not None:
                return out.convert("RGB")
            time.sleep(0.02)
        self.fail("No frame")

    def near(self, a, b):
        self.assertLessEqual(max(abs(x - y) for x, y in zip(a, b)), 2, (a, b))

    def test_layout(self):
        for good in (0, 0.4, 1):
            theme.validate(doc(good))
        for bad in (-0.1, 1.1, True, "1", None, float("nan")):
            with self.assertRaises(ValueError):
                theme.validate({**doc(), "wallpaper_opacity": bad})

    def test_panel_still(self):
        self.near(self.drawn(self.page(doc(0.5, "#0000ff"), self.still)).getpixel((1000, 300)), (100, 50, 152))

    def test_panel_moving(self):
        page = self.page(doc(0.5), self.moving)
        self.assertTrue(page.animated)
        spot = self.drawn(page).getpixel((1000, 300))
        self.assertLessEqual(min(max(abs(a - b) for a, b in zip(spot, want)) for want in ((100, 50, 25), (25, 50, 100))), 3)

    def test_moving_matches_editor(self):
        """Widgets drawn over a faded moving wallpaper look as in the designer."""
        d = doc(0.3, "#204060")
        page = self.page(d, self.moving)
        out = self.drawn(page)
        best = min(
            max(high for _, high in ImageChops.difference(
                out, render.render(d, page.values, media.behind(Image.new("RGB", (1920, 480), c), (1920, 480), media.Crop(), d))).getextrema())
            for c in ("#c86432", "#3264c8"))
        self.assertLessEqual(best, 6)

    def test_unseen_is_not_decoded(self):
        page = self.page(doc(0), self.moving)
        self.assertIsNone(page.source)
        self.assertFalse(page.animated)
        self.assertEqual(self.drawn(page).getpixel((1000, 300)), (0, 0, 0))

    def test_travels(self):
        d = doc(0.4)
        self.assertEqual(orient.pair(d, 0)[0]["wallpaper_opacity"], 0.4)
        policy = {**privacy.DEFAULTS, "show": "clock", "backdrop": True}
        self.assertEqual(privacy.view(d, policy)["wallpaper_opacity"], 0.4)
        self.assertNotIn("wallpaper_opacity", privacy.view(doc(), policy))
        self.assertIn("Wallpaper opacity", backup.dashboard_changes(doc(), d))
        file = self.root / "a.scrytheme"
        portable.export(file, d, self.still)
        self.assertIn(b"wallpaper_opacity", theme.encode(d))

    def test_designer(self):
        e = designer.Editor(doc())
        self.addCleanup(e.close)
        self.addCleanup(lambda: setattr(e, "original", e.snapshot()))
        self.assertFalse(e.fade.action.isEnabled())
        e.set_wall(media.Background(self.still), media.Crop())
        e.original = e.snapshot()
        e.show_state()
        self.assertTrue(e.fade.action.isEnabled())
        for n in (80, 60, 50):
            e.fade.setValue(n)
        e.finish_fade()
        self.assertEqual(e.doc["wallpaper_opacity"], 0.5)
        self.near(e.wall.getpixel((1000, 300)), (100, 50, 25))
        self.assertEqual((e.fade.number.text(), e.state.text(), len(e.undo_stack)), ("50%", "Unsaved", 1))
        e.undo()
        self.assertNotIn("wallpaper_opacity", e.doc)
        self.assertEqual((e.fade.value(), e.wall.getpixel((1000, 300))), (100, (200, 100, 50)))
        e.redo()
        self.assertEqual(e.fade.value(), 50)
        e.fade.setValue(100)
        e.finish_fade()
        self.assertNotIn("wallpaper_opacity", e.doc)
        e.fade.setValue(30)
        e.finish_fade()
        e.clear()
        self.assertNotIn("wallpaper_opacity", e.doc)
        self.assertFalse(e.fade.action.isEnabled())

    def test_keyboard(self):
        """The slider can be reached, moved and left inside the open menu."""
        e = designer.Editor(doc())
        self.addCleanup(e.close)
        self.addCleanup(lambda: setattr(e, "original", e.snapshot()))
        e.set_wall(media.Background(self.still), media.Crop())
        e.show_state()
        e.show()
        menu = e.fade.action.parent()
        menu.popup(C.QPoint(0, 0))
        self.app.processEvents()
        for _ in range(3):
            QTest.keyClick(menu, C.Qt.Key.Key_Down)
        self.assertIs(menu.activeAction(), e.fade.action)
        QTest.keyClick(menu, C.Qt.Key.Key_Left)
        QTest.keyClick(menu, C.Qt.Key.Key_PageDown)
        self.assertEqual(e.fade.value(), 89)
        self.assertTrue(menu.isVisible())
        QTest.keyClick(menu, C.Qt.Key.Key_Down)
        self.assertEqual(menu.activeAction().text(), "Remove wallpaper")
        QTest.keyClick(menu, C.Qt.Key.Key_Left)
        self.assertEqual(e.fade.value(), 89)
        menu.hide()
        self.assertEqual(len(e.undo_stack), 1)
