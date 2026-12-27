import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import clips, designer, media, runtime, theme
from scry88.clips import Reel, Show
from scry88.wizard import W, Wizard

RED, GREEN, BLUE = (255, 0, 0), (0, 128, 0), (0, 0, 255)


def until(check, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def near(frame, color):
    return frame is not None and all(
        abs(a - b) < 40 for a, b in zip(frame.getpixel((20, 20)), color)
    )


class Playlists(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        cls.shared = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.shared.cleanup)
        cls.videos = []
        for name, color in (("clip 2", "red"), ("clip 10", "blue")):
            path = Path(cls.shared.name) / f"{name}.mp4"
            subprocess.run(
                ["/usr/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                 f"color={color}:s=128x72:r=12:d=0.6", "-pix_fmt", "yuv420p", str(path)],
                check=True,
            )  # fmt: skip
            cls.videos.append(str(path))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=folder.name))
        self.photos = self.root / "photos"
        self.photos.mkdir()
        self.doc = theme.read("examples/video-widget.yaml")
        self.layout = self.root / "test.yaml"

    def photo(self, name, color, size=(800, 600)):
        path = self.photos / name
        Image.new("RGB", size, color).save(path)
        return str(path)

    def photo_doc(self):
        w = self.doc["widgets"][0]
        w["source"] = w["style"]["kind"] = "photo"
        theme.validate(self.doc)
        return w

    def show(self, *args, **kwargs):
        show = Show(Reel(*args, **kwargs))
        self.addCleanup(show.close)
        return show

    def test_folder_order_and_filter(self):
        for name in ("b10.jpg", "b2.jpg", "a.png", ".hidden.png"):
            self.photo(name, "red", (8, 8))
        (self.photos / "notes.txt").write_text("no")
        (self.photos / "sub.jpg").mkdir()
        found = Reel((), str(self.photos), kind="photo").list()
        self.assertEqual([Path(f).name for f in found], ["a.png", "b2.jpg", "b10.jpg"])
        self.assertEqual(Reel((), str(self.root / "gone")).list(), [])

    def test_binding_is_private_and_checked(self):
        key = self.doc["widgets"][0]["clip"]
        reel = Reel(tuple(self.videos), shuffle=True)
        clips.save(self.layout, self.doc, {key: reel})
        self.assertEqual(clips.load(self.layout, self.doc), {key: reel})
        file = clips.binding(self.layout)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        good = json.loads(file.read_text())[key]
        for change in (
            {"files": ["relative.mp4"]},
            {"files": [], "folder": ""},
            {"files": [3]},
            {"folder": "/both"},
            {"seconds": 0},
            {"seconds": True},
            {"shuffle": 1},
            {"files": ["/x"] * (clips.FILES + 1)},
        ):
            file.write_text(json.dumps({key: {**good, **change}}))
            self.assertEqual(clips.load(self.layout, self.doc), {}, change)
        # A single video from an earlier version still loops by itself.
        file.write_text(json.dumps({key: self.videos[0]}))
        self.assertEqual(clips.load(self.layout, self.doc), {key: self.videos[0]})

    def test_videos_play_in_turn_and_start_again(self):
        show = self.show(tuple(self.videos))
        seen = []

        def watch():
            for color in (RED, BLUE):
                if near(show.frame, color) and seen[-1:] != [color]:
                    seen.append(color)
            return len(seen) == 3

        self.assertTrue(until(watch), seen)
        self.assertEqual(seen, [RED, BLUE, RED])
        self.assertTrue(show.animated)
        show.close()
        self.assertFalse(show.thread.is_alive())
        self.assertIsNotNone(show.current.proc.poll())

    def test_one_decoder_and_no_blank_between(self):
        show = self.show(tuple(self.videos))
        old = show.current
        real = media.Background
        states = []

        def start(*args, **kwargs):
            states.append((old.proc.poll() is not None, show.frame is not None))
            return real(*args, **kwargs)

        with patch.object(media, "Background", start):
            self.assertTrue(until(lambda: show.current is not old))
        self.assertEqual(states[0], (True, True))

    def test_photos_change_and_broken_files_are_skipped(self):
        self.photo("1.png", "red")
        (self.photos / "2.png").write_bytes(b"not a picture")
        self.photo("3.png", "blue")
        show = self.show((), str(self.photos), seconds=1, kind="photo")
        self.assertTrue(near(show.frame, RED))
        self.assertFalse(show.animated)
        self.assertTrue(until(lambda: near(show.frame, BLUE)))
        self.photo("4.png", "green")
        self.assertTrue(until(lambda: near(show.frame, GREEN)))
        # Nothing keeps decoding between pictures.
        self.assertIsNotNone(show.current.proc.poll())

    def test_pause_holds_a_photo(self):
        files = self.photo("1.png", "red"), self.photo("2.png", "blue")
        show = self.show(files, seconds=1, kind="photo")
        show.paused = True
        self.assertFalse(until(lambda: near(show.frame, BLUE), 1.6))
        show.paused = False
        self.assertTrue(until(lambda: near(show.frame, BLUE)))

    def test_folder_can_appear_later(self):
        missing = self.photos / "drive"
        with patch.object(clips, "RETRY", 0.1):
            show = self.show((), str(missing), kind="photo")
            self.assertIsNone(show.frame)
            missing.mkdir()
            self.photo("drive/1.png", "red")
            self.assertTrue(until(lambda: near(show.frame, RED)))

    def test_shuffle_plays_all(self):
        files = tuple(self.photo(f"{i}.png", "red", (8, 8)) for i in range(5))
        show = Show.__new__(Show)
        played = []
        show.reel, show.last = Reel(files, shuffle=True, kind="photo"), None
        show.stop = Mock(is_set=lambda: len(played) >= 10)
        show.play = lambda file, alone: played.append(file) or True
        show.work()
        self.assertEqual(sorted(played[:5]), sorted(files))
        self.assertEqual(sorted(played[5:]), sorted(files))
        self.assertNotEqual(played[4], played[5])

    def test_panel_page(self):
        w = self.photo_doc()
        self.photo("1.png", "red", (1600, 1200))
        self.photo("2.png", "blue", (1600, 1200))
        reel = Reel((), str(self.photos), seconds=1, kind="photo")
        clips.save(self.layout, self.doc, {w["clip"]: reel})
        page = runtime.Page(self.layout, self.doc)
        self.addCleanup(page.close)
        sensors = Mock(sample=lambda _: {})
        self.assertFalse(page.wanted)
        self.assertEqual(page.interval, 1)
        at = w["x"] + w["width"] // 2, w["y"] + w["height"] // 2
        self.assertEqual(page.frame(sensors, 0).getpixel(at), RED)
        self.assertIsNone(page.frame(sensors, 0.1))
        (show,) = page.players.active.values()
        # Decoded no larger than the widget needs.
        self.assertLess(show.frame.width, 1000)
        images = []
        self.assertTrue(
            until(lambda: images.append(page.frame(sensors, 0.2)) or images[-1])
        )
        self.assertEqual(images[-1].getpixel(at), BLUE)

    def test_photo_layout_rules(self):
        w = self.photo_doc()
        many = [dict(w, clip=c * 32) for c in "abcd"]
        theme.validate({**self.doc, "widgets": many})
        for bad in (
            [*many, dict(w, clip="e" * 32)],
            [dict(w, source="video")],
            [w, dict(w, source="video", style={**w["style"], "kind": "video"})],
            [{k: v for k, v in w.items() if k != "clip"}],
            [dict(w, clip="/home/me/photo.jpg")],
        ):
            with self.assertRaises(ValueError):
                theme.validate({**self.doc, "widgets": bad})

    def test_wizard(self):
        files = [self.photo("1.png", "red"), self.photo("2.png", "blue")]
        editor = designer.Editor({**self.doc, "widgets": []})
        self.addCleanup(editor.close)
        self.addCleanup(lambda: setattr(editor, "original", editor.snapshot()))
        dialog = W.QFileDialog

        def build(wizard):
            self.assertEqual(wizard.tabs.tabText(wizard.tabs.currentIndex()), "Files")
            self.assertFalse(wizard.finish.isEnabled())
            with patch.object(dialog, "getOpenFileNames", return_value=(files, "")):
                wizard.choose_file()
            self.assertTrue(wizard.finish.isEnabled())
            first = wizard.preview_source
            wizard.seconds.setValue(4)
            wizard.shuffle.setChecked(True)
            self.assertIs(wizard.preview_source, first)
            wizard.accept()
            return 1

        with patch.object(Wizard, "exec", build):
            editor.add_kind("photo")
        (w,) = editor.doc["widgets"]
        reel = Reel(tuple(files), "", True, 4, "photo")
        self.assertEqual(editor.players.paths, {w["clip"]: reel})
        self.assertTrue(editor.players.changing)
        self.assertEqual(editor.video_timer.interval(), 500)

        def edit(wizard):
            self.assertTrue(wizard.finish.isEnabled())
            self.assertEqual(wizard.file_names(), tuple(files))
            wizard.files.item(0).setSelected(True)
            wizard.remove_files()
            self.assertEqual(wizard.clip_path.files, (files[1],))
            with patch.object(
                dialog, "getExistingDirectory", return_value=str(self.photos)
            ):
                wizard.choose_folder()
            wizard.accept()
            return 1

        with patch.object(Wizard, "exec", edit):
            editor.edit_widget()
        self.assertEqual(
            editor.players.paths[editor.doc["widgets"][0]["clip"]].folder,
            str(self.photos),
        )
        editor.undo()
        self.assertEqual(editor.players.paths[editor.doc["widgets"][0]["clip"]], reel)


if __name__ == "__main__":
    unittest.main()
