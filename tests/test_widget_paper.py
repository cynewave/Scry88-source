import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import backup, clips, designer, media, portable, privacy, render, runtime, theme
from scry88.qt import C, W
from scry88.wizard import Wizard, Framing


class Papers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root), XDG_STATE_HOME=str(self.root)))
        self.file = self.root / "layout.yaml"
        self.path = self.root / "local.png"
        self.picture = Image.new("RGB", (320, 240), "#e72210")
        self.picture.save(self.path)
        self.doc = theme.read("examples/cpu-gauge.yaml")
        self.w = self.doc["widgets"][0]
        self.key = "e" * 32
        self.w.update(paper=self.key, background_opacity=1, opacity=1)
        self.w["style"].update(radius=15, shadow=0, border=0)
        self.paths = {self.key: str(self.path)}

    def test_background_dialog(self):
        editor = designer.Editor(self.doc)
        self.addCleanup(editor.deleteLater)
        self.addCleanup(editor.timer.stop)
        editor.players.paths = self.paths
        editor.sync_video()
        dialog = Wizard(editor, self.w)
        self.addCleanup(dialog.reject)

        def move(box):
            box.show()
            self.app.processEvents()
            self.assertEqual(box.size_px, (320, 320))
            self.assertTrue(box.overlay.isVisible())
            self.assertTrue(box.overlay.isChecked())
            self.assertEqual(box.overlay.text(), "Show text and graphics")
            key = box.overlay_pm.cacheKey()
            shown = box.view.grab().toImage()
            box.overlay.click()
            self.assertNotEqual(shown, box.view.grab().toImage())
            box.overlay.click()
            self.assertEqual(shown, box.view.grab().toImage())
            box.fit()
            self.assertEqual(box.slider.value(), 75)
            box.fill()
            box.slider.setValue(200)
            rect = box.view.rect_for_panel()
            box.view.mousePressEvent(Mock(position=lambda: rect.center()))
            box.view.mouseMoveEvent(Mock(position=lambda: rect.center() - C.QPointF(rect.width(), 0)))
            box.view.mouseReleaseEvent(None)
            with patch.object(render, "tile") as paint:
                box.view.grab()
                paint.assert_not_called()
            self.assertEqual(box.overlay_pm.cacheKey(), key)
            box.accept()
            return 1

        with patch.object(Framing, "exec", move):
            dialog.frame_paper()
        self.assertEqual(dialog.draft["paper_crop"], dict(zoom=2, x=1, y=0.5))
        self.assertNotIn("paper_crop", self.w)
        with patch.object(Framing, "exec", return_value=0):
            dialog.frame_paper()
        self.assertEqual(dialog.draft["paper_crop"]["zoom"], 2)
        dialog.clear_paper()
        self.assertNotIn("paper_crop", dialog.draft)

    def test_foreground_respects_privacy_and_shadow(self):
        editor = designer.Editor(self.doc)
        self.addCleanup(editor.deleteLater)
        self.addCleanup(editor.timer.stop)
        dialog = Wizard(editor, self.w)
        self.addCleanup(dialog.reject)
        dialog.fields["shadow"].setValue(12)
        dialog.fields["opacity"].setValue(100)
        before = dialog.draft.copy()
        foreground = dialog.paper_foreground().toImage()
        self.assertEqual(foreground.pixelColor(30, 30).alpha(), 0)
        self.assertEqual(dialog.draft, before)
        self.assertNotIn("_foreground_only", dialog.draft)
        dialog.draft["source"] = "terminal"
        with patch.object(dialog, "redraw") as preview:
            self.assertIsNone(dialog.paper_foreground())
            preview.assert_not_called()

    def test_two_crops_one_source(self):
        self.picture.paste("blue", (160, 0, 320, 240))
        self.picture.save(self.path)
        self.w.update(width=120, height=120, paper_crop=dict(zoom=2, x=0, y=0.5))
        right = dict(self.w, x=180, style=self.w["style"].copy(), paper_crop=dict(zoom=2, x=1, y=0.5))
        self.doc["widgets"].append(right)
        clips.save_all(self.file, self.doc, self.paths, None, media.Crop())
        doc = theme.read(self.file)
        self.assertEqual(doc, self.doc)
        page = runtime.Page(self.file, doc, wallpaper=False)
        self.addCleanup(page.close)
        self.assertEqual(len(page.players.papers), 1)
        sensors = Mock()
        sensors.sample.side_effect = lambda *_: {"cpu": 45}
        panel = page.frame(sensors, 0)
        values = {"cpu": 45, "_papers": {self.key: clips.Paper(self.path)}}
        self.assertEqual(panel.tobytes(), render.render(doc, values).tobytes())
        self.assertNotEqual(panel.getpixel((40, 40)), panel.getpixel((200, 40)))
        with patch.object(media, "compose", wraps=media.compose) as scale:
            page.frame(sensors, 2, again=True)
            scale.assert_not_called()
        doc["widgets"].pop()
        single = runtime.Page(self.file, doc, wallpaper=False)
        self.addCleanup(single.close)
        self.assertEqual(single.frame(sensors, 0).tobytes(), render.render(doc, values).tobytes())
        for copy in (privacy.view(doc, {"show":"widgets", "media":False}), portable.shared(doc)):
            theme.validate(copy)
            self.assertNotIn("paper_crop", copy["widgets"][0])

    def test_crop_limits(self):
        for bad in (-1, 0, 9, True, float("nan"), "2"):
            self.w["paper_crop"] = dict(zoom=bad, x=0, y=0)
            with self.assertRaises(ValueError):
                theme.validate(self.doc)
        self.w.pop("paper")
        self.w["paper_crop"] = dict(zoom=1, x=0, y=0)
        with self.assertRaises(ValueError):
            theme.validate(self.doc)

    def test_animation_refused_panel_keeps_motion(self):
        for ext in ("png", "gif", "webp"):
            path = self.path.with_suffix("." + ext)
            self.picture.save(path, save_all=True, duration=150, loop=0,
                              append_images=[Image.new("RGB", self.picture.size, "blue")])
            with self.assertRaisesRegex(ValueError, "Animated backgrounds"):
                clips.Paper(path)
            panel = media.Background(path)
            try:
                self.assertTrue(panel.animated)
            finally:
                panel.close()
        with self.assertRaises(ValueError):
            clips.Paper(self.path.with_suffix(".mp4"))

    def test_authorized_binding_and_privacy(self):
        clips.save_all(self.file, self.doc, self.paths, None, media.Crop())
        self.assertNotIn(str(self.path), self.file.read_text())
        self.assertEqual(clips.load(self.file, self.doc), self.paths)
        self.assertNotIn("paper", portable.shared(self.doc)["widgets"][0])
        self.assertFalse(clips.load(self.root / "other.yaml", self.doc))
        self.assertIsNone(clips.decode(str(self.path), "paper"))
        self.assertIsNone(clips.decode({"still": str(self.path)}, "video"))
        private = privacy.view(self.doc, {"show": "widgets", "media": False})
        self.assertNotIn("paper", private["widgets"][0])
        with patch.object(clips, "Paper") as load:
            page = runtime.Page(self.file, private, wallpaper=False)
            page.close()
            load.assert_not_called()
        self.w["paper"] = "/tmp/forbidden.png"
        with self.assertRaises(ValueError):
            theme.validate(self.doc)

    def test_render_and_cache(self):
        clips.save(self.file, self.doc, self.paths)
        page = runtime.Page(self.file, self.doc, wallpaper=False)
        self.addCleanup(page.close)
        sensors = Mock()
        sensors.sample.side_effect = lambda *_: {"cpu": 44}
        got = page.frame(sensors, 0)
        paper = page.players.papers[self.key]
        values = {"cpu": 44, "_papers": {self.key: paper}}
        self.assertEqual(got.tobytes(), render.render(self.doc, values).tobytes())
        self.assertNotEqual(got.tobytes(), render.render(self.doc, {"cpu": 44}).tobytes())
        self.assertFalse(page.animated)
        self.assertIsNone(page.frame(sensors, 0.02))
        args = ((90, 60), (0, 0, 89, 59), 10, 100)
        self.assertIs(paper.fit(*args), paper.fit(*args))
        tile = render.tile(self.w, values)
        self.assertEqual(tile.getpixel((0, 0))[3], 0)
        with patch.object(media, "Background") as opened:
            page.sync()
            opened.assert_not_called()
        page.close()
        self.assertFalse(page.players.papers)

    def test_missing_hidden_and_replaced(self):
        players = clips.Players()
        self.addCleanup(players.close)
        players.paths = self.paths
        self.w["hidden"] = True
        players.sync(self.doc)
        self.assertFalse(players.papers)
        self.w.pop("hidden")
        self.path.unlink()
        players.sync(self.doc)
        self.assertFalse(players.papers)
        self.assertIn(self.key, players.bad_papers)

    def test_backup_with_and_without_media(self):
        profile = self.root / "example.scryprofile"
        profile.write_text("version: 1\npages:\n- layout: layout.yaml\n  seconds: 60\n")
        clips.save_all(self.file, self.doc, self.paths, None, media.Crop())
        version = backup.current(profile)
        chosen = backup.assets(version)
        self.assertEqual(len(chosen), 1)
        dest = self.root / "images.scrybackup"
        backup.export(dest, version, chosen)
        imported = backup.read_archive(dest, self.root / "assets")
        _, links = backup.linked(imported, self.file.name)
        self.assertEqual(Path(links[self.key]).read_bytes(), self.path.read_bytes())
        self.assertNotIn("paper:", "".join(backup.redacted(version).files.values()))

    def test_changed_image_is_rechecked(self):
        self.picture.save(self.path, save_all=True, duration=150, loop=0,
                          append_images=[Image.new("RGB", self.picture.size, "blue")])
        players = clips.Players(fit=True)
        players.paths = self.paths
        players.sync(self.doc)
        self.assertFalse(players.papers)
        self.assertFalse(players.animated)
        players.close()

    def test_choose_apply_remove_undo(self):
        self.w.pop("paper")
        self.w["background_opacity"] = 0
        e = designer.Editor(self.doc)
        self.addCleanup(e.deleteLater)
        self.addCleanup(e.timer.stop)
        e.select({0})

        def apply():
            dlg = self.app.activeModalWidget()
            dlg.choose_paper()
            dlg.accept()

        with patch.object(W.QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            C.QTimer.singleShot(0, apply)
            e.widget_dialog(e.current().widget)
        key = e.current().widget["paper"]
        self.assertEqual(e.players.paths[key], str(self.path))
        self.assertEqual(e.current().widget["background_opacity"], 1)
        self.assertIn(key, e.players.papers)

        def remove():
            dlg = self.app.activeModalWidget()
            dlg.remove_paper.click()
            dlg.accept()

        C.QTimer.singleShot(0, remove)
        e.widget_dialog(e.current().widget)
        self.assertNotIn("paper", e.current().widget)
        self.assertNotIn(key, e.players.papers)
        e.undo()
        self.assertIn(key, e.players.papers)
        e.original = e.snapshot()
        e.close()
