import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scry88 import designer as d
from scry88 import media, sensors, theme

try:
    from PySide6.QtTest import QTest
except ImportError:
    from PyQt6.QtTest import QTest


class Media(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_edges(self):
        im = Image.new("RGB", (100, 100), "red")
        im.paste("blue", (0, 50, 100, 100))
        for pos, color in [(0, (255, 0, 0)), (1, (0, 0, 255))]:
            self.assertEqual(
                media.compose(im, (100, 25), media.Crop(1, 0.5, pos)).getpixel(
                    (50, 10)
                ),
                color,
            )
        self.assertEqual(
            media.compose(im, (100, 25), media.Crop(0.25)).getpixel((1, 1)), (8, 14, 24)
        )
        with self.assertRaises(ValueError):
            media.Crop(float("nan"))

    def test_private_binding(self):
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)):
            doc = self.root / "layout.yaml"
            theme.write(doc, theme.read("examples/monitor-16.yaml"))
            crop = media.Crop(2, 0.7, 0.3)
            wall = self.root / "wall.png"
            media.save_binding(doc, wall, crop)
            self.assertEqual(media.load_binding(doc), (str(wall), crop))
            self.assertNotIn("wall.png", doc.read_text())
            self.assertEqual(media.load_binding(self.root / "other.yaml")[0], None)
            media.save_binding(doc, None, crop)
            self.assertEqual(media.load_binding(doc)[0], None)

    def test_motion(self):
        for ext in ("gif", "png", "webp"):
            path = self.root / ("loop." + ext)
            a, b = [Image.new("RGB", (100, 80), color) for color in ["red", "blue"]]
            a.save(path, save_all=True, append_images=[b], duration=110, loop=0)
            bg = media.Background(path)
            try:
                self.assertTrue(bg.animated)
                colors = set()
                for _ in range(12):
                    colors.add(bg.frame.getpixel((10, 10)))
                    time.sleep(0.03)
                self.assertEqual(len(colors), 2)
            finally:
                bg.close()
            self.assertFalse(bg.thread.is_alive())

    @unittest.skipUnless(Path("/usr/bin/ffmpeg").exists(), "FFmpeg required")
    def test_short_video_loops_and_closes(self):
        path = self.root / "video.mp4"
        subprocess.run(
            [
                "/usr/bin/ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=12",
                "-t",
                "0.5",
                "-an",
                "-c:v",
                "mpeg4",
                str(path),
            ],
            check=True,
        )
        bg = media.Background(path)
        try:
            start = bg.frame
            time.sleep(0.8)
            self.assertFalse(bg.error)
            self.assertIsNot(start, bg.frame)
            self.assertTrue(bg.thread.is_alive())
        finally:
            bg.close()
        self.assertIsNotNone(bg.proc.poll())

    def test_sensors(self):
        with patch.object(
            sensors,
            "nvidia",
            return_value=[["0", "Card", "42", "58", "1000", "2000", "156", "N/A"]],
        ) as vendor:
            catalog = sensors.Sensors()
            vendor.reset_mock()
            catalog.sample(["cpu"])
            vendor.assert_not_called()
            vals = catalog.sample()
            self.assertEqual(vals["gpu0.vram"], 50)
            self.assertEqual(vals["gpu0.temperature"], "58°C")
            self.assertNotIn("gpu0.fan", vals)
            doc = theme.read("examples/portrait.yaml")
            for key in catalog.names:
                doc["widgets"][0]["source"] = key
                theme.validate(doc)


class Interaction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = d.W.QApplication.instance() or d.W.QApplication([])

    def setUp(self):
        self.editor = d.Editor(theme.read("examples/monitor-16.yaml"))
        self.editor.show()
        self.app.processEvents()

    def tearDown(self):
        self.editor.original = self.editor.snapshot()
        self.editor.close()
        self.app.processEvents()

    def test_limit_order_and_history(self):
        e = self.editor
        e.add()
        self.assertEqual(len(e.tiles), 17)
        e.undo()
        self.assertEqual(len(e.tiles), 16)
        e.select(0)
        e.move_layer(1)
        self.assertEqual(e.doc["widgets"][1]["source"], "time")
        e.undo()
        self.assertEqual(e.doc["widgets"][0]["source"], "time")
        e.redo()
        self.assertEqual(e.doc["widgets"][1]["source"], "time")
        e.remove()
        e.duplicate()
        self.assertEqual(len(e.tiles), 16)

    def test_resize_drag(self):
        e = self.editor
        t = e.current()
        p = e.view.mapFromScene(
            t.mapToScene(t.boundingRect().bottomRight() - d.C.QPointF(5, 5))
        )
        left = d.C.Qt.MouseButton.LeftButton
        view = e.view.viewport()
        QTest.mousePress(view, left, pos=p)
        QTest.mouseMove(view, p - d.C.QPoint(22, 22))
        QTest.mouseRelease(view, left, pos=p - d.C.QPoint(22, 22))
        self.assertLess(t.widget["width"], 227)
        e.undo()
        self.assertEqual(e.current().widget["width"], 227)

    def test_drag_wall(self):
        e = self.editor
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "wall.png"
            Image.new("RGB", (500, 500), "red").save(p)
            source = media.Background(p)
            dialog = d.Framing(e, source, media.Crop())
            dialog.show()
            self.app.processEvents()
            dialog.overlay.setChecked(True)
            v = dialog.view
            start = v.rect().center()
            left = d.C.Qt.MouseButton.LeftButton
            QTest.mousePress(v, left, pos=start)
            QTest.mouseMove(v, start + d.C.QPoint(0, 35))
            QTest.mouseRelease(v, left, pos=start + d.C.QPoint(0, 35))
            self.assertLess(dialog.crop.y, 0.5)
            dialog.fit()
            self.assertEqual(dialog.crop.zoom, 0.25)
            dialog.reject()
            source.close()


class SimulatedPanel(unittest.TestCase):
    def test_animated_display_without_usb(self):
        import io

        from scry88.__main__ import main

        with tempfile.TemporaryDirectory() as folder:
            layout = Path(folder) / "clean.yaml"
            theme.write(
                layout, dict(version=1, rotation=90, background="#000000", widgets=[])
            )
            path = Path(folder) / "loop.gif"
            a, b = [Image.new("RGB", (200, 200), color) for color in ["red", "blue"]]
            a.save(path, save_all=True, append_images=[b], duration=150, loop=0)
            with (
                patch("scry88.lianli.Panel") as panel,
                patch(
                    "sys.argv",
                    [
                        "scry88",
                        "display",
                        str(layout),
                        "--wallpaper",
                        str(path),
                        "--frames",
                        "7",
                    ],
                ),
            ):
                self.assertEqual(main(), 0)
                frames = panel.return_value.__enter__.return_value.frame.call_args_list
                self.assertEqual(len(frames), 7)
                self.assertGreater(len({call.args[0] for call in frames}), 1)
                self.assertEqual(
                    Image.open(io.BytesIO(frames[0].args[0])).size, (480, 1920)
                )
