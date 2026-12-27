import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from scry88 import power, runtime


class Power(unittest.TestCase):
    def test_displays(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(power.displays(root))
            for name, enabled, mode in (
                ("DP-1", "enabled", "Off"),
                ("HDMI-A-2", "disabled", "On"),
                ("Writeback-1", "enabled", "On"),
            ):
                path = root / ("card1-" + name)
                path.mkdir()
                (path / "enabled").write_text(enabled)
                (path / "dpms").write_text(mode)
            self.assertFalse(power.displays(root))
            (root / "card1-HDMI-A-2/enabled").write_text("enabled")
            self.assertTrue(power.displays(root))

    def test_suspend_reopen(self):
        one, two = MagicMock(), MagicMock()
        for device in (one, two):
            device.__enter__.return_value = device
            device.port = "1-2"
        p = SimpleNamespace(sleeping=False, resumed=False, ready=MagicMock())
        states = iter(["on", "suspend", "asleep", "wake"])

        def poll():
            state = next(states)
            p.sleeping = state in ("suspend", "asleep")
            p.resumed = state == "wake"
            return p.sleeping

        p.poll = poll
        with (
            patch("scry88.lianli.Panel", side_effect=[one, two]),
            patch("scry88.runtime.time.sleep"),
            patch("scry88.runtime.Playlist.level", return_value=45),
        ):
            runtime.run("examples/day.scryprofile", usb=True, frames=3, power=p)
        one.__exit__.assert_called_once()
        self.assertEqual(one.brightness.call_args_list, [call(45), call(1)])
        self.assertEqual(one.frame.call_count, 2)
        two.brightness.assert_called_once_with(45)
        two.frame.assert_called_once()
        self.assertTrue(p.ready.called)

    def test_monitor_blank_and_schedule(self):
        device = MagicMock()
        device.__enter__.return_value = device
        p = SimpleNamespace(
            sleeping=False,
            resumed=False,
            poll=MagicMock(side_effect=[False, True, False, False]),
        )
        with (
            patch("scry88.lianli.Panel", return_value=device),
            patch("scry88.runtime.time.sleep"),
            patch("scry88.runtime.Playlist.level", side_effect=[52, 52, 0, 27]),
        ):
            runtime.run("examples/day.scryprofile", usb=True, frames=4, power=p)
        self.assertEqual(
            device.brightness.call_args_list, [call(52), call(1), call(27)]
        )
        self.assertEqual(device.frame.call_count, 3)

    def test_headless_and_resume(self):
        with (
            patch.dict("sys.modules", {"dbus": None}),
            patch.object(power.SystemPower, "warn"),
            patch.object(power, "displays", side_effect=[False, True, False, True]),
        ):
            p = power.SystemPower()
            for expected in (False, False, True, False):
                p.next_check = 0
                self.assertEqual(p.poll(), expected)
            p.prepare(True)
            self.assertTrue(p.poll())
            p.prepare(False)
            self.assertTrue(p.resumed)
            p.close()
