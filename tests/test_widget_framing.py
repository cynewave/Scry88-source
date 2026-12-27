import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import arrange, designer, media, render, theme
from scry88.qt import C, W
from scry88.wizard import Wizard, Framing


class WidgetFraming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.doc = theme.read("examples/video-widget.yaml")
        self.w = self.doc["widgets"][0]
        self.w.update(width=200, height=100)
        self.frame = Image.new("RGB", (200, 100), "red")
        self.frame.paste("blue", (100, 0, 200, 100))

    def editor(self):
        editor = designer.Editor(self.doc)
        self.addCleanup(editor.close)
        self.addCleanup(lambda: setattr(editor, "original", editor.snapshot()))
        return editor

    def test_pan_zoom_and_bounds(self):
        style = self.w["style"]
        values = {"_clips": {self.w["clip"]: self.frame}}
        for fit in ("cover", "stretch", "contain"):
            style.update(zoom=200, pan_x=0, fit=fit)
            self.assertEqual(
                render.tile(self.w, values).getpixel((100, 50))[:3], (255, 0, 0)
            )
            style.update(pan_x=10000)
            self.assertEqual(
                render.tile(self.w, values).getpixel((100, 50))[:3], (0, 0, 255)
            )
            style.update(zoom=1, pan_y=10000)
            self.assertEqual(render.tile(self.w, values).size, (200, 100))
        for key, value in [("zoom", 0), ("zoom", 801), ("pan_y", -1), ("pan_x", 10001)]:
            with patch.dict(style, {key: value}), self.assertRaises(ValueError):
                theme.validate(self.doc)

    def test_framing_dialog_and_reset(self):
        with TemporaryDirectory() as folder:
            clip = Path(folder) / "example.png"
            self.frame.save(clip)
            editor = self.editor()
            editor.players.paths[self.w["clip"]] = str(clip)
            editor.sync_video()
            before = deepcopy(editor.doc)
            wizard = Wizard(editor, self.w)
            self.addCleanup(wizard.reject)

            def move(dialog):
                dialog.show()
                self.app.processEvents()
                self.assertEqual(dialog.size_px, (200, 100))
                dialog.fill()
                dialog.slider.setValue(200)
                rect = dialog.view.rect_for_panel()
                start = rect.center()
                dialog.view.mousePressEvent(Mock(position=lambda: start))
                dialog.view.mouseMoveEvent(
                    Mock(position=lambda: start - C.QPointF(rect.width() / 2, 0))
                )
                dialog.view.mouseReleaseEvent(None)
                dialog.accept()
                return 1

            with patch.object(Framing, "exec", move):
                wizard.frame_video()
            self.assertEqual(wizard.style["pan_x"], 10000)
            self.assertEqual(wizard.style["zoom"], 200)
            with patch.object(Framing, "exec", return_value=0):
                wizard.frame_video()
            self.assertEqual(wizard.draft["style"]["zoom"], 200)
            wizard.ratio.setChecked(True)
            wizard.fields["opacity"].setValue(35)
            size = wizard.draft["width"], wizard.draft["height"]
            wizard.reset_button.click()
            self.assertEqual((wizard.draft["width"], wizard.draft["height"]), size)
            self.assertEqual(wizard.draft["opacity"], 1)
            self.assertEqual(wizard.draft["clip"], self.w["clip"])
            self.assertEqual(wizard.clip_path, str(clip))
            self.assertTrue(wizard.ratio.isChecked(), "Part of the size")
            self.assertEqual(render.video_crop(wizard.style), media.Crop())
            self.assertEqual(editor.doc, before)

    def test_single_corner_shift_and_undo(self):
        editor = self.editor()
        editor.select(0)
        tile = editor.current()
        event = Mock()
        event.modifiers.return_value = C.Qt.KeyboardModifier.ShiftModifier
        event.pos.return_value = C.QPointF(199, 99)
        event.scenePos.return_value = C.QPointF(215, 115)
        tile.mousePressEvent(event)
        event.scenePos.return_value = C.QPointF(315, 115)
        tile.mouseMoveEvent(event)
        tile.mouseReleaseEvent(event)
        self.assertEqual((tile.widget["width"], tile.widget["height"]), (300, 150))
        editor.undo()
        self.assertEqual(editor.doc["widgets"][0]["width"], 200)
        editor.aspect_lock.click()
        editor.controls["width"].setValue(260)
        self.assertEqual(editor.current().widget["height"], 130)
        with TemporaryDirectory() as folder:
            layout = Path(folder) / "test.yaml"
            theme.write(layout, editor.doc)
            self.assertTrue(theme.read(layout)["widgets"][0]["lock_ratio"])

    def test_locked_corners_clamp_and_anchor(self):
        self.w.update(lock_ratio=True, x=150, y=300)
        for left in (False, True):
            for top in (False, True):
                for d in (-2000, 2000):
                    (box,) = arrange.resized([self.w], (480, 1920), (left, top), (d, 0))
                    self.assertLessEqual(abs(box["width"] - 2 * box["height"]), 1)
                    self.assertEqual(box["x"] + left * box["width"], 150 + left * 200)
                    self.assertEqual(box["y"] + top * box["height"], 300 + top * 100)
                    theme.validate(dict(self.doc, widgets=[self.w | box]))
