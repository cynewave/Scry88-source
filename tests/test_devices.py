import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import (
    control,
    designer,
    devices,
    lianli,
    manager,
    playback,
    profile,
    runtime,
    theme,
)


class Devices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = manager.W.QApplication.instance() or manager.W.QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.path = self.root / "test.scryprofile"
        theme.write(self.root / "page.yaml", theme.read("examples/landscape.yaml"))
        self.plan = dict(
            version=1,
            pages=[dict(layout="page.yaml", seconds=30)],
            brightness=80,
            power=[dict(level=0, start="23:00", end="07:00", days=["Sun"])],
        )
        theme.write_yaml(self.path, self.plan)

    def test_power(self):
        plan = profile.Playlist(self.path)
        self.assertEqual(plan.level(datetime(2026, 12, 27, 23)), 0)
        self.assertEqual(plan.level(datetime(2026, 12, 28, 6, 59)), 0)
        self.assertEqual(plan.level(datetime(2026, 12, 28, 7)), 80)
        for invalid in (True, 1.5, 101, 0, None):
            with self.assertRaises(ValueError):
                profile.validate({**self.plan, "brightness": invalid})
        self.plan["power"].append(
            dict(level=40, start="06:00", end="08:00", days=["Mon"])
        )
        with self.assertRaises(ValueError):
            profile.validate(self.plan)

    def test_sleep_wake(self):
        panel = MagicMock()
        panel.__enter__.return_value = panel
        with (
            patch("scry88.lianli.Panel", return_value=panel),
            patch.object(runtime, "datetime") as dt,
            patch.object(runtime.time, "sleep"),
            patch.object(runtime.render, "Sensors") as sensors,
        ):
            dt.now.side_effect = [
                datetime(2026, 12, 27, 23),
                datetime(2026, 12, 28, 3),
                datetime(2026, 12, 28, 7),
            ]
            sensors.return_value.sample.return_value = {}
            runtime.run(self.path, usb=True, frames=3)
            self.assertEqual(
                [c.args[0] for c in panel.brightness.call_args_list], [1, 80]
            )
            self.assertEqual(panel.frame.call_count, 2)
            sensors.return_value.sample.assert_called_once()

    def test_sleep_no_decoder(self):
        with (
            patch.object(runtime, "datetime") as dt,
            patch.object(runtime.render, "Sensors") as sensors,
            patch.object(runtime, "Page") as page,
        ):
            dt.now.return_value = datetime(2026, 12, 28, 3)
            runtime.run(self.path, frames=1, output=self.root / "black.png")
            sensors.assert_not_called()
            page.assert_not_called()
            with Image.open(self.root / "black.png") as im:
                self.assertIsNone(im.getbbox())

    def test_controls(self):
        with (
            patch("os.set_blocking"),
            patch(
                "os.read", side_effect=[b"2", b"5\n", b"101\n", b"auto\nreload\n", b""]
            ),
        ):
            pipe = control.Controls()
            pipe.poll()
            self.assertIsNone(pipe.override)
            pipe.poll()
            pipe.poll()
            self.assertEqual(pipe.override, 25)
            pipe.poll()
            self.assertTrue(pipe.reload)
            self.assertIsNone(pipe.override)
            with self.assertRaises(KeyboardInterrupt):
                pipe.poll()
        mock = MagicMock()
        lianli.Panel.brightness(mock, 42)
        mock.send.assert_called_once_with(14, bytes([42]))
        for level in [0, 101, True]:
            with self.assertRaises(ValueError):
                lianli.Panel.brightness(mock, level)

    def test_login(self):
        devices.set_startup(True)
        dest = devices.startup()
        self.assertIn(" tray", dest.read_text())
        self.assertNotIn("--usb", dest.read_text())
        devices.set_startup(False)
        self.assertFalse(dest.exists())
        dest.write_text("user-defined")
        with self.assertRaises(ValueError):
            devices.set_startup(False)
        self.assertEqual(dest.read_text(), "user-defined")

    def test_discovery(self):
        for port, product in [("2-3", "a088"), ("2-4", "ffff")]:
            p = self.root / port
            p.mkdir()
            for key, val in dict(
                idVendor="1cbe", idProduct=product, busnum="2", devnum="7"
            ).items():
                (p / key).write_text(val)
        with patch.object(devices.os, "access", return_value=False):
            self.assertEqual(
                devices.discover(self.root),
                [("2-3", "/dev/bus/usb/002/007", "Permission needed")],
            )

    def test_busy_panel_guard(self):
        with (
            patch.object(
                devices, "discover", return_value=[("2-3", "test", "Interface in use")]
            ),
            patch.object(manager.onboard, "state", return_value=(False, False)),
        ):
            window = manager.Manager()
            window.path.setText(str(self.path))
            window.outputs.setCurrentIndex(1)
            self.assertFalse(window.start_button.isEnabled())
            with patch.object(window.child, "start") as start:
                with self.assertRaises(ValueError):
                    window.start()
                with self.assertRaises(ValueError):
                    window.save_resume()
                start.assert_not_called()
            self.assertFalse(devices.startup().exists())
            window.icon.hide()
            window.deleteLater()

    def test_single_panel_is_not_tied_to_a_socket(self):
        yes = manager.W.QMessageBox.StandardButton.Yes
        for panels, pinned in (["2-3"], False), (["2-3", "2-4"], True):
            found = [(key, "test", "Access available") for key in panels]
            with (
                patch.object(devices, "discover", return_value=found),
                patch.object(manager.onboard, "state", return_value=(False, False)),
                patch.object(manager.W.QMessageBox, "question", return_value=yes),
            ):
                window = manager.Manager()
                window.path.setText(str(self.path))
                window.outputs.setCurrentIndex(1)
                with patch.object(window.child, "start") as start:
                    window.start()
                self.assertEqual("--port" in start.call_args.args[1], pinned)
                window.icon.hide()
                window.deleteLater()

    def test_editor(self):
        editor = designer.Editor(theme.read(self.root / "page.yaml"))
        dlg = playback.Playback(editor)
        dlg.populate(self.plan, self.path)
        self.assertEqual(dlg.check(), dict(self.plan, schedule=[], remap={}))
        dlg.reject()
        editor.close()

    def test_schedule_with_other_digits(self):
        arabic = playback.C.QLocale("ar_EG")
        self.addCleanup(playback.C.QLocale.setDefault, playback.C.QLocale())
        playback.C.QLocale.setDefault(arabic)
        editor = designer.Editor(theme.read(self.root / "page.yaml"))
        dlg = playback.Playback(editor)
        dlg.populate(self.plan, self.path)
        self.assertFalse(dlg.tables[3].cellWidget(0, 2).text().isascii())
        self.assertEqual(dlg.check()["power"], self.plan["power"])
        dlg.reject()
        editor.close()
