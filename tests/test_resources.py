import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import media, performance, resources, runtime, styles
from scry88.qt import W


class Choice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)))
        self.addCleanup(resources.use, "balanced")

    def test_file(self):
        self.assertEqual(resources.load(), resources.DEFAULTS)
        resources.change(mode="eco")
        resources.change(ease=False)
        self.assertEqual(resources.load(), {"mode": "eco", "ease": False, "still": False})
        for bad in ("", "[]", '{"mode": []}', '{"mode": "x", "ease": true}', "[" * 5000):
            resources.path().write_text(bad)
            self.assertEqual(resources.load(), resources.DEFAULTS)
        with self.assertRaises(ValueError):
            resources.change(mode="turbo")

    def test_decoder_follows_the_mode(self):
        clip = self.root / "a.mp4"
        clip.touch()
        probe = '{"streams":[{"codec_type":"video","width":1920,"height":1080}]}'
        found = {}
        with patch.object(media, "isolated", return_value=probe):
            for name in resources.MODES:
                resources.use(name)
                size, args, _ = media.video_args(clip)
                found[name] = size[0], next(a for a in args if a.startswith("fps=")).split(",")[0]
        self.assertEqual(found, {"eco": (1287, "fps=8"), "balanced": (1920, "fps=12"), "performance": (1920, "fps=24")})

    def test_page_interval(self):
        page = MagicMock(animated=False, typing=False, lights=None)
        want = {"eco": 1, "balanced": 1, "performance": 0.5}
        for name, seconds in want.items():
            resources.use(name)
            self.assertEqual(runtime.Page.interval.fget(page), seconds)

    def test_graphs_cover_the_same_time(self):
        w = [{"source": "cpu", "style": {"kind": "graph"}}]
        for step in (0.5, 1, 2):
            history, charted, now = styles.History(), None, 100.0
            while now < 300:
                charted = now - 1 if charted is None else charted
                times = min(120, int(now - charted + 0.1))
                charted += times
                rows = history.update(w, {"cpu": now}, times)
                now += step
            self.assertEqual(len(rows["cpu"]), 120)
            self.assertAlmostEqual(rows["cpu"][0], now - 120, delta=3)

    def test_screen(self):
        manager = MagicMock()
        manager.attempt = lambda fn: fn()
        box = performance.Performance(manager)
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.mode.currentData(), "balanced")
        box.choose(mode="performance")
        manager.send.assert_called_once_with("reload")
        self.assertEqual((resources.load()["mode"], box.mode.currentData()), ("performance", "performance"))
        manager.process.return_value = 0
        box.ease.click()
        self.assertFalse(resources.load()["ease"])
        manager.send.assert_called_once()


class Easing(unittest.TestCase):
    def setUp(self):
        self.addCleanup(resources.use, "balanced")

    def play(self, governor, cost, seconds, now=0.0):
        seen = [governor.fps]
        end = now + seconds
        while now < end:
            if governor.feed(cost, now):
                seen.append(governor.fps)
            now += max(cost, governor.interval)
        return seen, now

    def test_down_and_up(self):
        resources.use("performance")
        g = resources.Governor()
        seen, now = self.play(g, 0.1, 120)
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.assertLess(g.interval, 1)
        self.assertGreaterEqual(g.interval, 0.1)
        seen, now = self.play(g, 0.005, 600, now)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(g.fps, 24)

    def test_floor_and_no_flapping(self):
        g = resources.Governor()
        self.play(g, 2, 300)
        self.assertEqual(g.fps, resources.FLOOR)
        g = resources.Governor()
        # Work that fits only at a lower rate settles there.
        seen, now = self.play(g, 0.1, 60)
        low = g.fps
        seen, _ = self.play(g, 0.1, 900, now)
        self.assertEqual(seen, [low])

    def test_short_peaks_and_off(self):
        g = resources.Governor()
        for i in range(600):
            g.feed(0.5 if i % 20 == 0 else 0.01, i / 12)
        self.assertEqual(g.fps, 12)
        g = resources.Governor(False)
        self.play(g, 2, 100)
        self.assertEqual(g.fps, 12)


if __name__ == "__main__":
    unittest.main()
