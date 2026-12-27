import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import context, control, outlook, profile, runtime, service, theme, ui
from scry88.qt import C, W

DAYS = list(profile.DAYS)


def plan(**extra):
    return profile.Timetable(dict(version=1, pages=[dict(layout="home.yaml", seconds=60)], brightness=70) | extra)


def between(name, start, end, days=DAYS):
    return dict(layout=name + ".yaml", stay=5, **{"while": dict(when="between", start=start, end=end, days=list(days))})


class Zone(unittest.TestCase):
    def zone(self, name):
        old = os.environ.get("TZ")
        self.addCleanup(lambda: (os.environ.pop("TZ", None) if old is None else os.environ.update(TZ=old), time.tzset()))
        os.environ["TZ"] = name
        time.tzset()

    def told(self, plan, start, ceiling=100):
        return [(f"{s.start:%H:%M}", f"{s.end:%H:%M}", s.page[:-5], s.reason, s.level) for s in outlook.day(plan, start.astimezone(), ceiling)]


class Timeline(Zone):
    def test_past_midnight(self):
        self.zone("UTC")
        p = plan(
            schedule=[dict(layout="night.yaml", days=["Fri"], start="22:00", end="06:00")],
            power=[dict(level=20, days=DAYS, start="23:00", end="01:00"), dict(level=0, days=DAYS, start="01:00", end="07:00")],
        )
        self.assertEqual(self.told(p, datetime(2026, 12, 25, 20)), [
            ("20:00", "22:00", "", "", 70), ("22:00", "23:00", "night", "schedule", 70), ("23:00", "01:00", "night", "schedule", 20),
            ("01:00", "06:00", "night", "schedule", 0), ("06:00", "07:00", "", "", 0), ("07:00", "20:00", "", "", 70),
        ])
        self.assertIn(("20:00", "22:00", "", "", 50), self.told(p, datetime(2026, 12, 25, 20), 50))

    def test_the_week_wraps(self):
        self.zone("UTC")
        p = plan(schedule=[dict(layout="late.yaml", days=["Sun"], start="23:00", end="02:00")])
        self.assertEqual([x[:3] for x in self.told(p, datetime(2026, 12, 27, 12))], [("12:00", "23:00", ""), ("23:00", "02:00", "late"), ("02:00", "12:00", "")])

    def test_first_rule_wins_over_set_times(self):
        self.zone("UTC")
        p = plan(
            schedule=[dict(layout="set.yaml", days=DAYS, start="08:00", end="20:00")],
            switch=[
                dict(layout="music.yaml", stay=5, **{"while": dict(when="playing")}),
                between("first", "10:00", "12:00"), between("second", "09:00", "11:00"),
            ],
        )
        self.assertEqual([x[:4] for x in self.told(p, datetime(2026, 12, 26, 7))], [
            ("07:00", "08:00", "", ""), ("08:00", "09:00", "set", "schedule"), ("09:00", "10:00", "second", "rule"),
            ("10:00", "12:00", "first", "rule"), ("12:00", "20:00", "set", "schedule"), ("20:00", "07:00", "", ""),
        ])
        self.assertEqual(outlook.maybe(p), [("music.yaml", "music or video is playing")])

    def test_clock_changes(self):
        self.zone("Europe/Berlin")
        p = plan(schedule=[dict(layout="x.yaml", days=DAYS, start="02:00", end="03:00")])
        # The hour from 2 to 3 does not exist on this day, and comes twice on the other.
        self.assertEqual([x[:3] for x in self.told(p, datetime(2026, 3, 29, 0))], [("00:00", "01:00", "")])
        slots = outlook.day(p, datetime(2026, 10, 25, 0).astimezone())
        self.assertEqual([(s.page, (s.end - s.start).total_seconds() / 3600) for s in slots], [("", 2), ("x.yaml", 2), ("", 20)])

    def test_same_as_the_panel(self):
        self.zone("Europe/Berlin")
        p = plan(schedule=[dict(layout="a.yaml", days=DAYS[:5], start="22:30", end="05:15")], power=[dict(level=0, days=DAYS, start="23:45", end="06:10")])
        for slot in outlook.day(p, datetime(2026, 12, 24, 12).astimezone()):
            wall = slot.start.replace(tzinfo=None)
            self.assertEqual(slot.level, p.level(wall))
            at = wall.weekday() * 1440 + wall.hour * 60 + wall.minute
            self.assertEqual(slot.page, next((n for a, b, n in p.spans if a <= at < b), ""))

    def test_overlaps_are_refused(self):
        row = dict(layout="a.yaml", days=["Mon"], start="10:00", end="12:00")
        with self.assertRaises(ValueError):
            plan(schedule=[row, row | dict(start="11:00", end="13:00")])


class Window(Zone):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def test_window(self):
        self.zone("UTC")
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(root) for k in ("CONFIG", "STATE", "DATA")}))
        p = plan(power=[dict(level=0, days=DAYS, start="23:00", end="07:00")], switch=[dict(layout="g.yaml", stay=5, **{"while": dict(when="playing")})])
        box = outlook.Outlook(None, p, datetime(2026, 12, 26, 12, tzinfo=timezone.utc))
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.list.count(), 3)
        self.assertIn("Rotation, 70% brightness", box.said.text())
        box.slider.setValue(12 * 60)
        self.assertIn(" 00:00: Screen off", box.said.text())
        box.list.setCurrentRow(2)
        self.assertIn("07:00: Rotation", box.said.text())
        self.assertIn("g while music or video is playing", box.note.text())
        box.date.setDateTime(C.QDateTime(datetime(2026, 12, 26, 23, 30)))
        self.assertIn("Screen off", box.list.item(0).text())
        box.resize(600, 500)
        box.grab()


class Trying(unittest.TestCase):
    def test_messages(self):
        self.assertEqual([control.preview(f"preview {n}".encode()) for n in (15, 30, 60)], [15, 30, 60])
        for bad in (b"preview", b"preview 0", b"preview 999", b"preview 15 ", b"preview -15", b"preview 15 /etc/passwd"):
            self.assertIsNone(control.preview(bad))

    def play(self, events, frames, **extra):
        """What the panel shows each second, with the editor gone after its message."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "run").mkdir(mode=0o700)
        env = {f"XDG_{k}_HOME": str(root / k) for k in ("CONFIG", "STATE", "DATA")}
        self.enterContext(patch.dict(os.environ, env, XDG_RUNTIME_DIR=str(root / "run")))
        doc = json.loads(json.dumps(theme.read("examples/landscape.yaml")))
        for name in ("home", "night"):
            theme.write(root / f"{name}.yaml", doc)
        path = root / "a.scryprofile"
        theme.write_yaml(path, dict(version=1, pages=[dict(layout="home.yaml", seconds=60)], brightness=70) | extra)
        draft = service.draft()
        theme.write(draft, doc)
        clock, seen, wall = [0.0], [], [datetime(2026, 12, 25, 21)]

        class Channel:
            override, reload, request, measure, dismiss, show, preview = None, False, "", False, False, None, None

            def poll(self):
                pass

            def status(self, record):
                service.check(dict(record))
                seen.append((clock[0], "off" if record["state"] == "sleeping" else record["page"].removesuffix(".yaml")))

            def beat(self):
                pass

        channel = Channel()

        def sleep(seconds):
            clock[0] += 1
            for event in events.get(clock[0], ()):
                if callable(event):
                    event(draft, wall, channel)
                elif event.startswith("preview"):
                    channel.preview = control.preview(event.encode())
                else:
                    channel.show = control.choice(event.encode())

        class Sensors:
            names = {}

            def __init__(self, basic=False, graphics=True):
                pass

            def prepare(self, needs):
                pass

            def sample(self, wanted):
                return {}

            def discover(self):
                pass

        with (
            patch.object(runtime.render, "Sensors", Sensors),
            patch.object(runtime.time, "sleep", sleep),
            patch.object(runtime.time, "monotonic", lambda: clock[0]),
            patch.object(runtime, "datetime", MagicMock(now=lambda: wall[0])),
            patch.object(context.Inputs, "need"),
        ):
            runtime.run(path, frames=frames, controls=channel, power=MagicMock(resumed=False, sleeping=False, poll=lambda: False))
        story = []
        for t, page in seen:
            if page and (not story or story[-1][1] != page):
                story.append((t, page))
        return story

    def test_returns_by_itself(self):
        story = self.play({10: ["preview 15"]}, 60)
        self.assertEqual([p for _, p in story], ["home", "Preview", "home"])
        self.assertAlmostEqual(story[2][0] - story[1][0], 15, delta=2)

    def test_returns_to_what_applies_then(self):
        def later(draft, wall, channel):
            wall[0] = datetime(2026, 12, 25, 22)

        story = self.play({10: ["preview 30"], 20: [later]}, 60, schedule=[dict(layout="night.yaml", days=["Fri"], start="22:00", end="23:00")])
        self.assertEqual([p for _, p in story], ["home", "Preview", "night"])

    def test_cancelled_early(self):
        story = self.play({10: ["preview 60"], 15: ["show auto"]}, 40)
        self.assertEqual([p for _, p in story], ["home", "Preview", "home"])
        self.assertLess(story[2][0], 18)

    def test_again_with_a_changed_design(self):
        story = self.play({10: ["preview 15"], 20: ["preview 15"]}, 60)
        self.assertEqual([p for _, p in story], ["home", "Preview", "home"])
        self.assertAlmostEqual(story[2][0] - story[1][0], 25, delta=2)

    def test_never_turns_the_screen_on(self):
        story = self.play({10: ["preview 15"]}, 60, power=[dict(level=0, days=["Fri"], start="20:00", end="23:00")])
        self.assertNotIn("Preview", [p for _, p in story])

    def test_bad_design_is_refused(self):
        def damage(draft, wall, channel):
            draft.write_text("!!python/object:os.system x")

        def link(draft, wall, channel):
            other = draft.with_name("other.yaml")
            draft.rename(other)
            draft.symlink_to(other)

        for act in (damage, link):
            story = self.play({5: [act], 10: ["preview 15"]}, 40)
            self.assertEqual([p for _, p in story], ["home"])


if __name__ == "__main__":
    unittest.main()
