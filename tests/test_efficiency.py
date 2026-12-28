import itertools
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageChops

from scry88 import clips, media, render, runtime, sensors, styles, theme, units

KEY = "ab" * 16


class Drawing(unittest.TestCase):
    """The fast path must match the plain renderer used by the designer."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)))
        self.movie = self.root / "clip.gif"
        frames = [Image.effect_noise((160, 120), n).convert("RGB") for n in (20, 90)]
        frames[0].save(
            self.movie, save_all=True, append_images=frames[1:], duration=100, loop=0
        )
        self.layout = self.root / "page.yaml"

    def page(self, doc, wall=None):
        theme.write(self.layout, doc)
        clips.save(self.layout, doc, {KEY: self.movie})
        media.save_binding(self.layout, wall, media.Crop())
        page = runtime.Page(self.layout, doc)
        self.addCleanup(page.close)
        return page

    def doc(self, opacity, radius, fit, shadow):
        base = dict(accent="#ffbd7b", background_opacity=0.7)
        clip = dict(base, source="video", clip=KEY, label="V", opacity=opacity)
        style = dict(kind="video", radius=radius, fit=fit, shadow=shadow, border=2)
        return dict(
            version=1,
            rotation=0,
            background="#233551",
            widgets=[
                dict(base, source="cpu", label="Under", opacity=0.8, x=0, y=0, width=300, height=300),
                dict(clip, x=100, y=100, width=300, height=260, style=style),
                dict(base, source="memory", label="Over", opacity=0.9, x=250, y=200, width=200, height=200),
                dict(clip, x=200, y=300, width=200, height=200, style=style),
                dict(base, source="cpu", label="Apart", opacity=1, x=0, y=900, width=300, height=200),
            ],
        )

    def test_matches_plain_renderer(self):
        sampler = Mock(sample=lambda _: {"cpu": 42, "memory": 61})
        for args in itertools.product((1, 0.6), (0, 30), ("cover", "contain"), (0, 12)):
            with self.subTest(args):
                doc = self.doc(*args)
                page = self.page(doc)
                got = page.frame(sampler, time.monotonic())
                values = dict(page.values, _clips=dict(zip([KEY], page.stamp[1:])))
                want = render.render(doc, values)
                worst = max(high for _, high in ImageChops.difference(got, want).getextrema())
                self.assertLessEqual(worst, 2)
                # Restoring and repainting must not accumulate semi-transparent layers.
                page.stamp = None
                again = page.frame(sampler, time.monotonic())
                values["_clips"] = dict(zip([KEY], page.stamp[1:]))
                want = render.render(doc, values)
                worst = max(high for _, high in ImageChops.difference(again, want).getextrema())
                self.assertLessEqual(worst, 2)
                page.close()

    def test_animated_wallpaper(self):
        doc = self.doc(0.6, 30, "cover", 0)
        page = self.page(doc, self.movie)
        got = page.frame(Mock(sample=lambda _: {"cpu": 42, "memory": 61}), 0)
        wall = media.compose(page.stamp[0], page.size, media.Crop())
        want = render.render(doc, dict(page.values, _clips={KEY: page.stamp[1]}), wall)
        worst = max(high for _, high in ImageChops.difference(got, want).getextrema())
        self.assertLessEqual(worst, 4)

    def test_repeats_are_skipped(self):
        page = self.page(self.doc(1, 0, "cover", 0))
        sampler = Mock(sample=lambda _: {"cpu": 42, "memory": 61})
        self.assertIsNotNone(page.frame(sampler, 0))
        (player,) = page.players.active.values()
        player.paused = True
        time.sleep(0.15)
        page.frame(sampler, 0.1)
        self.assertIsNone(page.frame(sampler, 0.2))
        base = page.base
        self.assertLess(sum(p.width * p.height for p, _ in page.patches), 921600 / 2)
        player.paused = False
        until = time.monotonic() + 2
        while page.frame(sampler, 0.3) is None and time.monotonic() < until:
            time.sleep(0.02)
        self.assertIs(page.base, base)

    def test_enlarging_gives_the_same_picture(self):
        import random
        noise = Image.frombytes("RGB", (24, 24), random.Random(1).randbytes(24 * 24 * 3))
        for source in ((483, 858), (640, 360), (300, 75), (2400, 1350)):
            frame = noise.resize(source, Image.Resampling.BICUBIC)
            for size, crop in itertools.product(((1920, 480), (480, 1920)), (
                    media.Crop(), media.Crop(1, 0, 0), media.Crop(1, 1, 1), media.Crop(3, 0.3, 0.8), media.Crop(0.5))):
                with self.subTest(source=source, size=size, crop=crop):
                    x, y, a, _ = media.geometry(source, size, crop)
                    s = source[0] / a
                    want = frame.transform(size, Image.Transform.AFFINE, (s, 0, -x * s, 0, s, -y * s),
                                           resample=Image.Resampling.BILINEAR, fillcolor="#080e18")
                    worst = max(high for _, high in ImageChops.difference(media.compose(frame, size, crop), want).getextrema())
                    self.assertLessEqual(worst, 1)

    def test_decodes_only_what_is_shown(self):
        big = self.root / "big.png"
        Image.new("RGB", (1600, 1200), "red").save(big)
        small = media.Background(big, widget=True, box=(200, 100))
        self.assertEqual(small.frame.size, (200, 150))
        self.assertEqual(media.Background(self.movie.with_name("big.png"), widget=True, box=(5000, 10)).frame.width, 832)


class Readings(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)))

    def put(self, path, value):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(value))

    def test_rediscovery_keeps_rates(self):
        with patch.object(sensors, "nvidia", return_value=[]):
            s = sensors.Sensors()
            keys = [k for k in s.names if k.startswith("net.")]
            if not keys:
                self.skipTest("No network interface")
            s.sample(keys)
            time.sleep(0.02)
            s.discover()
            self.assertIn(keys[0], s.sample(keys))

    def test_nvidia_is_polled_sparingly(self):
        row = ["0", "Card", "42", "58", "1000", "2000", "156", "30"]
        with (
            patch.object(sensors, "nvidia", return_value=[row]) as query,
            patch.object(sensors, "cards", return_value=[]),
            patch.object(sensors.time, "monotonic") as now,
        ):
            now.return_value = 100
            s = sensors.Sensors()
            for t in range(100, 109):
                now.return_value = t
                self.assertEqual(s.sample(["gpu0.load"])["gpu0.load"], 42)
            self.assertEqual(query.call_count, 3)
            query.return_value = []
            now.return_value = 200
            s.discover()
            self.assertIn("gpu0.load", s.names)

    def test_other_cards(self):
        for path, value in {
            "card0/device/vendor": "0x1002",
            "card0/device/gpu_busy_percent": 37,
            "card0/device/mem_info_vram_used": 1,
            "card0/device/mem_info_vram_total": 4,
            "card0/device/hwmon/hwmon3/temp1_input": 50000,
            "card0/device/hwmon/hwmon3/pwm1": 255,
            "card0-DP-1/enabled": "enabled",
            "card1/device/vendor": "0x8086",
            "card1/gt/gt0/rc6_residency_ms": 1000,
        }.items():
            self.put(path, value)
        with (
            patch.object(sensors, "DRM", self.root),
            patch.object(sensors, "nvidia", return_value=[]),
            patch.object(sensors.time, "monotonic") as now,
        ):
            now.return_value = 10
            s = sensors.Sensors()
            v = s.sample()
            self.assertEqual((v["gpu0.load"], v["gpu0.vram"], v["gpu0.fan"]), (37, 25, 100))
            self.assertEqual(v["gpu0.temperature"], "50°C")
            self.assertNotIn("gpu0.power", s.names)
            self.assertNotIn("gpu1.load", v)
            now.return_value = 12
            self.put("card1/gt/gt0/rc6_residency_ms", 2500)
            self.assertEqual(s.sample(["gpu1.load"])["gpu1.load"], 25)

    def test_drives(self):
        self.put(
            "mounts",
            "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            "2 1 8:1 / /srv/again rw - ext4 /dev/sda1 rw\n"
            "3 1 8:2 / /media/person/My\\040Disk rw - ext4 /dev/sdb1 rw\n"
            "4 1 8:3 / /boot/efi rw - vfat /dev/sda2 rw\n"
            "5 1 0:9 / /net rw - nfs4 host:/x rw\n",
        )
        with patch.object(sensors, "MOUNTS", self.root / "mounts"):
            self.assertEqual(sensors.drives(), {"My_Disk": "/media/person/My Disk"})

    def test_units(self):
        from datetime import datetime

        self.assertEqual(units.load(), units.DEFAULTS)
        units.save(12, True)
        self.assertEqual(units.load(), {"clock": 12, "fahrenheit": True})
        for hour, shown in ((0, "12:05 AM"), (12, "12:05 PM"), (17, "5:05 PM")):
            self.assertEqual(units.clock(datetime(2026, 1, 1, hour, 5), 12), shown)
        self.assertEqual(units.temperature(50, True), "122.0°F")
        for shown in ("0:05", "00:05", "12:05 AM"):
            for hours, wanted in ((12, "12:05 AM"), (24, "00:05")):
                w = {"source": "time", "clock": hours}
                self.assertEqual(units.reading(w, {"time": shown}), wanted)
        self.assertEqual(units.reading({"source": "time", "clock": 24}, {"time": "2:45 PM"}), "14:45")
        self.assertEqual(units.reading({"source": "time", "clock": 24}, {"time": "12:00 PM"}), "12:00")
        self.assertEqual(units.reading({"source": "time", "clock": 12}, {}), "—")
        self.assertEqual(units.reading({"source": "time"}, {"time": "14:45"}), "14:45")
        self.assertEqual(styles.number("gpu0.temperature", "122°F"), 50)
        units.path().write_text("{}")
        self.assertEqual(units.load(), units.DEFAULTS)
        self.assertIn(units.suggested()["clock"], (12, 24))
