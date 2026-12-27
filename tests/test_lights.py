import colorsys
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scry88 import lights, resources, runtime, theme

SPECTRUM = {"hue_start": 190, "hue_end": 375, "cycle_seconds": 24, "wave_spread": 1.0}


class Lights(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)))
        self.enterContext(patch.object(resources, "still", return_value=False))
        (self.root / "scry88").mkdir()
        self.settings = self.root / "spectrum.json"
        self.settings.write_text(json.dumps(SPECTRUM | {"fps": 20}))

    def follow(self, on=True):
        lights.path().write_text(json.dumps({"follow": on, "settings": str(self.settings)}))

    def test_settings(self):
        self.assertIsNone(lights.load())
        self.follow()
        self.assertEqual(lights.load(), SPECTRUM)
        self.follow(False)
        self.assertIsNone(lights.load())
        self.follow()
        for bad in ("", "[]", "{}", json.dumps(SPECTRUM | {"cycle_seconds": 0}),
                    json.dumps(SPECTRUM | {"hue_end": True}), json.dumps(SPECTRUM | {"hue_end": float("nan")})):
            self.settings.write_text(bad)
            self.assertIsNone(lights.load())

    def test_never_yellow_or_green(self):
        for i in range(2000):
            for color in lights.shades(round(lights.hue(SPECTRUM, i * 0.024))).values():
                r, g, b = (int(color[k:k + 2], 16) / 255 for k in (1, 3, 5))
                found = colorsys.rgb_to_hsv(r, g, b)[0] * 360
                self.assertFalse(20 < found < 185, (color, found))

    def test_returns_the_same_way(self):
        self.assertAlmostEqual(lights.hue(SPECTRUM, 0), 190)
        self.assertAlmostEqual(lights.hue(SPECTRUM, 12), 375)
        self.assertAlmostEqual(lights.hue(SPECTRUM, 5), lights.hue(SPECTRUM, 19))
        self.assertAlmostEqual(lights.hue(SPECTRUM, 0, 0.5), 375)

    def test_page(self):
        doc = theme.read(Path("examples/styled-16.yaml"))
        kept = json.dumps(doc)
        page = runtime.Page(self.root / "a.yaml", doc, wallpaper=False)
        self.addCleanup(page.close)
        page.lights = lights.Follower()
        # Graphs grow with time, so a page that never follows shows what to expect.
        control = runtime.Page(self.root / "a.yaml", doc, wallpaper=False)
        self.addCleanup(control.close)
        sensors = MagicMock()
        sensors.sample.side_effect = lambda names: {n: 5 for n in names}
        with patch.object(lights.time, "monotonic", return_value=100):
            plain = page.frame(sensors, 100).tobytes()
            self.assertEqual(plain, control.frame(sensors, 100).tobytes())
            self.assertIsNone(page.frame(sensors, 100.3))
            self.assertGreater(page.interval, lights.STEP)
            self.follow()
            first = page.frame(sensors, 102.5).tobytes()
            self.assertNotEqual(control.frame(sensors, 102.5).tobytes(), first)
        self.assertEqual(page.interval, lights.STEP)
        self.assertIsNone(page.frame(sensors, 102.6))
        with patch.object(lights.time, "monotonic", return_value=106):
            self.assertNotEqual(first, page.frame(sensors, 102.8).tobytes())
        self.follow(False)
        self.assertEqual(control.frame(sensors, 105).tobytes(), page.frame(sensors, 105).tobytes())
        self.assertEqual(json.dumps(doc), kept)


if __name__ == "__main__":
    unittest.main()
