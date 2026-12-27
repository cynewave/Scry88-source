"""Sound of video widgets, without touching the computer's speakers."""

import array
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scry88 import clips, media, sound, styles, theme


def until(test, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False


class Relay(unittest.TestCase):
    """The part between the decoder and the system's player."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "samples"
        self.code = f"import sys,shutil;shutil.copyfileobj(sys.stdin.buffer,open({str(self.out)!r},'ab'),1024)"
        self.volumes = []
        tool = patch.object(sound, "command", self.command)
        tool.start()
        self.addCleanup(tool.stop)
        self.end, self.start = os.pipe()

    def command(self, volume):
        self.volumes.append(volume)
        return [sys.executable, "-I", "-c", self.code]

    def test_volume_changes_without_reopening_the_video(self):
        sink = sound.Sink(self.end, 40)
        os.write(self.start, b"\1\2\3\4" * 100)
        self.assertTrue(until(lambda: self.out.exists() and self.volumes == [40]))
        sink.volume = 80
        os.write(self.start, b"\1\2\3\4" * 100)
        self.assertTrue(until(lambda: self.volumes == [40, 80]))
        sink.volume = 0
        os.write(self.start, b"\1\2\3\4" * 100)
        self.assertTrue(until(lambda: sink.proc is None))
        os.close(self.start)
        self.assertTrue(until(lambda: not sink.thread.is_alive()))
        sink.close()

    def test_stuck_player_never_blocks_and_samples_stay_whole(self):
        self.code = f"import sys,time;time.sleep(1.5);open({str(self.out)!r},'wb').write(sys.stdin.buffer.read())"
        sink = sound.Sink(self.end, 40)
        began = time.monotonic()
        sample = bytes((1, 2, 3, 4))
        for _ in range(60):
            os.write(self.start, sample * 2400)
        self.assertLess(time.monotonic() - began, 1.4)
        os.close(self.start)
        self.assertTrue(until(lambda: not sink.thread.is_alive()))
        self.assertIsNone(sink.proc)

    def test_partial_writes(self):
        sink = sound.Sink.__new__(sound.Sink)
        sink.volume = sink.playing = 5
        sink.next, sink.rest = 0, b""
        sink.proc = MagicMock()
        sink.proc.poll.return_value = None
        got = bytearray()
        limits = [1, 6, 11, 4096, 3, 4096, 4096]

        def write(fd, data):
            n = min(len(data), limits.pop(0) if limits else 4096)
            got.extend(data[:n])
            return n

        with patch.object(sound.os, "write", write):
            for _ in range(9):
                sink.play(bytes((1, 2, 3, 4)) * 5)
        self.assertEqual(bytes(got[: len(got) // 4 * 4]), bytes((1, 2, 3, 4)) * (len(got) // 4))

    def test_missing_player_is_said_once(self):
        with patch.object(sound, "command", return_value=None), patch.object(sound.Sink, "failed", autospec=True, side_effect=sound.Sink.failed) as said:
            sink = sound.Sink(self.end, 40)
            for _ in range(20):
                os.write(self.start, bytes(400))
                time.sleep(0.005)
            os.close(self.start)
            self.assertTrue(until(lambda: not sink.thread.is_alive()))
        self.assertEqual(said.call_count, 1)

    def test_crashing_player_waits(self):
        self.code = "raise SystemExit(1)"
        sink = sound.Sink(self.end, 40)
        for _ in range(30):
            os.write(self.start, bytes(400))
            time.sleep(0.02)
        os.close(self.start)
        self.assertTrue(until(lambda: not sink.thread.is_alive()))
        self.assertEqual(len(self.volumes), 1)

    def tearDown(self):
        try:
            os.close(self.start)
        except OSError:
            pass


class Levels(unittest.TestCase):
    def test_commands(self):
        for tool in ("/usr/bin/pacat", "/usr/bin/pw-cat"):
            with patch.object(sound.Path, "exists", lambda p, t=tool: str(p) == t):
                self.assertEqual(sound.command(50)[0], tool)
        with patch.object(sound.Path, "exists", lambda p: False):
            self.assertIsNone(sound.command(50))

    def test_off_unless_asked(self):
        self.assertIs(styles.DEFAULTS["sound"], False)
        styles.validate({"kind": "video", "sound": True, "volume": 100})
        for bad in ({"sound": 1}, {"volume": 101}, {"volume": 5.5}):
            with self.assertRaises(ValueError):
                styles.validate(bad)
        w = dict(source="video", clip="a", style={"kind": "video"})
        loud = dict(w, style={"kind": "video", "sound": True, "volume": 30})
        p = clips.Players(audible=True)
        p.paths = {"a": "/x.mp4"}
        self.assertEqual(p.volume("/x.mp4", {"widgets": [w]}), 0)
        self.assertEqual(p.volume("/x.mp4", {"widgets": [w, loud, loud | {"style": loud["style"] | {"volume": 60}}]}), 60)
        p.audible = False
        self.assertEqual(p.volume("/x.mp4", {"widgets": [loud]}), 0)

    def test_a_silent_file_is_opened_once(self):
        doc = theme.read("examples/landscape.yaml")
        w = dict(doc["widgets"][0], source="video", clip="a" * 32, style={"kind": "video", "sound": True, "volume": 30})
        doc["widgets"] = [w]
        opened = []

        def player(path, box, volume):
            opened.append(volume)
            return MagicMock(volume=0, animated=True)

        p = clips.Players(audible=True)
        p.paths = {"a" * 32: "/x.mp4"}
        with patch.object(clips, "player", player):
            for _ in range(3):
                p.sync(doc)
            self.assertEqual(opened, [30])
            w["style"]["sound"] = False
            p.sync(doc)
            self.assertEqual(p.active["/x.mp4"].volume, 0)
            self.assertEqual(opened, [30], "Muting does not restart the picture")
            w["style"]["sound"] = True
            p.sync(doc)
            self.assertEqual(opened, [30, 30])


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is optional")
class Decoding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        make = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=12:duration=2"]
        cls.tone, cls.mute = cls.root / "tone.mkv", cls.root / "mute.mkv"
        subprocess.run([*make, "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "mpeg4", "-c:a", "pcm_s16le", cls.tone], check=True)
        subprocess.run([*make, "-c:v", "mpeg4", cls.mute], check=True)

    def test_sound_comes_through_the_confined_decoder(self):
        out = self.root / "heard"
        code = f"import sys,shutil;shutil.copyfileobj(sys.stdin.buffer,open({str(out)!r},'wb'),1024)"
        with patch.object(sound, "command", return_value=[sys.executable, "-I", "-c", code]):
            clip = media.Background(self.tone, widget=True, volume=50)
            self.addCleanup(clip.close)
            self.assertIsNotNone(clip.frame)
            self.assertTrue(until(lambda: out.exists() and out.stat().st_size > 200000))
            first = clip.updated
            self.assertTrue(until(lambda: clip.updated > first))
            clip.close()
            self.assertFalse(clip.sink.thread.is_alive())
        data = array.array("h", out.read_bytes()[: 192000 // 2])
        left = data[::2]
        crossings = sum(a < 0 <= b for a, b in zip(left, left[1:]))
        self.assertAlmostEqual(crossings / (len(left) / sound.RATE), 440, delta=12)

    def test_no_sound_track_or_not_asked(self):
        for file, volume in ((self.mute, 50), (self.tone, 0)):
            before = len(os.listdir("/proc/self/fd"))
            clip = media.Background(file, widget=True, volume=volume)
            self.assertIsNone(clip.sink)
            self.assertIsNotNone(clip.frame)
            clip.close()
            self.assertEqual(len(os.listdir("/proc/self/fd")), before)


if __name__ == "__main__":
    unittest.main()
