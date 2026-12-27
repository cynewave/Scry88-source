import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import clocks, conditions, extras, panels, privacy, reminding, render, sensors, styles, theme, tuner, ui, wizard
from scry88.designer import Editor
from scry88.qt import C, W


def widget(source, kind="auto", **more):
    return dict(source=source, label="", accent="#53ead6", x=0, y=0, width=400, height=200, opacity=1,
                background_opacity=0.9, style={"kind": kind}) | more


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root) for k in ("CONFIG", "STATE", "DATA")}))


class Clocks(Base):
    def test_sources(self):
        for good in ("zone.Europe.Berlin", "zone.America.Argentina.Ushuaia", "zone.UTC", "until.20270101T0000", "timer.4", "pomodoro"):
            self.assertTrue(clocks.known(good), good)
            theme.validate({"version": 1, "rotation": 90, "background": "#000000", "widgets": [widget(good)]})
        for bad in ("zone.Nowhere.City", "zone...etc", "zone.a/b", "until.20271301T0000", "timer.5", "stopwatch.0", None):
            self.assertFalse(clocks.known(bad), bad)
        self.assertEqual(clocks.source_for("America/New York"), "zone.America.New_York")
        self.assertEqual(clocks.source_for("../../etc/passwd"), "")
        for s in clocks.names():
            self.assertTrue(clocks.known(s), s)
            self.assertFalse(conditions.watchable(s))

    def test_world_clock_and_daylight_saving(self):
        data = {"timers": {}, "reminders": []}
        berlin = lambda *a: clocks.reading("zone.Europe.Berlin", data, datetime(*a, tzinfo=ZoneInfo("UTC")))
        self.assertEqual(berlin(2026, 3, 29, 0, 59), "01:59")
        self.assertEqual(berlin(2026, 3, 29, 1, 0), "03:00")
        self.assertEqual(berlin(2026, 10, 25, 0, 30), "02:30")
        self.assertEqual(berlin(2026, 10, 25, 1, 30), "02:30")

    def test_countdown_counts_the_lost_hour(self):
        old = os.environ.get("TZ")
        self.addCleanup(lambda: (os.environ.pop("TZ", None) if old is None else os.environ.update(TZ=old), time.tzset()))
        os.environ["TZ"] = "Europe/Berlin"
        time.tzset()
        data = {"timers": {}, "reminders": []}
        now = datetime(2026, 3, 29, 1, 0).astimezone()
        self.assertEqual(clocks.reading("until.20260329T0400", data, now), "2:00:00")
        self.assertEqual(clocks.reading("until.20260101T0000", data, now), "Time's up")
        self.assertEqual(clocks.reading("until.20270329T0100", data, now), "364d 23h 0m", "Summer time then, winter time now")

    def test_stopwatch(self):
        at = lambda s: datetime.fromtimestamp(s).astimezone()
        show = lambda s, source="stopwatch.1": clocks.reading(source, clocks.load(), at(s))
        self.assertEqual(show(1000), "00:00")
        clocks.control("stopwatch.1", "start", 1000)
        clocks.control("stopwatch.1", "start", 1050)
        self.assertEqual(show(1065), "01:05")
        clocks.control("stopwatch.1", "pause", 1070)
        # Restarted, or asleep, for a long time.
        self.assertEqual(show(90000), "01:10")
        clocks.control("stopwatch.1", "start", 90000)
        self.assertEqual(show(93600), "1:01:10")
        self.assertEqual(show(10), "01:10", "The computer's clock was set back")
        clocks.control("stopwatch.1", "reset", 93600)
        self.assertEqual(show(99999), "00:00")

    def test_timer_and_pomodoro(self):
        at = lambda source, s: clocks.reading(source, clocks.load(), datetime.fromtimestamp(s).astimezone())
        clocks.control("timer.1", {"length": 120})
        clocks.control("timer.1", "start", 1000)
        self.assertEqual([at("timer.1", s) for s in (1000, 1000.4, 1119.5, 1120, 9999)], ["02:00", "02:00", "00:01", "Time's up", "Time's up"])
        clocks.control("timer.1", "pause", 2000)
        clocks.control("timer.1", "start", 3000)
        self.assertEqual(at("timer.1", 3060), "01:00", "Starts over after it ended")
        clocks.control("pomodoro", "start", 0)
        self.assertEqual([at("pomodoro", s) for s in (0, 1499, 1500, 1799, 1800)], ["Focus 25:00", "Focus 00:01", "Break 05:00", "Break 00:01", "Focus 25:00"])

    def test_reminders(self):
        row = lambda text, at, days=(), date="": {"text": text, "at": at, "days": list(days), "date": date}
        data = {"timers": {}, "reminders": [
            row("later", "18:00", clocks.DAYS), row("now", "09:00", clocks.DAYS), row("friday", "08:00", ["Fri"]),
            row("once", "12:00", date="2026-12-30"), row("over", "12:00", date="2026-12-01"),
        ]}
        clocks.save(data)
        # A Saturday
        found = clocks.upcoming(data, datetime(2026, 12, 26, 9, 30))
        self.assertEqual([(t, due) for _, t, due in found], [("now", True), ("later", False), ("once", False), ("friday", False)])
        self.assertEqual(clocks.upcoming(data, datetime(2026, 12, 26, 10, 1))[0][1], "later")
        for bad in (row("", "09:00", ["Mon"]), row("x", "9:00", ["Mon"]), row("x", "09:00"), row("x", "09:00", ["Mon"], "2026-01-01"), row("x", "09:00", date="2026-02-30"), row("a\nb", "09:00", ["Mon"])):
            with self.assertRaises(ValueError):
                clocks.save({"timers": {}, "reminders": [bad]})
        for text in ("", "[]", "[" * 9000, '{"timers": {"timer.1": 1}, "reminders": []}'):
            clocks.path().write_text(text)
            self.assertEqual(clocks.load(), {"timers": {}, "reminders": []})

    def test_feed_follows_the_file(self):
        feed = clocks.Feed()
        self.assertEqual(feed.sample({"cpu"}), {})
        self.assertEqual(feed.sample({"timer.1"}), {"timer.1": "10:00"})
        clocks.control("timer.1", {"length": 60})
        self.assertEqual(feed.sample({"timer.1"}), {"timer.1": "01:00"})


class Hardware(Base):
    def make(self, folder, **files):
        folder.mkdir(parents=True)
        for k, v in files.items():
            (folder / k).write_text(f"{v}\n")
        return folder

    def test_battery(self):
        full = self.make(self.root / "BAT0", type="Battery", capacity=80, power_now=10_000_000, energy_now=40_000_000, energy_full=50_000_000, status="Discharging")
        self.make(self.root / "AC", type="Mains")
        with patch.object(extras, "SUPPLIES", self.root):
            self.assertEqual(list(extras.batteries()), ["BAT0"])
            box = extras.Extras()
            self.assertIn("battery.BAT0.left", box.names({}))
            got = box.sample({"battery.BAT0.charge", "battery.BAT0.power", "battery.BAT0.left", "battery.BAT9.left"}, {})
        self.assertEqual(got, {"battery.BAT0.charge": 80, "battery.BAT0.power": "10.0 W", "battery.BAT0.left": "4h 00m"})
        (full / "status").write_text("Charging")
        self.assertEqual(extras.battery(full, "left"), "1h 00m")
        (full / "power_now").write_text("0")
        self.assertIsNone(extras.battery(full, "left"))
        amps = self.make(self.root / "BAT1", type="Battery", current_now=1_000_000, voltage_now=12_000_000, charge_now=2_000_000, charge_full=3_000_000, status="Discharging")
        self.assertEqual((extras.battery(amps, "power"), extras.battery(amps, "left"), extras.battery(amps, "charge")), ("12.0 W", "2h 00m", None))

    def test_drive_health(self):
        drive = lambda bad, read=5: {"org.freedesktop.UDisks2.Drive.Ata": {"SmartUpdated": {"data": read}, "SmartFailing": {"data": bad}}}
        block = lambda d: {"org.freedesktop.UDisks2.Block": {"Drive": {"data": d}}}
        nvme = {"org.freedesktop.UDisks2.NVMe.Controller": {"SmartUpdated": {"data": 5}, "SmartCriticalWarning": {"data": ["spare"]}}}
        data = {"data": [{"/d/a": drive(False), "/d/b": drive(True), "/d/c": drive(False, 0), "/d/n": nvme,
                          "/b/sda": block("/d/a"), "/b/sdb": block("/d/b"), "/b/sdc": block("/d/c"), "/b/nvme0n1": block("/d/n")}]}
        self.assertEqual(extras.verdicts(data), {"sda": "Good", "sdb": "Failing", "nvme0n1": "Failing"})
        with patch.object(extras, "BUSCTL", Path("/nonexistent")):
            box = extras.Health()
            box.read()
            time.sleep(0.2)
            self.assertEqual((box.read(), box.busy), ({}, False))

    def test_busy_programs(self):
        def process(pid, name, ticks, start=5):
            folder = self.root / str(pid)
            folder.mkdir(exist_ok=True)
            fields = ["S"] + ["0"] * 10 + [str(ticks), "0"] + ["0"] * 6 + [str(start), "0", "100"]
            (folder / "stat").write_text(f"{pid} ({name}) " + " ".join(fields))

        process(1, "a (b) c", 100)
        process(2, "web", 100)
        process(3, "web", 100)
        (self.root / "self").mkdir()
        with patch.object(extras, "PROC", self.root), patch.object(extras.time, "monotonic", side_effect=[0, 1, 10]), patch.object(extras.os, "cpu_count", return_value=1):
            top = extras.Top()
            self.assertEqual(top.read(), ())
            process(1, "a (b) c", 100 + 2 * extras.TICKS)
            process(2, "web", 100 + 3 * extras.TICKS)
            process(3, "web", 9000, start=77)
            self.assertEqual(top.read(), (), "Not more often than every few seconds")
            rows = top.read()
        self.assertEqual([r[:2] for r in rows], [("web", 30.0), ("a (b) c", 20.0)])
        self.assertEqual(rows[0][2], 200 * extras.PAGE)

    def test_real_computer(self):
        s = sensors.Sensors()
        s.sample({"cores", "top"})
        time.sleep(0.2)
        values = s.sample({"cores", "top", "free.root", "calendar", "reminders", "zone.UTC", "power.measured"})
        self.assertEqual(len(values["cores"]), len([k for k in s.previous if k != "cpu"]))
        self.assertRegex(values["free.root"], r"^\d+ GB$")
        self.assertEqual(values["calendar"][2], datetime.now().day)
        self.assertNotIn("zone.UTC", s.sample({"cpu"}))
        self.assertIn("zone.Europe.Rome", s.names)
        self.assertNotIn("zone.Europe.Nowhere", s.names)


class Drawing(Base):
    VALUES = {
        "calendar": clocks.month(datetime(2026, 12, 26)), "cores": (0, 50, 100, 200) * 8,
        "top": (("a" * 90, 12.5, 2e9), ("b", 0.0, 5e6)) * 4,
        "jobs": (("a" * 60, "running", 12.5, "b" * 80), ("c", "failed", None, "x")) * 8,
        "reminders": ((datetime.now(), "Water the plants " * 6, True), (datetime.now() + timedelta(3), "Call", False)),
    }

    def test_all_sizes(self):
        for kind in styles.BOARDS:
            empty = render.tile(widget(kind, kind), {}).tobytes()
            for size in ((64, 64), (64, 480), (1920, 64), (400, 300), (480, 1900)):
                for label in ("", "MY LABEL"):
                    w = widget(kind, kind, width=size[0], height=size[1], label=label)
                    theme.validate({"version": 1, "rotation": 90 if size[0] > 480 else 0, "background": "#000000", "widgets": [w]})
                    im = render.tile(w, self.VALUES)
                    self.assertEqual(im.size, size)
            self.assertNotEqual(render.tile(widget(kind, kind), self.VALUES).tobytes(), empty)

    def test_months_of_every_shape(self):
        for y in (2026, 2027):
            for m in range(1, 13):
                render.tile(widget("calendar", "calendar"), {"calendar": clocks.month(datetime(y, m, 1))})

    def test_personal_ones_are_always_private(self):
        for kind in styles.BOARDS:
            self.assertEqual(privacy.private(widget(kind, kind), True), kind in ("top", "reminders", "jobs"))

    def test_words_are_no_bars(self):
        for source in ("zone.UTC", "until.20270101T0000", "timer.1", "pomodoro", "health.sda", "battery.BAT0.left"):
            self.assertEqual(styles.graphic(source, "gauge"), "")
            self.assertIsNone(styles.number(source, "12"))
        self.assertEqual(styles.number("free.root", "120 GB"), 120)
        self.assertEqual(styles.graphic("battery.BAT0.charge", "auto"), "bar")


class Screens(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def test_every_gallery_widget(self):
        editor = Editor(dict(version=1, rotation=90, background="#000000", widgets=[]))
        self.addCleanup(editor.deleteLater)
        for kind in panels.KINDS:
            if kind in styles.MEDIA:
                continue
            w = panels.build(kind, editor)
            theme.validate({**editor.doc, "widgets": [w]})
        editor.add_kind("world")
        self.assertTrue(editor.data_form.isRowVisible(editor.zone_field))
        editor.set_zone("Europe/Rome")
        w = editor.doc["widgets"][0]
        self.assertEqual((w["source"], w["label"]), ("zone.Europe.Rome", "ROME"))
        editor.set_zone("Middle/Earth")
        self.assertEqual(w["source"], "zone.Europe.Rome")
        editor.add_kind("countdown")
        editor.until_field.date.setDate(editor.until_field.date.date().addDays(1))
        self.assertRegex(editor.doc["widgets"][1]["source"], r"^until\.\d{4}0102T0000$")
        editor.add_kind("calendar")
        self.assertFalse(editor.data_form.isRowVisible(editor.zone_field))

    def test_setting_a_countdown(self):
        editor = Editor(dict(version=1, rotation=90, background="#000000", widgets=[]))
        self.addCleanup(editor.deleteLater)
        editor.add_kind("countdown")
        w, field, steps = editor.doc["widgets"][0], editor.until_field, len(editor.undo_stack)
        first, listed = w["source"], editor.controls["source"].count()
        self.assertIn("yyyy", field.date.displayFormat())
        for day in (2, 25):  # As typed, digit by digit
            field.date.setDate(C.QDate(2031, 3, day))
        field.time.setTime(C.QTime(18, 30))
        self.assertEqual(w["source"], "until.20310325T1830", "At once, without Enter")
        self.assertEqual(w["label"], "COUNTDOWN")
        self.assertEqual(editor.controls["source"].currentData(), w["source"])
        self.assertLessEqual(editor.controls["source"].count(), listed + 1, "Passed moments leave the list")
        self.assertEqual(len(editor.undo_stack), steps + 1)
        editor.undo()
        self.assertEqual(editor.doc["widgets"][0]["source"], first)
        editor.redo()
        editor.list.setCurrentRow(0)
        w = editor.doc["widgets"][0]
        self.assertEqual(w["source"], "until.20310325T1830")
        field.date.setDate(C.QDate(2020, 1, 1))
        self.assertIn("passed", field.note.text())
        for title, when in tuner.SOON:
            field.choose(when(datetime.now()))
            self.assertIn("from now", field.note.text(), title)
        box = wizard.Wizard(editor, w)
        self.addCleanup(box.deleteLater)
        self.assertTrue(box.data_form.isRowVisible(box.until_field))
        box.until_field.date.setDate(C.QDate(2032, 5, 6))
        box.until_field.time.setTime(C.QTime(7, 8))
        self.assertEqual(box.draft["source"], "until.20320506T0708")
        self.assertTrue(box.finish.isEnabled(), box.note.text())
        box.source.setCurrentIndex(box.source.findData("cpu"))
        self.assertFalse(box.data_form.isRowVisible(box.until_field))
        self.assertEqual(box.draft["source"], "cpu")

    def test_timers_window(self):
        box = reminding.Timers(None, "timer.2")
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.shown.text(), "10:00")
        box.length.setValue(3)
        self.assertEqual(box.shown.text(), "03:00")
        box.toggle()
        self.assertEqual(box.go.text(), "Pause")
        box.act("reset")
        self.assertEqual(box.go.text(), "Start")
        box.which.setCurrentIndex(box.which.findData("pomodoro"))
        self.assertFalse(box.rest.isHidden())
        self.assertEqual(box.shown.text(), "Focus 25:00")
        box.add()
        box.text.setText("Stretch")
        box.add()
        self.assertEqual(clocks.load()["reminders"][0]["days"], clocks.DAYS)
        box.text.setText("Dentist")
        box.when.setCurrentIndex(3)
        box.add()
        self.assertEqual(box.list.count(), 2)
        box.list.setCurrentRow(0)
        box.remove()
        self.assertEqual([r["text"] for r in clocks.load()["reminders"]], ["Dentist"])


if __name__ == "__main__":
    unittest.main()
