import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import (
    devices, diagnostics, lianli, manager, measure, media, onboard, performance,
    runtime, sensors, service, theme,
)
from scry88.qt import W

ZERO = dict.fromkeys(service.COUNTERS, 0)
STATUS = dict(
    state="showing", page="a.yaml", level=None, scheduled=False, reloads=0, request="",
    problem="", detail="", safe="",
)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "run").mkdir(mode=0o700)
        env = {f"XDG_{k}_HOME": str(self.root / k) for k in ("CONFIG", "STATE", "DATA")}
        self.enterContext(patch.dict(os.environ, env, XDG_RUNTIME_DIR=str(self.root / "run")))


class Counting(Base):
    def play(self, seconds, act=lambda n, control, panel: None, moving=0.0):
        """Playback on a pretend panel. moving is how long each picture takes."""
        path = onboard.create("simple", 0)
        clock, seen = [1000.0], []
        panel = MagicMock(port="1-3", serial="x")
        panel.__enter__.return_value = panel
        control = MagicMock(reload=False, override=None, request="", measure=False)
        control.status.side_effect = seen.append
        draw = runtime.Page.frame

        def frame(page, *args):
            clock[0] += moving
            return draw(page, *args)

        def wait(n):
            clock[0] += max(n, 0.01)
            act(clock[0] - 1000, control, panel)
            if clock[0] - 1000 >= seconds:
                raise KeyboardInterrupt

        patches = [
            patch.object(lianli, "Panel", return_value=panel),
            patch.object(lianli, "jpeg", return_value=b"x" * 1000),
            patch.object(sensors, "nvidia", return_value=[]),
            patch.object(runtime.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(runtime.time, "sleep", side_effect=wait),
            patch.object(runtime.Page, "frame", frame),
        ]
        if moving:
            patches.append(patch.object(runtime.Page, "animated", True))
        with self.assertRaises(KeyboardInterrupt):
            with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
                with patches[6] if moving else patch.dict({}):
                    runtime.run(path, usb=True, controls=control)
        return seen, panel

    def test_counts_leave_only_when_asked(self):
        def act(n, control, panel):
            if n == 9:
                control.measure = True

        seen, panel = self.play(20, act)
        counted = [r for r in seen if "counters" in r]
        self.assertTrue(counted)
        self.assertEqual(len(counted), 1)
        self.assertNotIn("counters", seen[0])
        got = counted[0]["counters"]
        service.check(counted[0])
        self.assertEqual(got["bytes"], got["sent"] * 1000)
        self.assertGreater(got["sent"], 0)
        self.assertGreater(got["sensors"], 0)
        self.assertEqual((got["target"], got["late"], got["reconnects"]), (1, 0, 0))
        self.assertAlmostEqual(got["clock"] - got["began"], 9.5, delta=1)

    def test_slow_pictures_are_counted_as_skipped(self):
        for cost, low, high in ((0.02, 0, 0), (0.2, 80, 110)):

            def act(n, control, panel):
                control.measure = True

            seen, _ = self.play(10, act, moving=cost)
            got = [r["counters"] for r in seen if "counters" in r][-1]
            self.assertEqual(got["target"], media.FPS)
            self.assertTrue(low <= got["late"] <= high, got)

    def test_lost_panel_counts_once(self):
        def act(n, control, panel):
            control.measure = True
            broken = 5 < n < 12
            panel.frame.side_effect = panel.start.side_effect = (
                RuntimeError("LIBUSB_ERROR_IO") if broken else None
            )

        seen, _ = self.play(60, act)
        self.assertIn("retrying", [r["state"] for r in seen])
        got = [r["counters"] for r in seen if "counters" in r]
        self.assertEqual((got[0]["reconnects"], got[-1]["reconnects"]), (0, 1))

    def test_real_simulator_answers(self):
        path = onboard.create("simple", 90)
        done = subprocess.Popen(
            [sys.executable, "-B", "-m", "scry88", "run", str(path), "--managed"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
        )
        self.addCleanup(done.stdout.close)
        try:
            for line in done.stdout:
                record = service.check(json.loads(line))
                if record["state"] == "showing":
                    break
            self.assertNotIn("counters", record)
            done.stdin.write(b"measure\n")
            record = service.check(json.loads(done.stdout.readline()))
            self.assertGreater(record["counters"]["pictures"], 0)
            self.assertEqual(record["counters"]["bytes"], 0)
            self.assertGreater(measure.memory(done.pid), 5 * measure.MIB)
        finally:
            done.stdin.close()
            done.wait(timeout=10)

    def test_only_sensible_counters_are_accepted(self):
        service.check(dict(STATUS, counters=ZERO))
        for bad in (
            [], {}, dict(ZERO, extra=1), dict(ZERO, clock="1"), dict(ZERO, late=-1),
            dict(ZERO, sent=True), dict(ZERO, bytes=float("nan")), dict(ZERO, bytes=float("inf")),
        ):
            with self.assertRaises(ValueError):
                service.check(dict(STATUS, counters=bad))


class Measuring(Base):
    def test_rates(self):
        r = measure.Rates()
        self.assertEqual(r.read(None), {})
        a = dict(ZERO, clock=100, began=40, pictures=10, bytes=1000)
        self.assertNotIn("fps", r.read(a))
        self.assertEqual(r.last["uptime"], 60)
        b = dict(a, clock=102, pictures=34, bytes=5000)
        self.assertEqual((r.read(b)["fps"], r.last["rate"]), (12, 2000))
        # The same answer twice is not a standstill.
        self.assertEqual(r.read(dict(b))["fps"], 12)
        # A restarted program starts from zero again.
        self.assertNotIn("fps", r.read(dict(ZERO, clock=110, began=109)))

    def test_programs(self):
        code = "import subprocess,sys,threading\nt=threading.Thread(target=lambda: subprocess.run(['sleep','30']))\nt.start()\nprint(1,flush=True)\nn=0\nwhile 1: n+=1"
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
        try:
            child.stdout.readline()
            for _ in range(50):
                kids = measure.helpers(child.pid)
                if kids:
                    break
                time.sleep(0.02)
            self.assertEqual(len(kids), 1, "Children of other threads count too")
            self.assertIn(child.pid, measure.helpers(os.getpid()))
            # Other tests in this process may have children of their own.
            others = measure.helpers(os.getpid(), skip=(child.pid,))
            self.assertFalse({child.pid, *kids} & set(others))
            load = measure.Load()
            self.assertIsNone(load.read([child.pid], time.monotonic())["cpu"])
            time.sleep(0.5)
            got = load.read([child.pid], time.monotonic())
            self.assertGreater(got["cpu"], 20)
            self.assertLess(got["cpu"], 130)
        finally:
            for pid in [*measure.helpers(child.pid), child.pid]:
                os.kill(pid, 9)
            child.wait()
            child.stdout.close()
        gone = measure.Load().read([child.pid], 1)
        self.assertEqual((gone["count"], gone["memory"]), (0, None))
        self.assertEqual(performance.usage(gone), performance.NONE)

    def test_texts(self):
        load = dict(count=1, memory=50 * measure.MIB, cpu=2.5)
        loads = dict(display=load, decoders=dict(count=0, memory=None, cpu=None), window=load)
        off = performance.describe(False, False, None, {}, loads)
        self.assertEqual(off["display"], performance.IDLE)
        self.assertIn("50 MB", off["window"])
        self.assertEqual(performance.describe(True, False, None, {}, loads)["fps"], performance.WAIT)
        old = performance.describe(True, False, False, {}, loads)
        self.assertEqual((old["fps"], old["decoders"]), (performance.NONE, "None running"))
        rates = dict(ZERO, target=12, fps=11.94, rate=3.1e6, uptime=93600, pictures=990, late=10, reconnects=2)
        new = performance.describe(True, False, None, rates, loads)
        self.assertEqual(new["fps"], "11.9 of 12")
        self.assertEqual(new["late"], "10 of 1,000 since it started")
        self.assertEqual((new["uptime"], new["reconnects"]), ("1 d 2 h", "2 times"))
        self.assertIn("simulator", performance.describe(True, True, None, rates, loads)["rate"])
        for texts in (off, old, new):
            self.assertEqual(texts.keys(), dict(performance.ROWS).keys())


class View(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(devices, "discover", return_value=[]))
        self.enterContext(patch.object(onboard, "state", return_value=(True, True)))
        self.sent = []
        self.path = onboard.create("simple", 90)
        live = (os.getpid(), str(self.path), "1-3")
        self.enterContext(patch.object(service, "active", return_value=live))
        self.enterContext(patch.object(service, "channels", return_value=set()))
        self.enterContext(patch.object(service, "send", side_effect=lambda pid, v: self.sent.append(v)))
        self.answer = dict(STATUS, stale=False)
        self.enterContext(patch.object(service, "report", side_effect=lambda pid: dict(self.answer)))
        self.m = manager.Manager(workspace=MagicMock())
        self.addCleanup(self.m.deleteLater)

    def test_nothing_is_measured_until_opened_or_after_closing(self):
        p = self.m.performance
        with patch.object(measure, "memory", wraps=measure.memory) as reading:
            self.m.show()
            self.assertFalse(p.timer.isActive())
            self.assertEqual((reading.call_count, self.sent), (0, []))
            p.toggle.click()
            self.assertTrue(p.timer.isActive())
            self.assertEqual(self.sent, ["measure"])
            self.m.hide()
            self.assertFalse(p.timer.isActive())
            self.m.show()
            self.assertTrue(p.timer.isActive())
            p.toggle.click()
            self.assertFalse(p.timer.isActive())
            count = len(self.sent)
            time.sleep(0.05)
            self.app.processEvents()
            self.assertEqual(len(self.sent), count)

    def test_values_and_an_older_display_program(self):
        p = self.m.performance
        self.m.show()
        status = self.m.status.text()
        p.toggle.click()
        self.assertEqual(p.fields["fps"].text(), performance.WAIT)
        for _ in range(performance.PATIENCE):
            p.tick()
        self.assertEqual(p.fields["fps"].text(), performance.NONE)
        for n in (1, 2):
            self.answer["counters"] = dict(ZERO, clock=10 * n, pictures=120 * n, target=12)
            p.tick()
        self.assertEqual(p.fields["fps"].text(), "12.0 of 12")
        # Counters must not rewrite the sentence about the panel.
        with patch.object(self.m, "show_report") as shown:
            self.m.watch()
            self.answer["counters"] = dict(ZERO, clock=99)
            self.m.watch()
            self.assertLessEqual(shown.call_count, 1)
        self.assertEqual(self.m.status.text(), status)

    def test_report_is_shown_before_it_is_saved(self):
        box = performance.Report("Scry88 report\n")
        self.addCleanup(box.deleteLater)
        out = self.root / "out.txt"
        with patch.object(W.QFileDialog, "getSaveFileName", return_value=("", "")):
            box.save()
        self.assertFalse(out.exists())
        with patch.object(W.QFileDialog, "getSaveFileName", return_value=(str(out), "")):
            box.save()
        self.assertEqual(out.read_text(), "Scry88 report\n")
        box.copy()
        self.assertEqual(self.app.clipboard().text(), "Scry88 report\n")
        with patch.object(performance.Report, "exec") as shown, patch.object(
            performance.Report, "__init__", return_value=None
        ) as made, patch.object(performance.Report, "deleteLater"):
            self.m.performance.report()
        shown.assert_called_once()
        self.assertIn("Output: Panel", made.call_args.args[0])


class Private(Base):
    MARK = "zq7secret"

    def test_no_private_words_survive(self):
        mark = self.MARK
        folder = self.root / f"{mark}-folder"
        folder.mkdir()
        doc = theme.read("examples/landscape.yaml")
        doc["widgets"][0]["label"] = f"{mark} label"
        doc["widgets"][1]["source"] = f"net.{mark}.rx"
        path = folder / f"{mark}.scryprofile"
        theme.write(folder / f"{mark}.yaml", doc)
        theme.write_yaml(path, dict(version=1, pages=[dict(layout=f"{mark}.yaml", seconds=5)], remap={"cpu0": f"disk.{mark}"}))
        names = dict(sensors.BASE, **{f"net.{mark}.rx": f"{mark} · download", f"disk.{mark}": f"Storage · /mnt/{mark} usage"})
        health = {f"net.{mark}.rx": f"{mark} failed", f"disk.{mark}": "Missing"}
        fake = MagicMock(names=names)
        fake.browser_sample.return_value = {"cpu": 5, "_health": health}
        info = {"ID": mark, "VERSION_ID": mark, "HOME_URL": mark}
        report = dict(
            STATUS, page=f"{mark}.yaml", state="retrying", request=mark, stale=False,
            detail=f"No panel found on {mark}", problem=f"{folder}: No such file {mark}",
        )
        env = dict.fromkeys(("USER", "HOME", "HOSTNAME", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "LOGNAME"), mark)
        with (
            patch.dict(os.environ, env),
            patch.object(sensors, "Sensors", return_value=fake),
            patch.object(diagnostics.platform, "freedesktop_os_release", return_value=info),
            patch.object(diagnostics.platform, "release", return_value=f"7.1.2-{mark}"),
            patch.object(diagnostics.platform, "machine", return_value=mark),
            patch.object(diagnostics.platform, "node", return_value=mark),
            patch.object(devices, "discover", return_value=[(mark, f"/dev/{mark}", "Access available"), (mark, mark, mark)]),
            patch.object(onboard, "control", return_value=mark),
            patch.object(onboard, "state", return_value=(True, False)),
        ):
            for where in (path, folder / "missing.scryprofile", folder / f"{mark}.yaml"):
                text = diagnostics.collect(where, report, os.getpid(), False, dict(ZERO, uptime=5))
                self.assertNotIn(mark, text.lower())
                self.assertNotIn(str(self.root), text)
                self.assertIn("Last problem: A file is missing", text)
                self.assertIn("Linux: 7.1.2\n", text)
                self.assertIn("Network: 1 unavailable", text)
            text = diagnostics.collect(path)
            self.assertIn("Dashboards: 1 (1 landscape, 0 portrait)", text)
            self.assertIn("Sensor swaps: 1", text)

    def test_every_problem_becomes_fixed_words(self):
        fixed = {name for _, name in diagnostics.PROBLEMS} | {"None", "Other problem"}
        for text in ("", self.MARK, f"Widget 3: {self.MARK}", f"LIBUSB_ERROR_IO {self.MARK}", "x" * 5000):
            self.assertIn(diagnostics.problem(text), fixed)
        self.assertEqual(diagnostics.problem("No panel found on USB port 1-2"), "Panel not found")

    def test_text_command_and_real_computer(self):
        with patch.object(service, "active", return_value=None):
            text = diagnostics.command()
        self.assertTrue(text.startswith("Scry88 report\n"))
        self.assertIn("Dashboards: Cannot be opened", text)
        for private in (diagnostics.platform.node(), str(Path.home()), Path.home().name):
            self.assertNotIn(private, text)


if __name__ == "__main__":
    unittest.main()
