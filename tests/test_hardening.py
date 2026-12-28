"""Hostile or unlucky input that once ended the program, and media that comes and goes."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from scry88 import clips, clocks, conditions, console, displays, feeds, media, online, runtime, safety, theme

HUGE = int("9" * 400)


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ, {k: folder.name for k in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME")})
        env.start()
        self.addCleanup(env.stop)


class Kept(Base):
    def test_a_file_that_cannot_be_read_is_set_aside(self):
        timers, sources = clocks.path(), online.path()
        timers.parent.mkdir(parents=True, exist_ok=True)
        timers.write_text('{"timers": {}, "reminders": [], "newer": 1}')
        self.assertEqual(clocks.load()["reminders"], [])
        clocks.control("timer.1", "start")
        self.assertIn("newer", timers.with_name("timers.json.unreadable").read_text())
        clocks.control("timer.1", "pause")
        self.assertEqual(len(list(timers.parent.glob("*.unreadable*"))), 1, "Only when it could not be read")
        timers.write_text("again")
        clocks.control("timer.1", "start")
        self.assertEqual(timers.with_name("timers.json.unreadable2").read_text(), "again")
        good = dict(id="weather", kind="weather", address=online.WEATHER, interval=1800, items=[1.0, 2.0], enabled=True)
        sources.write_text(json.dumps({"version": 1, "sources": [good, good | {"id": "weather-2", "later": 1}]}))
        self.assertEqual(online.load(), [good])
        online.save([good])
        self.assertIn("later", sources.with_name("sources.json.unreadable").read_text())
        displays.path().write_text('{"version": 2}')
        displays.save([])
        self.assertTrue(displays.path().with_name("displays.json.unreadable").exists())


class Terminals(Base):
    @unittest.skipUnless(console.pyte, "pyte is not installed")
    def test_accents_without_end(self):
        screen = console.emulator()(20, 4)
        stream = console.pyte.Stream(screen)
        began = time.monotonic()
        for _ in range(6):
            stream.feed("x" * (screen.cursor.x == 0) + "\u0333" * 8192)
        self.assertLess(time.monotonic() - began, 2)
        self.assertLessEqual(len(screen.buffer[0][0].data), 8)
        stream.feed("y e\u0301 \u05e9\u05b8\u05c1 end")
        self.assertIn("end", screen.display[0])
        self.assertIn("\u05b8", screen.display[0])


class Numbers(Base):
    def test_no_number_gets_past_the_checks(self):
        doc = dict(version=1, rotation=90, background="#000000", widgets=[
            dict(source="cpu", label="", x=0, y=0, width=300, height=300, accent="#53ead6", opacity=1, background_opacity=0)])
        theme.validate(doc)
        for bad in (HUGE, -HUGE, float("nan"), float("inf"), float("-inf"), True):
            for change in ({"other": dict(zoom=bad, x=0.5, y=0.5)}, {"other": dict(zoom=1, x=0.5, y=bad)},
                           {"widgets": [doc["widgets"][0] | {"opacity": bad}]}, {"widgets": [doc["widgets"][0] | {"width": bad}]}):
                with self.assertRaises(ValueError, msg=str(change)[:80]):
                    theme.validate(doc | change)
            with self.assertRaises(ValueError):
                conditions.validate({"when": "above", "source": "cpu", "at": bad, "clear": 1})
            self.assertFalse(feeds.finite(bad))
        for when in (["above"], {}, None, 1):
            with self.assertRaises(ValueError):
                conditions.validate({"when": when})

    def test_printer_with_an_absurd_answer(self):
        with patch.object(online, "ask", return_value={"state": "Printing", "progress": {"completion": HUGE, "printTimeLeft": HUGE}}):
            row = online.printer({"address": "http://127.0.0.1"}, "k")["jobs"][0]
        self.assertNotIn("progress", row)
        self.assertNotIn("ends", row)

    def test_any_failure_to_start_is_counted(self):
        path = self.root / "a.scryprofile"
        theme.write(self.root / "a.yaml", dict(version=1, rotation=90, background="#000000", widgets=[]))
        theme.write_yaml(path, dict(version=1, pages=[dict(layout="a.yaml", seconds=60)]))
        for _ in range(safety.LIMIT):
            guard = safety.Guard(path)
            with patch.object(runtime.render, "Sensors", side_effect=OverflowError), self.assertRaises(OverflowError):
                runtime.run(path, frames=1, guard=guard)
        guard = safety.Guard(path)
        guard.load()
        self.assertTrue(guard.blocked)


class Pictures(Base):
    def test_camera_details_do_not_stop_a_photo(self):
        def shown(file):
            picture = media.Background(file)
            self.addCleanup(picture.close)
            return picture.frame.size

        details = Image.Exif()
        details[271], details[274] = "Camera", 6
        details.get_ifd(0x8825)[1] = "N"
        for kind in ("jpg", "png", "webp"):
            file = self.root / f"photo.{kind}"
            Image.new("RGB", (400, 300), "red").save(file, exif=details)
            self.assertEqual(shown(file), (300, 400), kind)
        first, second = Image.new("RGB", (400, 300), "red"), Image.new("RGB", (400, 300), "blue")
        first.save(self.root / "many.jpg", format="MPO", save_all=True, append_images=[second])
        self.assertEqual(shown(self.root / "many.jpg"), (400, 300))
        Image.new("RGB", (40, 30)).save(self.root / "tiff.jpg", format="TIFF")
        with self.assertRaises(ValueError):
            media.Background(self.root / "tiff.jpg")


class Videos(Base):
    def setUp(self):
        super().setUp()
        self.movie = self.root / "movie.mp4"
        subprocess.run(["/usr/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=960x540:r=12,trim=end_frame=1,loop=24:1:0", "-c:v", "mpeg4", "-q:v", "2", str(self.movie)], check=True)

    def test_video_wallpaper_is_cut_exactly_where_the_picture_would_be(self):
        for size in ((480, 1920), (1920, 480)):
            for crop in (media.Crop(), media.Crop(2, 0.2, 0.9), media.Crop(8, 1, 1), media.Crop(1, 1, 1)):
                cut = media.Background(self.movie, view=(size, crop))
                whole = media.Background(self.movie)
                self.addCleanup(cut.close)
                self.addCleanup(whole.close)
                self.assertTrue(cut.framed)
                self.assertEqual(cut.frame.size, size)
                a, b = (i.resize((48, 48), Image.Resampling.BOX).convert("L").tobytes() for i in (cut.frame, media.compose(whole.frame, size, crop)))
                self.assertLess(sum(abs(x - y) for x, y in zip(a, b)) / len(a), 9, (size, crop))
        small = media.Background(self.movie, view=((480, 1920), media.Crop(0.1)))
        self.addCleanup(small.close)
        self.assertFalse(small.framed, "Does not fill the panel, so the edges are still drawn")

    def test_eco_never_stretches_a_video_that_fills_the_panel(self):
        view = (1920, 480), media.Crop()
        with patch.object(media.resources, "mode", media.resources.MODES["eco"]):
            wall = media.Background(self.movie, view=view)
        self.addCleanup(wall.close)
        self.assertTrue(wall.framed)
        self.assertEqual(wall.frame.size, view[0])

    def test_margins_stay_when_the_shape_matches_the_panel(self):
        tall = self.root / "tall.mp4"
        subprocess.run(["/usr/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=480x1920:r=12:d=1", "-c:v", "mpeg4", str(tall)], check=True)
        small = media.Background(tall, view=((480, 1920), media.Crop(0.5)))
        self.addCleanup(small.close)
        self.assertFalse(small.framed)

    def test_a_drive_that_hangs_cannot_stop_the_panel(self):
        file = self.root / "a.yaml"
        doc = dict(version=1, rotation=90, background="#000000", widgets=[])
        theme.write(file, doc)
        page = runtime.Page(file, doc)
        self.addCleanup(page.close)
        hung = threading.Event()
        self.addCleanup(hung.set)
        page.lost = "/gone.mp4", None, False
        with patch.object(clips, "stamp", side_effect=lambda f: hung.wait(20)) as stamp:
            began = time.monotonic()
            for _ in range(3):
                self.assertFalse(page.mended(1))
            page.players.active["/gone.mp4"] = MagicMock()
            page.players.fail("/gone.mp4", "x")
            self.assertLess(time.monotonic() - began, 1)
            self.assertEqual(stamp.call_count, 1, "Only one look at a time")

    def test_media_that_comes_back(self):
        late = self.root / "late.mp4"
        file = self.root / "a.yaml"
        doc = dict(version=1, rotation=90, background="#000000", widgets=[])
        theme.write(file, doc)
        media.save_binding(file, late, media.Crop())
        page = runtime.Page(file, doc)
        self.addCleanup(page.close)
        self.assertFalse(page.mended(1e6))
        page.look.join()
        self.assertFalse(page.mended(1e6), "Still missing")
        page.look.join()
        shutil.copy(self.movie, late)
        page.mended(1)
        page.look.join()
        self.assertTrue(page.mended(1))
        again = runtime.Page(file, doc)
        self.addCleanup(again.close)
        self.assertFalse(again.mended(1e6))
        again.source.error = "stopped"
        again.frame(MagicMock(sample=lambda wanted: {}), 0)
        self.assertFalse(again.mended(5))
        self.assertTrue(again.mended(runtime.MEDIA_RETRY))
        players = clips.Players()
        players.fail(str(self.root / "gone.mp4"), "x")
        self.assertEqual(players.lost[str(self.root / "gone.mp4")][1:], (None, False))

    def test_a_running_panel_shows_a_wallpaper_whose_drive_came_late(self):
        late = self.root / "late.png"
        file, path = self.root / "a.yaml", self.root / "a.scryprofile"
        theme.write(file, dict(version=1, rotation=90, background="#000000", widgets=[]))
        theme.write_yaml(path, dict(version=1, pages=[dict(layout="a.yaml", seconds=60)]))
        media.save_binding(file, late, media.Crop())
        clock, colors = [100.0], []

        pause = time.sleep

        def sleep(seconds):
            clock[0] += 1
            pause(0.005)  # The look at the drive has a thread of its own
            if clock[0] == 105:
                Image.new("RGB", (40, 10), "#ff0000").save(late)

        with patch.object(runtime, "time", MagicMock(monotonic=lambda: clock[0], sleep=sleep)), \
                patch.object(runtime, "snapshot", lambda out, image: colors.append(image.getpixel((5, 5)))):
            runtime.run(path, frames=45, output=self.root / "out.png")
        self.assertEqual((colors[0], colors[-1]), ((0, 0, 0), (255, 0, 0)))


if __name__ == "__main__":
    unittest.main()
