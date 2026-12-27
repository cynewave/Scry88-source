import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import lianli, manager, onboard, runtime, safety, sensors, service, theme

CRASH = """
import os, sys
from unittest.mock import MagicMock, patch
from scry88 import lianli, runtime, safety
panel = MagicMock(port="1-3", serial="x")
panel.__enter__.return_value = panel
if sys.argv[2] == "crash":
    real = runtime.Page
    def page(file, doc, **options):
        if file.name == safety.NAME:
            return real(file, doc, **options)
        os._exit(9)
    runtime.Page = page
seen = []
controls = MagicMock(reload=False, override=None, request="")
controls.status.side_effect = seen.append
with patch.object(lianli, "Panel", return_value=panel), patch.object(lianli, "jpeg", return_value=b""):
    runtime.run(sys.argv[1], usb=True, frames=1, controls=controls, guard=safety.Guard(sys.argv[1]))
print(seen[-1]["safe"], seen[-1]["page"])
"""


class Stop(Exception):
    pass


class Safety(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        keys = ("CONFIG", "STATE", "DATA")
        self.enterContext(
            patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root / k) for k in keys})
        )
        self.path = onboard.create("simple", 0)
        self.layout = self.path.with_name("dashboard.yaml")

    def start(self, mode="fine"):
        done = subprocess.run(
            [sys.executable, "-c", CRASH, str(self.path), mode],
            capture_output=True, text=True, timeout=30,
        )
        return done.returncode, done.stdout.splitlines()[-1:]

    def play(self, until, act=lambda n, control: None, steps=400):
        """Run playback on a pretend panel and a pretend clock."""
        clock = [1000.0]
        seen = []
        panel = MagicMock(port="1-3", serial="x")
        panel.__enter__.return_value = panel
        control = MagicMock(reload=False, override=None, request="")
        control.status.side_effect = seen.append

        def wait(seconds):
            clock[0] += max(seconds, 0.5)
            act(clock[0] - 1000, control)
            if until(seen, clock[0] - 1000):
                raise KeyboardInterrupt

        with (
            patch.object(lianli, "Panel", return_value=panel),
            patch.object(lianli, "jpeg", return_value=b""),
            patch.object(sensors, "nvidia", return_value=[]) as query,
            # Keep the simulated clock local to playback. Other threads use real time.
            patch.object(runtime, "time", MagicMock(monotonic=lambda: clock[0], sleep=wait)),
        ):
            with self.assertRaises(KeyboardInterrupt):
                runtime.run(
                    self.path, usb=True, controls=control, guard=safety.Guard(self.path)
                )
        self.queries = query.call_count
        return seen

    def test_built_in_dashboard(self):
        for angle in (0, 90, 180, 270):
            doc = safety.layout(angle)
            self.assertEqual(doc["rotation"], angle)
            self.assertFalse({"terminal", "video", "photo"} & {w["source"] for w in doc["widgets"]})
        with patch.object(sensors, "nvidia", side_effect=AssertionError):
            basic = sensors.Sensors(basic=True)
            self.assertIn("memory", basic.sample({"cpu", "memory", "time"}))
            self.assertFalse(basic.files or basic.cards or basic.drives)

    def test_real_crashes_lead_to_safe_mode_and_back(self):
        for _ in range(safety.LIMIT):
            self.assertEqual(self.start("crash")[0], 9)
        self.assertEqual(self.start("crash"), (0, ["stopped " + safety.NAME]))
        self.assertEqual(self.start(), (0, ["stopped " + safety.NAME]), "stays until asked")
        # A changed dashboard gets a new chance by itself.
        doc = theme.read(self.layout)
        doc["background"] = "#000000"
        theme.write(self.layout, doc)
        self.assertEqual(self.start(), (0, [" dashboard.yaml"]))

    def test_asking_again_gives_one_try(self):
        for _ in range(safety.LIMIT):
            self.start("crash")
        guard = safety.Guard(self.path)
        guard.load()
        self.assertTrue(guard.blocked)
        guard.load(again=True)
        self.assertFalse(guard.blocked)
        guard.attempt()
        guard = safety.Guard(self.path)
        guard.load()
        self.assertTrue(guard.blocked)

    def test_normal_stops_never_count(self):
        for _ in range(safety.LIMIT + 2):
            self.assertEqual(self.start(), (0, [" dashboard.yaml"]))
        # Neither does a panel that is not there.
        guard = safety.Guard(self.path)
        for _ in range(5):
            guard.load()
            guard.attempt()
            guard.pause()
            self.assertEqual(guard.count, 0)

    def test_damaged_file_and_repair(self):
        good = self.layout.read_text()
        self.layout.write_text("version: [")

        def act(now, control):
            if now > 30:
                self.layout.write_text(good)

        seen = self.play(lambda seen, now: now > 60, act)
        shown = [r for r in seen if r["state"] == "showing"]
        self.assertEqual((shown[0]["safe"], shown[0]["page"]), ("damaged", safety.NAME))
        self.assertTrue(shown[0]["problem"])
        self.assertEqual((shown[-1]["safe"], shown[-1]["page"]), ("", "dashboard.yaml"))
        self.assertEqual(shown[-1]["problem"], "")
        for record in seen:
            service.check(record)

    def test_missing_schedule_and_no_saved_state(self):
        self.path.unlink()
        seen = self.play(lambda seen, now: now > 5)
        self.assertEqual(seen[-1]["safe"], "damaged")
        self.assertEqual(self.queries, 0, "no graphics tools in safe mode")
        self.assertIsNone(safety.saved(self.path))
        with self.assertRaisesRegex(ValueError, "No working version"):
            safety.restore(self.path)

    def test_reload_in_safe_mode(self):
        good = self.layout.read_text()
        self.layout.write_text("bad")

        def act(now, control):
            if now == 3:
                control.reload, control.request = True, "00000001"
            if now == 6:
                self.layout.write_text(good)
                control.reload, control.request = True, "00000002"

        seen = self.play(lambda seen, now: now > 8, act)
        first = next(r for r in seen if r["request"] == "00000001")
        last = next(r for r in seen if r["request"] == "00000002" and r["state"] == "showing")
        self.assertEqual((first["safe"], last["safe"]), ("damaged", ""))

    def test_only_a_proven_dashboard_is_remembered(self):
        self.play(lambda seen, now: now > safety.PROVEN - 10)
        self.assertIsNone(safety.saved(self.path))
        self.play(lambda seen, now: now > safety.PROVEN + 10)
        good = self.layout.read_text()
        self.assertEqual(safety.saved(self.path)["files"]["dashboard.yaml"], good)
        self.assertEqual(safety.changes(self.path), [])
        self.assertIsNone(safety.restore(self.path))
        # Later damage does not replace it, and restoring keeps the damaged file.
        self.layout.write_text("bad")
        self.play(lambda seen, now: now > safety.PROVEN + 10)
        self.assertEqual(safety.changes(self.path), ["dashboard.yaml"])
        kept = safety.restore(self.path)
        self.assertEqual((kept / "dashboard.yaml").read_text(), "bad")
        self.assertEqual(self.layout.read_text(), good)
        self.assertEqual(kept.stat().st_mode & 0o077, 0)
        for _ in range(safety.KEEP + 2):
            self.layout.write_text("bad")
            safety.restore(self.path)
        self.assertEqual(len(list(kept.parent.iterdir())), safety.KEEP)
        self.path.unlink()
        self.layout.unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(safety.command(self.path), 0)
            self.assertEqual(safety.command(self.path), 0)
        self.assertIn("already match", out.getvalue())
        self.assertEqual(self.layout.read_text(), good)

    def test_crash_while_remembering(self):
        guard = safety.Guard(self.path)
        guard.load()
        guard.promote()
        before = safety.slot(self.path, "good").read_bytes()
        self.layout.write_text(self.layout.read_text().replace("MEMORY", "RAM"))
        guard.load()
        with patch.object(safety.devices.os, "replace", side_effect=Stop):
            with self.assertRaises(Stop):
                guard.promote()
        self.assertEqual(safety.slot(self.path, "good").read_bytes(), before)
        for text in ("{", "[]", '{"when":1,"files":{"../x":"y"}}', '{"when":1,"files":{"dashboard.scryprofile":"a"}}'):
            safety.slot(self.path, "good").write_text(text)
            self.assertIsNone(safety.saved(self.path))
        safety.slot(self.path, "starts").write_text("junk")
        guard.load()
        self.assertFalse(guard.blocked)

    def test_every_page_must_have_been_shown(self):
        guard = safety.Guard(self.path)
        guard.load()
        guard.files["other.yaml"] = ""
        with patch.object(guard, "promote") as promote:
            guard.shown("dashboard.yaml", 0)
            guard.shown("dashboard.yaml", safety.PROVEN + 1)
            promote.assert_not_called()
            guard.shown("other.yaml", safety.PROVEN + 2)
            promote.assert_called_once()

    def test_brightness_times_are_kept(self):
        plan = safety.profile.read(self.path)
        plan["brightness"] = 40
        plan["power"] = [dict(level=0, days=["Mon"], start="01:00", end="02:00")]
        theme.write_yaml(self.path, plan)
        self.layout.write_text("bad")
        safe = safety.Safe(self.path)
        self.assertEqual((safe.level(safety.datetime(2026, 12, 28, 1, 30)), safe.level(safety.datetime(2026, 12, 28, 3))), (0, 40))

    def test_panel_page_offers_help(self):
        app = manager.W.QApplication.instance() or manager.W.QApplication([])
        guard = safety.Guard(self.path)
        guard.load()
        guard.promote()
        good = self.layout.read_text()
        self.layout.write_text("bad")
        report = dict(state="showing", page=safety.NAME, level=70, scheduled=False, reloads=0, request="", problem="Bad file", detail="", safe="damaged", stale=False)
        self.assertEqual(manager.describe(report)[0], "Safe mode")
        choice = manager.W.QMessageBox.StandardButton
        with (
            patch.object(service, "active", return_value=(1, str(self.path), "1-3")),
            patch.object(service, "report", return_value=report),
            patch.object(service, "channels", return_value=set()),
            patch.object(service, "send") as send,
            patch.object(manager.W.QMessageBox, "question", return_value=choice.Yes),
            patch.object(manager.W.QMessageBox, "information"),
        ):
            m = manager.Manager(MagicMock())
            m.show_report()
            self.assertTrue(m.rescue.isVisibleTo(m))
            self.assertTrue(m.restore_button.isEnabled())
            self.assertIn("Bad file", m.status.text())
            m.restore()
            self.assertEqual(self.layout.read_text(), good)
            send.assert_called_once_with(1, "reload")
            report["safe"] = report["problem"] = ""
            m.show_report()
            self.assertFalse(m.rescue.isVisibleTo(m))
        m.child.close()
        self.assertIsNotNone(app)


class Refresh(unittest.TestCase):
    def test_refreshing_is_not_a_failed_start(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, XDG_STATE_HOME=root, XDG_CONFIG_HOME=root
        ):
            path = onboard.create("simple", 90)
            guard = safety.Guard(path)
            guard.load()
            guard.attempt()
            for _ in range(5):
                guard.load(again=True)
                guard.attempt()
            # Power is lost here. Only this one start may count.
            later = safety.Guard(path)
            later.load()
            self.assertEqual(later.count, 1)
            self.assertFalse(later.blocked)


if __name__ == "__main__":
    unittest.main()
