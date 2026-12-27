import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import dialogs, sensors
from scry88.qt import W


class Health(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)))
        self.enterContext(patch.object(sensors, "nvidia", return_value=[]))
        self.s = sensors.Sensors()
        self.path = self.root / "fan"
        self.key = "hw.test.0.fan1"
        self.s.files = {self.key: self.path}
        self.s.names = {self.key: "Fan", "disk": "Storage", "time": "Clock"}
        self.s.cards = {}

    def test_loss_permission_and_real_zero(self):
        self.path.write_text("0")
        self.assertEqual(self.s.browser_sample()[self.key], "0 RPM")
        self.path.unlink()
        data = self.s.browser_sample()
        self.assertNotIn(self.key, data)
        self.assertEqual(data["_health"][self.key], "Missing")
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(self.s.browser_sample()["_health"][self.key], "Access denied")
        self.path.write_text("bad")
        self.assertEqual(self.s.browser_sample()["_health"][self.key], "Invalid")
        self.path.write_text("0")
        self.assertNotIn(self.key, self.s.browser_sample()["_health"])

    def test_storage_failure_does_not_break_other_widgets(self):
        with patch.object(sensors.shutil, "disk_usage", side_effect=PermissionError):
            data = self.s.sample({"time", "disk"})
            self.assertIn("time", data)
            self.assertNotIn("disk", data)
            self.assertNotIn("_health", data)
            self.assertEqual(self.s.browser_sample()["_health"]["disk"], "Access denied")

    def test_browser_hides_stale_values_and_recovers(self):
        parent = W.QWidget()
        self.addCleanup(parent.close)
        parent.sensors = self.s
        self.path.write_text("0")
        with patch.object(sensors.time, "monotonic", return_value=10):
            parent.values = self.s.browser_sample()
            browser = dialogs.Browser(parent)
            self.addCleanup(browser.close)
            row = browser.rows[0]
            self.assertEqual((row.text(1), row.text(3)), ("0 RPM", "Live"))
        with patch.object(sensors.time, "monotonic", return_value=20):
            browser.live()
            self.assertEqual((row.text(1), row.text(3)), ("—", "Stale"))
            parent.values = self.s.browser_sample()
            browser.live()
            self.assertEqual(row.text(3), "Live")

    def test_rate_does_not_span_a_missing_sample(self):
        key = "net.demo.rx"
        self.s.files = {key: self.path}
        self.s.names = {key: "Download"}
        self.path.write_text("100")
        self.assertEqual(self.s.browser_sample()["_health"][key], "Sampling")
        self.path.unlink()
        self.s.sample({key})
        self.path.write_text("500")
        self.assertNotIn(key, self.s.sample({key}))

    def test_cached_gpu_age_and_unsupported_reading(self):
        row = ["0", "Demo", "0", "42", "1", "2", "30", "[Not Supported]"]
        with (
            patch.object(sensors, "nvidia", return_value=[row]) as query,
            patch.object(sensors, "cards", return_value=[]),
            patch.object(sensors.time, "monotonic", return_value=10) as clock,
        ):
            s = sensors.Sensors()
            clock.return_value = 12
            parent = W.QWidget()
            self.addCleanup(parent.close)
            parent.sensors = s
            parent.values = s.browser_sample()
            browser = dialogs.Browser(parent)
            self.addCleanup(browser.close)
            rows = {r.text(2): r for r in browser.rows}
            self.assertEqual(rows["gpu0.load"].text(1), "0%")
            self.assertEqual(rows["gpu0.fan"].text(3), "Unsupported")
            self.assertEqual(query.call_count, 1)
            clock.return_value = 16
            browser.live()
            self.assertEqual(rows["gpu0.load"].text(3), "Stale")
            self.assertEqual(rows["gpu0.load"].text(1), "—")
            query.side_effect = PermissionError()
            parent.values = s.browser_sample()
            browser.live()
            self.assertEqual(rows["gpu0.load"].text(3), "Access denied")
            self.assertNotIn("gpu0.load", parent.values)

    def test_stuck_gpu_tool_never_stops_the_panel(self):
        held = threading.Event()
        self.addCleanup(held.set)
        row = ["0", "Demo", "7", "42", "1", "2", "30", "20"]
        zero = ["0", "Demo", "0", "42", "1", "2", "30", "20"]
        with (
            patch.object(sensors, "nvidia", return_value=[row]) as query,
            patch.object(sensors, "cards", return_value=[]),
            patch.object(sensors.time, "monotonic", return_value=100) as clock,
        ):
            s = sensors.Sensors()
            read = lambda: s.sample({"gpu0.load", "time"})
            self.assertEqual(read()["gpu0.load"], 7)
            query.side_effect = lambda: held.wait() and [zero]
            clock.return_value = 104
            begun = time.perf_counter()
            self.assertEqual(read()["gpu0.load"], 7, "recent enough to show")
            self.assertLess(time.perf_counter() - begun, 1)
            begun = time.perf_counter()
            for now in range(107, 400):
                clock.return_value = now
                data = read()
                self.assertNotIn("gpu0.load", data)
                self.assertIn("time", data)
            # Reconnecting makes new Sensors. They must not add stuck processes.
            other = sensors.Sensors()
            self.assertEqual(other.rows, [])
            self.assertLess(time.perf_counter() - begun, 5)
            self.assertEqual(query.call_count, 2)
            waiting = s.query
            held.set()
            self.assertTrue(waiting.done.wait(5))
            self.assertEqual(read()["gpu0.load"], 0, "a real zero returns")

    def test_card_health_and_graph_gap(self):
        from scry88.styles import History

        key = "gpu0.load"
        self.s.names = {key: "GPU load"}
        self.s.cards = {0: {"busy": self.path}}
        history = History()
        widgets = [{"source": key, "style": {"kind": "graph"}}]
        self.path.write_text("56")
        history.update(widgets, self.s.sample({key}))
        with patch.object(Path, "read_text", side_effect=PermissionError):
            data = self.s.browser_sample()
            self.assertEqual(data["_health"][key], "Access denied")
            history.update(widgets, data)
        self.path.write_text("0")
        self.assertEqual(history.update(widgets, self.s.sample({key}))[key], (56, None, 0))
