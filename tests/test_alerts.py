import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scry88 import alerts, profile, runtime, service, theme


def rule(when="above", **kw):
    r = dict(name="Hot", when=when, level="warning", after=10, show=5, pause=60, hold=False)
    if when in ("above", "below"):
        r |= dict(source="gpu0.temperature", at=85, clear=80)
    if when == "below":
        r |= dict(at=10, clear=15)
    if when == "missing":
        r |= dict(source="gpu0.temperature")
    if when == "closed":
        r |= dict(app="game")
    return r | kw


def play(watch, values, start=0):
    """One value a second. Return the events with their times."""
    events = []
    for t, v in enumerate(values, start):
        if event := watch.step(v, t):
            events.append((t, event))
    return events


class Rules(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_wavering_triggers_once(self):
        # Around the trigger, but never back to the recovery threshold.
        w = alerts.Watch(rule())
        self.assertEqual(play(w, [86] * 11 + [84, 86, 81, 90] * 20), [(10, "began")])
        self.assertEqual(play(w, [80], 91), [(91, "cleared")])

    def test_needs_the_whole_time(self):
        w = alerts.Watch(rule())
        self.assertEqual(play(w, ([90] * 9 + [85]) * 10), [])

    def test_pause_and_minimum_time(self):
        w = alerts.Watch(rule(after=0))
        # Cleared at once, but shown for at least five seconds. Then quiet for sixty.
        events = play(w, [90] + [70] * 6 + [90] * 80)
        self.assertEqual(events, [(0, "began"), (5, "cleared"), (65, "began")])

    def test_below(self):
        w = alerts.Watch(rule("below", after=2, show=1))
        self.assertEqual(play(w, [12, 9, 9, 9, 12, 14, 15]), [(3, "began"), (6, "cleared")])

    def test_missing_values_never_trigger_or_clear(self):
        w = alerts.Watch(rule())
        self.assertEqual(play(w, [None] * 50), [])
        # A gap starts the waiting time again.
        self.assertEqual(play(w, [90] * 9 + [None] + [90] * 9, 50), [])
        w = alerts.Watch(rule(after=0))
        events = play(w, [90] + [None] * 20 + [90] + [None] * 40)
        self.assertEqual(events, [(0, "began"), (22 + alerts.LOST, "no reading")])

    def test_missing_sensor(self):
        w = alerts.Watch(rule("missing"))
        self.assertEqual(play(w, [0] * 5 + [None] * 20 + [0]), [(15, "began"), (25, "cleared")])

    def test_offline_and_unknown(self):
        w = alerts.Watch(rule("offline", after=3))
        self.assertEqual(play(w, [None] * 20 + [False] * 10 + [True]), [(23, "began"), (30, "cleared")])

    def test_closed_app_is_one_event(self):
        w = alerts.Watch(rule("closed", after=2, pause=0))
        self.assertEqual(play(w, [False] * 30), [], "Never seen running")
        self.assertEqual(play(w, [True] + [False] * 60, 30), [(33, "began"), (38, "cleared")])
        self.assertEqual(play(w, [True, True, False, False, False], 100), [(104, "began")])
        w = alerts.Watch(rule("closed", after=5))
        self.assertEqual(play(w, [True, False, False, True, True] * 5), [], "Only restarting")

    def test_dismissing(self):
        board = alerts.Board([rule(after=0)])
        values = {"gpu0.temperature": "90°C"}
        board.step(values, 0)
        self.assertEqual(board.banner(values), ("warning", "Hot", "Now 90°C", 0))
        board.dismiss()
        for t in range(1, 30):
            board.step(values, t)
            self.assertIsNone(board.banner(values))
        self.assertEqual(values, {"gpu0.temperature": "90°C"}, "The reading stays as it is")
        self.assertEqual(board.watches[0].value, 90)
        self.assertTrue(board.summary()[0]["dismissed"])
        board.step({"gpu0.temperature": "70°C"}, 30)
        self.assertEqual(board.summary(), [])

    def test_hold_waits_for_you(self):
        w = alerts.Watch(rule(after=0, hold=True))
        self.assertEqual(play(w, [90] + [20] * 100), [(0, "began")])
        w.dismissed = True
        self.assertEqual(play(w, [20], 101), [(101, "dismissed")])

    def test_fahrenheit_readings(self):
        board = alerts.Board([rule(after=0)])
        board.step({"gpu0.temperature": "180°F"}, 0)
        self.assertEqual(board.active(), [])
        board.step({"gpu0.temperature": "190°F"}, 1)
        self.assertEqual(len(board.active()), 1)

    def test_a_long_pause_starts_waiting_again(self):
        board = alerts.Board([rule()])
        hot = {"gpu0.temperature": 90}
        for t in (0, 1, 2, 100, 101):
            board.step(hot, t)
        self.assertEqual(board.active(), [])

    def test_order_and_reload(self):
        rules = [rule(name="A", after=0), rule(name="B", after=0, level="critical"), rule(name="C", after=0, level="info")]
        board = alerts.Board(rules)
        hot = {"gpu0.temperature": 90}
        board.step(hot, 0)
        self.assertEqual([w.rule["name"] for w in board.active()], ["B", "A", "C"])
        self.assertEqual(board.banner(hot)[3], 2)
        board.dismiss()
        again = alerts.Board([dict(r) for r in rules[:2]], None, board)
        again.step(hot, 1)
        self.assertIsNone(again.banner(hot), "A reload does not bring back a dismissed alert")
        self.assertEqual(len(again.active()), 2)

    def test_validation(self):
        for good in (*map(rule, alerts.WHEN), rule(at=85.5)):
            alerts.validate([good])
        bad = [
            rule(clear=90), rule("below", clear=5), rule(name=""), rule(name="x" * 41), rule(name="a\nb"),
            rule(level="loud"), rule(after=-1), rule(after=True), rule(show=0), rule(pause=1e9), rule(hold=1),
            rule(source="time"), rule(source="terminal"), rule(source="../x"), rule(at=float("nan"), clear=0),
            rule("missing", after=0), rule("closed", app="/bin/sh"), rule(command="ls"), rule("crashed"), "x",
        ]
        for r in bad:
            with self.assertRaises(ValueError, msg=str(r)):
                alerts.validate([r])
        with self.assertRaises(ValueError):
            alerts.validate([rule()] * 17)

    def test_preview_runs_every_kind(self):
        for kind in alerts.WHEN:
            for hold in (False, True):
                rows = alerts.simulate(rule(kind, hold=hold, pause=0 if kind == "closed" else 60))
                shown = [on for _, _, on in rows]
                self.assertTrue(any(shown), kind)
                self.assertFalse(shown[0])
                if not hold:
                    self.assertFalse(shown[-1], kind)

    def test_inputs(self):
        self.assertIn(alerts.online(), (True, False, None))
        with open("/proc/self/comm") as f:
            self.assertIn(f.read().strip(), alerts.programs(own=True))
        # At most 15 characters, and different when several test runs overlap.
        name = f"s8 ({os.getpid() % 10**7}) a"
        copy = self.root / name
        shutil.copy(sys.executable, copy)
        child = subprocess.Popen([copy, "-c", "input()"], stdin=subprocess.PIPE, env={"PYTHONHOME": sys.base_prefix})
        self.assertIn(name, alerts.programs())
        child.stdin.close()
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        self.assertNotIn(name, alerts.programs(), "Ended, but not collected yet")
        child.wait()
        with patch.object(alerts.Path, "read_text", side_effect=OSError):
            self.assertIsNone(alerts.online())
        board = alerts.Board([rule("closed", app="a-very-long-program-name")])
        with patch.object(alerts, "programs", return_value={"a-very-long-pro"}):
            self.assertTrue(board.read(board.watches[0].rule, {}, 0))


class Saved(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ, {k: folder.name for k in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR")})
        env.start()
        self.addCleanup(env.stop)

    def test_history_is_bounded_and_private(self):
        file = alerts.history_file()
        for _ in range(60):
            alerts.record(file, rule(), "began")
            alerts.record(file, rule(), "cleared")
        rows = alerts.history()
        self.assertEqual(len(rows), alerts.KEPT)
        self.assertTrue(all(r["how"] == "cleared" for r in rows))
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        alerts.record(file, rule(), "began")
        alerts.Board([rule()], file)
        self.assertEqual(alerts.history()[-1]["how"], "stopped")
        for junk in ("[1, {}]", "{", "[" * 5000, json.dumps([dict(rows[0], name="x" * 99)])):
            file.write_text(junk)
            self.assertEqual(alerts.history(), [])

    def plan(self, rules):
        doc = theme.read("examples/landscape.yaml")
        doc["widgets"] = []
        theme.write(self.root / "a.yaml", doc)
        plan = dict(version=1, pages=[dict(layout="a.yaml", seconds=60)], alerts=rules)
        theme.write_yaml(self.root / "a.scryprofile", plan)
        return self.root / "a.scryprofile"

    def test_round_trip_in_a_schedule(self):
        path = self.plan([rule(), rule("closed")])
        self.assertEqual(profile.read(path)["alerts"], [rule(), rule("closed")])

    def test_banner_reaches_the_picture_and_goes(self):
        """A page that never changes must still be drawn again for its banner."""
        path = self.plan([rule(source="memory", after=0, show=1)])
        out = self.root / "out.png"
        clock = [1000.0]
        load = [50, 90, 90, 40, 40]
        seen = []

        def sleep(_):
            with Image.open(out) as im:
                seen.append(im.convert("RGB").getpixel((60, 30)))
            clock[0] += 1

        class Sensors:
            names = {"memory": ""}

            def __init__(self, basic=False, graphics=True):
                pass

            def prepare(self, needs):
                pass

            def sample(self, wanted):
                assert "memory" in wanted
                return {"memory": load[len(seen)]}

        with (
            patch.object(runtime.render, "Sensors", Sensors),
            patch.object(runtime.time, "sleep", sleep),
            patch.object(runtime.time, "monotonic", lambda: clock[0]),
        ):
            runtime.run(path, frames=5, output=out)
        self.assertEqual(seen[0], seen[3])
        self.assertNotEqual(seen[0], seen[1])
        self.assertFalse(alerts.history_file().exists(), "The simulator keeps no history")

    def test_status_record(self):
        good = dict(state="showing", page="", detail="", problem="", scheduled=False, reloads=0, level=None)
        service.check(good | {"alerts": [dict(name="Hot", level="info", dismissed=False)]})
        for bad in ({}, [1], [dict(name="x" * 41, level="info", dismissed=False)], [dict(name="x", level="?", dismissed=False)]):
            with self.assertRaises(ValueError):
                service.check(good | {"alerts": bad})

    def test_banner_fits(self):
        long = ("critical", "W" * 40, "Now " + "9" * 60, 15)
        for size in ((1920, 480), (480, 1920)):
            im = alerts.draw(size, long)
            self.assertLessEqual(im.width + 24, size[0])
            # Nothing runs over the right edge inside the border.
            edge = im.crop((im.width - 20, 30, im.width - 8, im.height - 30)).convert("RGB")
            self.assertEqual(len(edge.getcolors()), 1)


if __name__ == "__main__":
    unittest.main()
