"""Sound levels: only a confirmed output is used, and nothing runs unseen."""

import array
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import ImageChops

from scry88 import levels, playing, render, runtime, styles, theme, wizard
from tests import test_workspace

Shell = test_workspace.Workspace


def tone(pitch, loud=1.0, right=None, count=2048):
    right = loud if right is None else right
    out = array.array("h")
    for i in range(count):
        wave = 32767 * math.sin(2 * math.pi * pitch * i / levels.RATE)
        out.extend((round(wave * loud), round(wave * right)))
    return out


FAKE = """#!%s -I
import array, math, os, sys, time
open(%r, "a").write(str(os.getpid()) + " " + " ".join(sys.argv[1:]) + chr(10))
name = next(a.partition("=")[2] for a in sys.argv if a.startswith("--device="))
mode = open(%r).read()
def say(text): os.write(2, text.encode())
if mode == "denied":
    say("Connection failure: Access denied" + chr(10)); sys.exit(1)
source = dict(other="fakemic", otherout="second.monitor").get(mode, "quiet.monitor" if name[0] == "@" else name)
say("Connection established." + chr(13))
if mode != "unsaid":
    say("Connected to device " + source + " (index: 5, suspended: no)." + chr(10))
wave = array.array("h", (round(20000 * math.sin(i // 2 / 4)) for i in range(4800))).tobytes()
sent = 0
while True:
    if mode == "quiet" and sent > 5:
        time.sleep(0.1); continue
    if mode == "moved" and sent == 8:
        say("Stream moved to device fakemic (7, not suspended)." + chr(10))
    os.write(1, wave); sent += 1
    time.sleep(0.05)
"""


class Base(unittest.TestCase):
    """An open editor, without the other editor tests."""

    setUpClass = classmethod(Shell.setUpClass.__func__)
    setUp = Shell.setUp
    tearDown = Shell.tearDown


del Shell


class Sums(unittest.TestCase):
    def test_spectrum_finds_the_pitch(self):
        for pitch in (80, 440, 1000, 6000):
            heights = levels.spectrum(tone(pitch))
            line = pitch * levels.WINDOW / levels.RATE
            band = heights.index(max(heights))
            self.assertLessEqual(levels.EDGES[band] - 1, line)
            self.assertGreaterEqual(levels.EDGES[band + 1] + 1, line)
            self.assertGreaterEqual(max(heights), levels.STEPS - 2)
        self.assertEqual(levels.spectrum(tone(500, 0)), levels.ZERO["spectrum"])
        self.assertEqual(levels.spectrum(array.array("h", [1, 2])), levels.ZERO["spectrum"])

    def test_meter_tells_sides_apart(self):
        left, right = levels.vu(tone(500, 1, 0.1))
        self.assertEqual((left, right), (levels.STEPS, round(levels.STEPS * 2 / 3)))
        self.assertEqual(levels.vu(tone(500, 0)), (0, 0))

    def test_only_monitors_are_confirmed(self):
        ok = "Connected to device a.monitor (index: 1, suspended: no)."
        self.assertIs(levels.confirmed(ok, "a"), True)
        self.assertIs(levels.confirmed(ok, levels.DEFAULT), True)
        self.assertIs(levels.confirmed(ok, "b"), False)
        for name in ("alsa_input.mic", "x.monitor.mic"):
            self.assertIs(levels.confirmed(f"Stream moved to device {name} (1, not suspended).", levels.DEFAULT), False)
        self.assertIsNone(levels.confirmed("Time: 0.1 sec; Latency: 5 usec.", "a"))

    def test_choice_is_checked(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, XDG_CONFIG_HOME=folder):
            self.assertEqual(levels.load(), "")
            levels.save("alsa_output.pci-1.hdmi")
            self.assertEqual(levels.load(), "alsa_output.pci-1.hdmi")
            self.assertEqual(levels.path().stat().st_mode & 0o777, 0o600)
            for bad in ('{"output": "a b"}', '{"output": 5}', "[]", "x", '{"output": "--device=mic"}x'):
                levels.path().write_text(bad)
                self.assertEqual(levels.load(), "")
            with self.assertRaises(ValueError):
                levels.save("a\nb")


class Listening(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.log, self.mode, fake = self.root / "log", self.root / "mode", self.root / "parec"
        fake.write_text(FAKE % (sys.executable, str(self.log), str(self.mode)))
        fake.chmod(0o755)
        self.mode.write_text("fine")
        for patcher in (
            patch.dict(os.environ, XDG_CONFIG_HOME=folder.name), patch.object(levels, "PAREC", str(fake)),
            patch.object(levels, "UNUSED", 0.4),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        levels.save("quiet")
        self.feed = levels.Feed()

    def tearDown(self):
        self.settle()

    def settle(self):
        until = time.monotonic() + 5
        while self.feed.thread and time.monotonic() < until:
            time.sleep(0.02)
        self.assertIsNone(self.feed.thread)
        self.assertIsNone(self.feed.proc)

    def until(self, test, seconds=5):
        end = time.monotonic() + seconds
        seen = []
        while time.monotonic() < end:
            seen.append(self.feed.read())
            if test(seen[-1]):
                return seen
            time.sleep(0.02)
        self.fail(f"Last answer: {seen[-1]}")

    @staticmethod
    def loud(answer):
        return isinstance(answer, dict) and max(answer["spectrum"]) > 5

    def test_nothing_runs_until_an_output_is_chosen(self):
        levels.path().unlink()
        for _ in range(3):
            self.assertEqual(self.feed.read(), levels.UNCHOSEN)
        self.assertIsNone(self.feed.thread)
        self.assertFalse(self.log.exists())

    def test_follows_and_lets_go(self):
        self.until(self.loud)
        pid = int(self.log.read_text().split()[0])
        self.assertIn("--device=quiet.monitor", self.log.read_text())
        self.settle()
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(self.feed.heights, levels.ZERO)

    def test_never_uses_another_source(self):
        for mode in ("other", "otherout", "unsaid"):
            self.mode.write_text(mode)
            self.feed = levels.Feed()
            if mode == "unsaid":
                for _ in range(20):
                    self.assertFalse(self.loud(self.feed.read()))
                    time.sleep(0.02)
            else:
                seen = self.until(lambda a: a == "Sound output is missing")
                self.assertFalse(any(map(self.loud, seen)), mode)
            self.settle()

    def test_stops_when_moved_to_a_microphone(self):
        self.mode.write_text("moved")
        self.until(self.loud)
        self.until(lambda a: a == "Sound output is missing")
        self.assertEqual(self.feed.heights, levels.ZERO)
        self.assertIsNone(self.feed.proc)

    def test_denied_missing_and_quiet(self):
        self.mode.write_text("denied")
        self.until(lambda a: a == "No access to sound")
        self.assertEqual(len(self.log.read_text().splitlines()), 1, "Does not try again at once")
        self.settle()
        with patch.object(levels, "PAREC", str(self.root / "none")):
            self.until(lambda a: a == "Install pulseaudio-utils")
            self.settle()
        self.mode.write_text("quiet")
        self.until(self.loud)
        self.until(lambda a: a == levels.ZERO)

    def test_a_new_choice_applies(self):
        self.until(self.loud)
        levels.save("second")
        self.until(lambda a: "second.monitor" in self.log.read_text())
        levels.save("")
        self.until(lambda a: a == levels.UNCHOSEN)


class Fixed:
    def __init__(self):
        self.answer = dict(levels.ZERO)

    def read(self, modes):
        return self.answer if isinstance(self.answer, str) else {m: self.answer[m] for m in modes}


class Drawing(unittest.TestCase):
    def test_panel_matches_the_editor_and_rests_in_silence(self):
        base = dict(accent="#53ead6", opacity=0.7, background_opacity=0.5, label="SOUND")
        doc = dict(version=1, rotation=90, background="#203040", widgets=[
            dict(base, source="levels", x=10, y=10, width=400, height=200, style={"kind": "levels", "shadow": 9}),
            dict(base, source="text", x=300, y=50, width=300, height=100),
            dict(base, source="levels", x=700, y=10, width=300, height=100, label="", opacity=1, style={"kind": "levels", "meter": "vu"}),
        ])
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "a.yaml"
            theme.write(file, doc)
            sensors = render.Sensors(basic=True)
            sensors.levels = Fixed()
            page = runtime.Page(file, theme.read(file))
            self.addCleanup(page.close)
            now = 1.0
            loud = {"spectrum": tuple(range(8, 32)), "vu": (40, 20)}
            soft = {"spectrum": tuple(range(24)), "vu": (3, 0)}
            for answer in (levels.ZERO, loud, soft, levels.UNCHOSEN, loud, levels.ZERO):
                sensors.levels.answer = answer
                got = page.frame(sensors, now)
                same = render.render(doc, {"levels": answer})
                worst = max(high for _, high in ImageChops.difference(got, same).getextrema())
                self.assertLessEqual(worst, 2, "Rounding only")
                self.assertIsNone(page.frame(sensors, now + 0.05), "Nothing changed")
                now += 0.1
            self.assertEqual(page.interval, 1 / 12)

    def test_every_size(self):
        for size in ((64, 64), (1920, 64), (64, 480), (1920, 480)):
            for meter in styles.CHOICES["meter"]:
                for answer in (None, levels.UNCHOSEN, levels.ZERO, {"spectrum": (40,) * 24, "vu": (40, 40)}):
                    w = dict(source="levels", label="SOUND", x=0, y=0, width=size[0], height=size[1], accent="#ffffff",
                             opacity=1, background_opacity=1, style={"kind": "levels", "meter": meter, "padding": 96})
                    self.assertEqual(render.tile(w, {"levels": answer}).size, size)


class Editing(Base):
    def test_player_output_and_style(self):
        e = self.e
        with patch.object(playing, "names", return_value=["vlc"]), patch.object(
            levels, "outputs", return_value=[("a.b", "Speakers")]
        ), patch.object(playing.Feed, "read", return_value={}), patch.object(levels.Feed, "read", return_value=levels.UNCHOSEN):
            e.add_kind("playing")
            w = e.current().widget
            self.assertEqual((w["source"], w["label"]), ("playing", "NOW PLAYING"))
            e.set_player("vlc")
            self.assertEqual(w["player"], "vlc")
            self.assertEqual(e.player_field.rows()[1], ("Vlc", "vlc"))
            e.undo()
            self.assertNotIn("player", e.current().widget)
            e.add_kind("levels")
            before = e.snapshot()
            e.output_field.fill("", e.output_field.rows())
            e.output_field.save("a.b")
            self.assertEqual(levels.load(), "a.b")
            self.assertEqual(e.snapshot(), before, "Belongs to the computer")
            e.set_meter(1)
            self.assertEqual(e.current().widget["style"]["meter"], "vu")
            theme.validate(e.doc)
            for kind in ("playing", "levels"):
                dialog = wizard.Wizard(e, None, kind)
                self.addCleanup(dialog.close)
                self.assertEqual(dialog.draft["source"], kind)
                self.assertTrue(dialog.finish.isEnabled(), dialog.note.text())


if __name__ == "__main__":
    unittest.main()
