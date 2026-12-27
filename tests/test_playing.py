"""Players, covers and the Now playing widget."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scry88 import playing, portable, privacy, render, runtime, theme


def said(status="Playing", title="Song", artist=("Band",), position=0, length=200, **more):
    info = {"xesam:title": title, "xesam:artist": list(artist), "mpris:length": int(length * 1e6)}
    return {"PlaybackStatus": status, "Position": int(position * 1e6), "Metadata": info | more}


class Bus:
    """Stands in for the session bus. Players are dictionaries, or errors to raise."""

    def __init__(self, **players):
        self.players = players
        self.asked = []
        self.closed = False

    def list_names(self):
        return ["org.other", *(playing.PREFIX + n for n in self.players)]

    def get_object(self, name, path, introspect):
        bus, short = self, name[len(playing.PREFIX):]

        class Player:
            def GetAll(self, *args, **options):
                bus.asked.append(short)
                answer = bus.players[short]
                if isinstance(answer, Exception):
                    raise answer
                return answer

        return Player()

    def close(self):
        self.closed = True


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = 100.0

    def feed(self, bus, *wanted):
        feed = playing.Feed(lambda: bus, lambda: self.now)
        feed.thread = True  # The tests ask by hand.
        feed.read(wanted or ("",))
        return feed

    def step(self, feed, *wanted, seconds=1):
        self.now += seconds
        feed.read(wanted or ("",))
        feed.poll(self.now)
        return feed.read(wanted or ("",))[wanted[0] if wanted else ""]


class Players(Base):
    def test_two_players(self):
        bus = Bus(beta=said(title="B"), alpha=said(title="A"))
        feed = self.feed(bus)
        self.assertEqual(self.step(feed).title, "A", "Equal ones go by name")
        bus.players["alpha"] = said("Paused", "A")
        self.assertEqual(self.step(feed).title, "B")
        bus.players["alpha"] = said(title="A")
        self.assertEqual(self.step(feed).title, "A", "Began last")
        bus.players["alpha"], bus.players["beta"] = said("Paused", "A"), said("Paused", "B")
        self.assertEqual(self.step(feed).title, "A", "Played last")
        self.assertEqual(self.step(feed, "beta").title, "B", "Chosen")
        del bus.players["beta"]
        self.assertEqual(self.step(feed, "beta").problem, "Nothing playing")

    def test_run_numbers_and_proxies(self):
        bus = Bus(**{"firefox.instance_1_42": said(title="Web"), "playerctld": said(title="Twice")})
        feed = self.feed(bus)
        self.assertEqual(self.step(feed, "Firefox").title, "Web")
        self.assertNotIn("playerctld", bus.asked)
        self.assertEqual(playing.names(lambda: bus), ["firefox"])

    def test_pause_seek_and_progress(self):
        bus = Bus(one=said(position=10))
        feed = self.feed(bus)
        self.assertEqual(self.step(feed).position, 10)
        self.now += 3
        self.assertEqual(feed.read()[""].position, 13, "Goes on between questions")
        bus.players["one"] = said("Paused", position=14)
        self.assertEqual(self.step(feed).position, 14)
        self.now += 3
        self.assertEqual(feed.read()[""].position, 14)
        bus.players["one"] = said(position=190)
        self.step(feed)
        self.now += 4
        self.assertEqual(feed.read()[""].position, 194)
        bus.players["one"] = said(position=199)
        self.step(feed)
        self.now += 4
        self.assertEqual(feed.read()[""].position, 200, "Never past the end")

    def test_player_that_leaves_or_hangs(self):
        bus = Bus(one=said(), two=TimeoutError())
        feed = self.feed(bus)
        self.assertEqual(self.step(feed).title, "Song")
        for _ in range(5):
            self.step(feed)
        self.assertEqual(bus.asked.count("two"), 1, "Left alone after no answer")
        del bus.players["one"]
        bus.asked.clear()
        self.assertEqual(self.step(feed), playing.NOTHING)
        self.assertEqual(bus.asked, [])
        self.assertEqual(set(feed.known), {playing.PREFIX + "two"})

    def test_odd_answers(self):
        odd = [
            {}, {"Metadata": 5, "PlaybackStatus": 7}, said(title="", artist=()),
            {"PlaybackStatus": "Playing", "Position": "x", "Rate": None, "Metadata": {"xesam:title": "T", "mpris:length": 2**63 - 1, "xesam:artist": 5, "mpris:artUrl": 9}},
        ]
        for answer in odd:
            track = self.step(self.feed(Bus(one=answer)))
            self.assertIn(track.title, ("", "T"))
            self.assertEqual(track.length, 0)
        track = self.step(self.feed(Bus(one=said(title="a\n\u202eb\0 " + "x" * 5000))))
        self.assertTrue(track.title.isprintable() and track.title.startswith("a b x"))
        self.assertLessEqual(len(track.title), playing.TEXT)

    def test_no_bus(self):
        def missing():
            raise ImportError("dbus")

        feed = playing.Feed(missing, lambda: self.now)
        feed.thread = True
        self.assertEqual(self.step(feed).problem, "Open Setup to add what is missing")

        def gone():
            raise OSError

        feed.connect = gone
        self.step(feed)
        self.assertEqual(self.step(feed, seconds=10), playing.NOTHING, "Old answers are not kept")

    def test_stops_by_itself(self):
        bus = Bus(one=said())
        with patch.object(playing, "EVERY", 0.02), patch.object(playing, "UNUSED", 0.1):
            feed = playing.Feed(lambda: bus)
            feed.read()
            until = time.monotonic() + 5
            while feed.thread and time.monotonic() < until:
                time.sleep(0.02)
        self.assertIsNone(feed.thread)
        self.assertTrue(bus.closed and bus.asked)
        self.assertEqual((feed.known, feed.answer), ({}, {}))


class Covers(Base):
    def test_only_local_files(self):
        for url in (
            "https://example.com/a.png", "http://localhost/a", "data:image/png;base64,AAAA", "", "/etc/passwd",
            "file://server/a.png", "file:relative", "file:///a%00b", "file:///a?x", "ftp://x/y", "file:///%ff", "file://[",
        ):
            self.assertIsNone(playing.local(url), url)
        self.assertEqual(playing.local("file:///tmp/a%20b.png"), Path("/tmp/a b.png"))

    def test_covers_are_bounded(self):
        covers = playing.Covers()
        file = self.root / "wide.png"
        Image.new("RGB", (3000, 1000), "red").save(file)
        cover = covers.get(file.as_uri())
        self.assertEqual(cover.image.size, (320, 320), "Square, and no larger than the decoder allows")
        self.assertIs(covers.get(file.as_uri()), cover)
        for i in range(5):
            Image.new("RGB", (40, 40), (i, 0, 0)).save(self.root / f"{i}.png")
            covers.get((self.root / f"{i}.png").as_uri())
        self.assertEqual(len(covers.kept), playing.COVERS)

    def test_malformed(self):
        covers = playing.Covers()
        good = self.root / "good.png"
        Image.effect_noise((300, 300), 90).save(good)
        data = good.read_bytes()
        bad = self.root / "bad.png"
        for content in (b"", b"not a picture", data[:200], b"\x89PNG\r\n\x1a\n" + b"\xff" * 500):
            bad.write_bytes(content)
            self.assertIsNone(covers.get(bad.as_uri()))
        with patch.object(playing, "decode") as decode:
            covers.get(bad.as_uri())
            decode.assert_not_called()
        os.mkfifo(self.root / "pipe")
        for name in ("pipe", "gone.png", ""):
            self.assertIsNone(covers.get((self.root / name).as_uri()))

    def test_moving_picture_gives_one_frame(self):
        file = self.root / "a.gif"
        frames = [Image.new("RGB", (64, 64), c) for c in ("red", "blue")]
        frames[0].save(file, save_all=True, append_images=frames[1:], duration=1000)
        began = time.monotonic()
        self.assertGreater(playing.decode(file).getpixel((5, 5))[0], 200)
        self.assertLess(time.monotonic() - began, playing.COVER_SECONDS)


def widget(**more):
    return dict(
        source="playing", label="NOW PLAYING", x=0, y=0, width=600, height=228, accent="#53ead6",
        opacity=1, background_opacity=1, style={"kind": "playing"},
    ) | more


class Widget(Base):
    def test_layout(self):
        doc = dict(version=1, rotation=90, background="#000000", widgets=[widget(player="vlc")])
        theme.validate(doc)
        self.assertNotIn("player", portable.shared(doc)["widgets"][0])
        for bad in ("a b", "", "x" * 65, 5, "../x"):
            with self.assertRaises(ValueError):
                theme.validate(doc | {"widgets": [widget(player=bad)]})
        with self.assertRaises(ValueError):
            theme.validate(doc | {"widgets": [widget(source="cpu", style={}, player="vlc")]})

    def test_every_shape_draws(self):
        cover = playing.Cover((1,), Image.new("RGB", (50, 50), "red"))
        tracks = (
            None, playing.NOTHING, playing.MISSING, playing.Track("T" * 200, "A" * 200, "B" * 200, "Paused", 5, 10, cover),
            playing.Track("T", status="Playing", position=360000),
        )
        for size in ((64, 64), (1920, 64), (64, 480), (300, 456), (1920, 480)):
            for track in tracks:
                for flag in (True, False):
                    style = {"kind": "playing", "show_graphic": flag, "show_value": flag, "padding": 96, "text_opacity": 40}
                    w = widget(width=size[0], height=size[1], style=style)
                    self.assertEqual(render.tile(w, {"playing": {"": track}}).size, size)

    def test_private_unless_allowed(self):
        for source in ("playing", "levels"):
            self.assertTrue(privacy.private({"source": source}, False))
            self.assertFalse(privacy.private({"source": source}, True))
            self.assertTrue(privacy.private({"source": source, "private": True}, True))

    def test_panel_asks_only_while_showing(self):
        file = self.root / "a.yaml"
        doc = dict(version=1, rotation=90, background="#000000", widgets=[widget()])
        theme.write(file, doc)
        sensors = render.Sensors(basic=True)
        bus = Bus(one=said(position=5))
        sensors.playing = self.feed(bus)
        self.step(sensors.playing)
        page = runtime.Page(file, theme.read(file))
        self.addCleanup(page.close)
        first = page.frame(sensors, 1).copy()
        self.assertIsNone(page.frame(sensors, 1.5))
        self.assertIsNone(page.frame(sensors, 2), "Same second, same picture")
        self.now += 1
        self.assertNotEqual(page.frame(sensors, 3).tobytes(), first.tobytes())
        hidden = runtime.Page(file, privacy.view(doc, privacy.DEFAULTS | {"now": True}))
        self.addCleanup(hidden.close)
        with patch.object(sensors.playing, "read") as read:
            hidden.frame(sensors, 1)
            read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
