import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from scry88 import alerts, clips, conditions, context, control, media, portable, profile, runtime, safety, service, theme

HOT = dict(when="above", source="gpu0.load", at=50, clear=30)
GAME = dict(when="running", app="game")
MUSIC = dict(when="playing")
NIGHT = dict(when="between", start="23:00", end="07:00", days=["Fri"])


def feed(s, values, start=0):
    return [s.feed(v, t) for t, v in enumerate(values, start)]


class Conditions(unittest.TestCase):
    def test_validation(self):
        good = [HOT, GAME, MUSIC, NIGHT, dict(when="idle", minutes=5), dict(when="locked", invert=True),
                dict(when="missing", source="gpu0.load"), dict(when="alert"), dict(HOT, when="below", clear=60)]
        for c in good:
            conditions.validate(c)
            self.assertTrue(context.words(c))
            self.assertNotEqual(context.words(c), context.words({**c, "invert": not c.get("invert", False)}))
        bad = [None, {}, dict(when="x"), dict(MUSIC, app="a"), dict(MUSIC, invert=False), dict(GAME, app="a/b"),
               dict(HOT, source="time"), dict(HOT, clear=60), dict(HOT, at=True), dict(NIGHT, end="23:00"),
               dict(NIGHT, days=[]), dict(NIGHT, start="24:00"), dict(when="idle", minutes=0), dict(GAME, command="x")]
        for c in bad:
            with self.assertRaises(ValueError, msg=str(c)):
                conditions.validate(c)

    def test_overnight(self):
        # December 25, 2026 is a Friday.
        for day, hour, wanted in ((25, 22, False), (25, 23, True), (26, 6, True), (26, 7, False), (26, 23, False), (25, 3, False)):
            self.assertIs(conditions.inside(NIGHT, datetime(2026, 12, day, hour)), wanted, (day, hour))

    def test_layout_and_older_fields(self):
        doc = theme.read("examples/landscape.yaml")
        doc["widgets"][0]["visible"] = NIGHT
        with tempfile.TemporaryDirectory() as tmp:
            theme.write(Path(tmp) / "a.yaml", doc)
            self.assertEqual(theme.read(Path(tmp) / "a.yaml"), doc)
        doc["widgets"][0]["visible"] = {"when": "shell"}
        with self.assertRaises(ValueError):
            theme.validate(doc)


class Sharing(unittest.TestCase):
    def test_shared_copy_names_no_app_and_is_silent(self):
        doc = theme.read("examples/landscape.yaml")
        a, b = doc["widgets"][:2]
        a["visible"], b["visible"] = GAME, HOT
        a.setdefault("style", {})["sound"] = True
        copy = portable.shared(doc)
        self.assertNotIn("visible", copy["widgets"][0])
        self.assertNotIn("sound", copy["widgets"][0]["style"])
        self.assertEqual(copy["widgets"][1]["visible"], HOT)
        self.assertEqual(a["visible"], GAME, "The user's own dashboard stays as it is")
        with tempfile.TemporaryDirectory() as tmp:
            portable.export(Path(tmp) / "a.scrytheme", doc)
            self.assertNotIn(b"app: game", (Path(tmp) / "a.scrytheme").read_bytes())


class Switches(unittest.TestCase):
    def test_at_once_then_steady(self):
        s = context.Switch(MUSIC, **context.WIDGET)
        self.assertEqual(feed(s, [None, None, True, False, False, False, False]),
                         [False, False, True, True, True, False, False])

    def test_limits_need_recovery(self):
        s = context.Switch(HOT, 0, 1)
        self.assertEqual(feed(s, [40, 51, 40, 31, 30, 40]), [False, True, True, True, False, False])

    def test_invert_and_unknown(self):
        s = context.Switch(dict(MUSIC, invert=True), 0, 1)
        self.assertEqual(feed(s, [None, False, True, True, False]), [True, True, False, False, True])
        self.assertTrue(s.known)

    def test_lost_answer_ends(self):
        s = context.Switch(MUSIC, 0, 1)
        self.assertTrue(all(feed(s, [True] + [None] * alerts.LOST)))
        self.assertFalse(s.feed(None, alerts.LOST + 1))


class Choosing(unittest.TestCase):
    def test_first_match_wins_with_dwell(self):
        rules = [dict(layout="game.yaml", stay=30, **{"while": GAME}), dict(layout="music.yaml", stay=5, **{"while": MUSIC})]
        context.validate(rules)
        c = context.Chooser(rules)
        state = dict(running=False, playing=False)
        inputs = MagicMock(read=lambda cond, values, now: state[cond["when"]])

        def at(t):
            c.step(inputs, {}, t)
            return c.choice() and c.choice()["layout"]

        self.assertIsNone(at(0))
        state["playing"] = True
        self.assertEqual([at(t) for t in (1, 2, 3, 4)], [None, None, None, "music.yaml"])
        state["running"] = True
        self.assertEqual([at(t) for t in (5, 8)], ["music.yaml", "game.yaml"])
        state["running"] = False
        self.assertEqual([at(t) for t in (9, 37, 38)], ["game.yaml", "game.yaml", "music.yaml"])
        # A reload keeps the state of rules that did not change.
        c = context.Chooser(rules[1:], c)
        self.assertEqual(at(39), "music.yaml")

    def test_unknown_never_wins(self):
        c = context.Chooser([dict(layout="a.yaml", stay=5, **{"while": dict(MUSIC, invert=True)})])
        c.step(MagicMock(read=lambda *_: None), {}, 0)
        self.assertIsNone(c.choice())

    def test_messages(self):
        self.assertEqual(control.choice(b"show 3 90"), (3, 90))
        self.assertEqual(control.choice(b"show auto"), ())
        for bad in (b"show", b"show 3", b"show 3 0", b"show 3 2000", b"show -1 5", b"show 300 5", b"show ../a 5", b"auto"):
            self.assertIsNone(control.choice(bad))


class Desktop(unittest.TestCase):
    def test_asks_only_when_needed(self):
        inputs = context.Inputs()
        with patch.object(context, "Desktop") as made:
            made.side_effect = lambda kinds: MagicMock(kinds=frozenset(kinds))
            inputs.need([HOT, GAME, NIGHT])
            made.assert_not_called()
            inputs.need([MUSIC])
            first = inputs.desktop
            inputs.need([MUSIC, GAME])
            self.assertIs(inputs.desktop, first)
            inputs.need([])
            first.close.assert_called_once()
            self.assertIsNone(inputs.desktop)

    def test_no_bus_is_unknown_and_lock_is_careful(self):
        with patch.object(context.lock, "connect", side_effect=ImportError):
            d = context.Desktop({"playing", "idle"})
            self.addCleanup(d.close)
            for _ in range(100):
                if d.answers:
                    break
                d.ended.wait(0.01)
            self.assertEqual(d.answers, {"playing": None, "idle": None})
        d.answers = {"locked": False, "playing": True}
        d.asked = context.time.monotonic() - context.STALE - 1
        self.assertIsNone(d.get("playing"))
        self.assertTrue(d.get("locked"), "It answered before and is silent now")


class Pages(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        keys = ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR")
        env = patch.dict(os.environ, {k: folder.name for k in keys})
        env.start()
        self.addCleanup(env.stop)
        tool = patch("scry88.sensors.NVIDIA", self.root / "none")
        tool.start()
        self.addCleanup(tool.stop)

    def page(self, visible, **kw):
        doc = theme.read("examples/landscape.yaml")
        del doc["widgets"][2:]
        doc["widgets"][0].update(source="memory", **kw)
        doc["widgets"][1].update(source="cpu", visible=visible)
        theme.write(self.root / "a.yaml", doc)
        return runtime.Page(self.root / "a.yaml", doc)

    def test_hidden_widget_is_not_drawn_or_read(self):
        page = self.page(MUSIC)
        page.inputs = MagicMock(read=lambda *_: playing[0])
        asked = []
        sensor = MagicMock()
        sensor.sample.side_effect = lambda wanted: asked.append(set(wanted)) or {k: 5 for k in wanted}
        playing = [False]
        without = page.frame(sensor, 0).copy()
        self.assertEqual(asked, [{"memory"}])
        self.assertIsNone(page.frame(sensor, 1))
        playing[0] = True
        shown = page.frame(sensor, 2).copy()
        self.assertNotEqual(shown.tobytes(), without.tobytes())
        self.assertEqual(asked[-1], {"cpu"}, "Read at once, not a second later")
        playing[0] = False
        for t in (3, 4):
            self.assertIsNone(page.frame(sensor, t))
        self.assertEqual(page.frame(sensor, 5).tobytes(), without.tobytes())
        self.assertIn("cpu", page.needs)

    def test_manual_hiding_stays(self):
        page = self.page(dict(MUSIC, invert=True), hidden=True, locked=True)
        page.inputs = MagicMock(read=lambda *_: False)
        page.frame(MagicMock(sample=lambda wanted: {}), 0)
        self.assertEqual([w["source"] for w in page.visible], ["cpu"])
        self.assertTrue(page.doc["widgets"][0]["locked"])

    def test_video_stops_while_hidden(self):
        doc = theme.read("examples/landscape.yaml")
        key = "a" * 32
        doc["widgets"] = [dict(doc["widgets"][0], source="photo", clip=key, style={"kind": "photo"}, visible=MUSIC)]
        opened = []

        def player(path, box=None, volume=0):
            opened.append(MagicMock(animated=True, error="", frame=Image.new("RGB", (64, 64)), updated=1e12))
            return opened[-1]

        with patch.object(clips, "load", return_value={key: "/a.png"}), patch.object(clips, "player", player):
            page = self.open(doc)
            on = [False]
            page.inputs = MagicMock(read=lambda *_: on[0])
            sensor = MagicMock(sample=lambda wanted: {})
            page.frame(sensor, 0)
            self.assertEqual(opened, [])
            self.assertEqual(page.interval, 1)
            on[0] = True
            page.frame(sensor, 1)
            self.assertEqual(len(opened), 1)
            self.assertLess(page.interval, 1)
            on[0] = False
            page.frame(sensor, 5)
            opened[0].close.assert_called_once()
            self.assertEqual(page.interval, 1)

    def open(self, doc):
        with patch.object(media, "load_binding", return_value=(None, media.Crop())):
            return runtime.Page(self.root / "x.yaml", doc)

    def schedule(self, **extra):
        doc = theme.read("examples/landscape.yaml")
        for name in ("home", "night", "music", "game", "trouble"):
            theme.write(self.root / f"{name}.yaml", doc)
        plan = dict(version=1, pages=[dict(layout="home.yaml", seconds=60)], brightness=70) | extra
        path = self.root / "a.scryprofile"
        theme.write_yaml(path, plan)
        return path

    def test_every_dashboard_counts(self):
        path = self.schedule(switch=[dict(layout="music.yaml", stay=5, **{"while": MUSIC})])
        self.assertEqual(profile.layouts(profile.read(path)), ["home.yaml", "music.yaml"])
        self.assertIn("music.yaml", profile.Playlist(path).docs)
        self.assertIn("music.yaml", safety.capture(path))
        for bad in (dict(layout="../x.yaml"), dict(stay=1), dict(extra=1)):
            rule = dict(layout="music.yaml", stay=5, **{"while": MUSIC}) | bad
            with self.assertRaises(ValueError):
                profile.validate(dict(version=1, pages=[dict(layout="a.yaml", seconds=1)], switch=[rule]))

    def test_sequence_with_a_fake_day(self):
        """Music, a game, a critical warning, a chosen dashboard, then the screen off."""
        def rule(name, c):
            return dict(layout=name + ".yaml", stay=5, **{"while": c})

        path = self.schedule(
            schedule=[dict(layout="night.yaml", days=["Fri"], start="20:00", end="23:00")],
            switch=[rule("trouble", dict(when="alert")), rule("game", GAME), rule("music", MUSIC)],
            alerts=[dict(name="Hot", when="above", level="critical", source="gpu0.load", at=90, clear=80,
                         after=0, show=1, pause=600, hold=False)],
        )
        clock, now = [0.0], dict(playing=False, running=False, load=10, blank=False)
        seen, sent = [], []
        events = {
            10: dict(playing=True), 20: dict(running=True), 30: dict(load=95), 40: dict(load=10),
            50: "show 0 1", 120: dict(running=False), 130: dict(blank=True), 140: dict(playing=False), 150: dict(blank=False),
        }

        class Channel:
            override, reload, request, measure, dismiss, show, preview = None, False, "", False, False, None, None

            def poll(self):
                pass

            def status(self, record):
                sent.append(service.check(dict(record)))
                seen.append((clock[0], record["state"], record["page"][:-5], record["reason"]))

            def beat(self):
                pass

        channel = Channel()

        def sleep(seconds):
            clock[0] += 1
            event = events.pop(clock[0], None)
            if isinstance(event, str):
                channel.show = control.choice(event.encode())
            elif event:
                now.update(event)

        class Sensors:
            names = {}

            def __init__(self, basic=False, graphics=True):
                pass

            def prepare(self, needs):
                pass

            def sample(self, wanted):
                return {"gpu0.load": now["load"]}

            def discover(self):
                pass

        power = MagicMock(resumed=False, sleeping=False, poll=lambda: now["blank"])
        with (
            patch.object(runtime.render, "Sensors", Sensors),
            patch.object(runtime.time, "sleep", sleep),
            patch.object(runtime.time, "monotonic", lambda: clock[0]),
            patch.object(runtime, "datetime", MagicMock(now=lambda: datetime(2026, 12, 25, 21))),
            patch.object(context.Inputs, "need"),
            patch.object(context.Inputs, "app", lambda self, name, t: now["running"]),
            patch.object(context.Inputs, "read", lambda self, c, v, t: self.alert if c["when"] == "alert" else now[c["when"]]),
        ):
            runtime.run(path, frames=170, controls=channel, power=power)
        story = []
        for _, state, page, reason in seen:
            step = "off" if state == "sleeping" else f"{page} {reason}"
            if state != "starting" and (not story or story[-1] != step):
                story.append(step)
        self.assertEqual(story, [
            "night schedule", "music rule", "game rule", "trouble rule", "game rule",
            "home manual", "game rule", "music rule", "off", "night schedule",
        ])
        # Nothing the rules did while the screen was off turned it on again.
        off = [t for t, state, *_ in seen if state == "sleeping"]
        self.assertFalse([t for t, state, *_ in seen if state == "showing" and off[0] < t < 150])
        self.assertIn("music or video is playing", [r["why"] for r in sent])


if __name__ == "__main__":
    unittest.main()
