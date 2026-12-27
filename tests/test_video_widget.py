import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import clips, designer, render, runtime, theme
from scry88.wizard import Wizard, W


class VideoWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=folder.name))
        self.doc = theme.read("examples/video-widget.yaml")
        self.w = self.doc["widgets"][0]
        self.key = self.w["clip"]
        self.layout = self.root / "test.yaml"
        self.path = self.root / "local.gif"
        Image.new("RGB", (128, 72), "red").save(
            self.path,
            save_all=True,
            append_images=[Image.new("RGB", (128, 72), "blue")],
            duration=120,
            loop=0,
        )

    def test_video_scope_and_bounds(self):
        with self.assertRaises(ValueError):
            theme.validate(dict(self.doc, widgets=[dict(self.w, clip=str(self.path))]))
        with self.assertRaises(ValueError):
            theme.validate(
                dict(self.doc, widgets=[dict(self.w, clip=c * 32) for c in "abc"])
            )
        with self.assertRaises(ValueError):
            theme.validate(dict(self.doc, widgets=[dict(self.w, source="cpu")]))
        clips.save(self.layout, self.doc, {self.key: self.path})
        self.assertEqual(clips.load(self.root / "copy.yaml", self.doc), {})
        self.assertEqual(clips.binding(self.layout).stat().st_mode & 0o777, 0o600)
        self.path.unlink()
        page = runtime.Page(self.layout, self.doc)
        self.addCleanup(page.close)
        self.assertFalse(page.animated)
        self.assertIsNotNone(page.frame(Mock(sample=lambda _: {}), 0))

    def test_unlinked_import_cannot_reuse_local_clip(self):
        players = clips.Players()
        players.paths[self.key] = str(self.path)
        players.merge(self.layout, self.doc)
        self.assertNotIn(self.w["clip"], players.paths)
        self.assertIn(self.key, players.paths)

    def test_shared_animation_and_hidden(self):
        self.doc["widgets"].append(dict(self.w, y=300))
        clips.save(self.layout, self.doc, {self.key: self.path})
        page = runtime.Page(self.layout, self.doc)
        self.addCleanup(page.close)
        self.assertTrue(page.animated)
        self.assertFalse(page.wanted)
        (player,) = page.players.active.values()
        colors = set()
        until = time.monotonic() + 2
        while time.monotonic() < until and len(colors) < 2:
            frame = page.frame(Mock(sample=lambda _: {}), time.monotonic())
            if frame is not None:
                colors.add(frame.getpixel((220, 128)))
                self.assertEqual(
                    frame.getpixel((220, 128)), frame.getpixel((220, 412))
                )
            time.sleep(0.03)
        self.assertEqual(colors, {(255, 0, 0), (0, 0, 255)})
        for w in self.doc["widgets"]:
            w["hidden"] = True
        page.players.sync(self.doc)
        self.assertFalse(page.players.active)
        self.assertIsNotNone(player.proc.poll())

    def test_fit_and_opacity(self):
        values = {"_clips": {self.key: Image.new("RGB", (4, 200), "red")}}
        self.w["opacity"] = 0.5
        for fit in ("cover", "contain", "stretch"):
            self.w["style"]["fit"] = fit
            tile = render.tile(self.w, values)
            self.assertIn(tile.getpixel((224, 126))[3], (127, 128))
            self.assertEqual(tile.getpixel((80, 126))[3] == 0, fit == "contain")

    def test_presets_and_lock(self):
        for rotation in (0, 90, 180, 270):
            editor = designer.Editor(dict(self.doc, rotation=rotation, widgets=[]))
            dialog = Wizard(editor)
            try:
                for i in range(1, dialog.sizes.count()):
                    dialog.sizes.setCurrentIndex(i)
                    theme.validate(dict(editor.doc, widgets=[dialog.draft]))
                    self.assertEqual(dialog.sizes.currentIndex(), i)
                self.assertEqual(dialog.sizes.currentData(), editor.size_px)
                dialog.sizes.setCurrentIndex(6)
                dialog.ratio.setChecked(True)
                dialog.fields["width"].setValue(320)
                self.assertEqual(dialog.draft["height"], 180)
                self.assertEqual(dialog.sizes.currentIndex(), 0)
                dialog.fields["height"].setValue(1500)
                theme.validate(dict(editor.doc, widgets=[dialog.draft]))
                dialog.ratio.setChecked(False)
                dialog.fields["width"].setValue(101)
                self.assertEqual(dialog.draft["width"], 101)
            finally:
                dialog.reject()
                editor.close()

    def test_wizard_save_reopen(self):
        editor = designer.Editor(dict(self.doc, widgets=[]))
        self.addCleanup(editor.close)

        def choose(dialog):
            kind = dialog.fields["kind"]
            kind.setCurrentIndex(kind.findData("video"))
            self.assertFalse(dialog.finish.isEnabled())
            dialog.choose_file()
            self.assertTrue(dialog.finish.isEnabled())
            dialog.sizes.setCurrentIndex(7)
            player = dialog.preview_source
            dialog.accept()
            self.assertIsNotNone(player.proc.poll())
            return 1

        with (
            patch.object(Wizard, "exec", choose),
            patch.object(
                W.QFileDialog, "getOpenFileNames", return_value=([str(self.path)], "")
            ),
        ):
            editor.widget_dialog(None)
        with patch.object(
            W.QFileDialog, "getSaveFileName", return_value=(str(self.layout), "")
        ):
            editor.action("save")
        self.assertNotIn(str(self.path), self.layout.read_text())
        self.assertEqual(theme.read(self.layout)["widgets"][0]["height"], 448)
        with patch.object(
            W.QFileDialog, "getOpenFileName", return_value=(str(self.layout), "")
        ):
            editor.action("open")
        self.assertTrue(editor.players.animated)
