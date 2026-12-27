import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import devices, lianli, onboard, profile, runtime, sensors, service, theme, units
from scry88.application import W, Workspace
from scry88.welcome import Setup

sys.path.insert(0, str(Path(__file__).parent))
import waits


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {k: str(self.root) for k in ("XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_DATA_HOME")},
            )
        )
        # The real tool waits in its own thread, which patched sleep calls would also count.
        self.enterContext(patch.object(sensors, "NVIDIA", self.root / "none"))
        # Never reach the real service manager from a test.
        self.control = self.enterContext(patch.object(onboard, "control", return_value=""))
        self.enterContext(patch.object(onboard, "available", return_value=True))
        self.discover = self.enterContext(
            patch.object(devices, "discover", return_value=[("1-3", "/n", "Access available")])
        )
        self.live = self.enterContext(patch.object(service, "active", return_value=None))


class Steps(Base):
    def test_starter_art(self):
        from scry88 import media
        profile_path = onboard.create("stillwater", 180)
        layout = profile_path.with_name("dashboard.yaml")
        self.assertEqual(theme.read(layout), onboard.starting_layout("stillwater", 180))
        self.assertEqual(media.load_binding(layout)[0], str(onboard.artwork("stillwater", 180)))

    def test_first_dashboard(self):
        self.assertTrue(onboard.needed())
        path = onboard.create("simple", 180)
        self.assertEqual(profile.Playlist(path).docs["dashboard.yaml"][1]["rotation"], 180)
        self.assertFalse(onboard.needed())
        before = path.read_bytes()
        self.assertEqual(onboard.create("simple", 90), path)
        self.assertEqual(path.read_bytes(), before)
        path.unlink()
        onboard.create("simple", 270)
        self.assertTrue(path.with_name("dashboard-2.yaml").exists())
        path.unlink()
        for bad in (("landscape", 90), ("../x", 0)):
            with self.assertRaises(ValueError):
                onboard.create(*bad)

    def test_service(self):
        onboard.create("simple", 90)
        onboard.enable()
        text = onboard.user_unit().read_text()
        self.assertIn(f'-I "{devices.LAUNCH}" run %E/scry88/dashboard.scryprofile --usb\n', text)
        self.assertNotIn("--port", text)
        self.assertIn("SuccessExitStatus=130", text)
        self.assertEqual([c.args[0] for c in self.control.call_args_list], ["daemon-reload", "enable", "restart"])
        onboard.user_unit().write_text("mine")
        with self.assertRaisesRegex(ValueError, "not created by this setup"):
            onboard.enable()
        self.assertEqual(onboard.user_unit().read_text(), "mine")
        with self.assertRaises(ValueError):
            onboard.unit_text("/opt/50%/launch.py")

    def test_rule_uses_fixed_script(self):
        with (
            patch.object(onboard.shutil, "which", return_value="/usr/bin/pkexec"),
            patch.object(onboard.subprocess, "run") as run,
        ):
            run.return_value.returncode = 0
            onboard.grant_access()
            self.assertEqual(run.call_args.args[0], ["/usr/bin/pkexec", "/bin/sh", "-c", onboard.GRANT])
            self.assertIn(b"uaccess", run.call_args.kwargs["input"])
            run.return_value.returncode = 126
            with self.assertRaisesRegex(ValueError, "not granted"):
                onboard.grant_access()

    def test_dialog(self):
        self.discover.return_value = [("1-3", "/n", "Permission needed")]
        with patch.object(onboard, "rule_installed", return_value=False):
            dialog = Setup()
            self.assertFalse(dialog.allow.isHidden())
            self.discover.return_value = [("1-3", "/n", "Access available")]
            dialog.check()
            self.assertTrue(dialog.allow.isHidden())
        self.assertEqual(dialog.theme.count(), len(onboard.STARTERS))
        dialog.turn.setCurrentIndex(dialog.turn.findData(180))
        self.assertEqual(dialog.theme.count(), len(onboard.STARTERS))
        self.assertFalse(dialog.preview.pixmap().isNull())
        dialog.heat.setCurrentIndex(1)
        self.control.side_effect = ValueError("no bus")
        dialog.finish()
        self.assertEqual(dialog.message.text(), "no bus")
        self.assertFalse(dialog.result())
        self.control.side_effect = None
        dialog.finish()
        self.assertTrue(dialog.result())
        self.assertTrue(units.load()["fahrenheit"])
        self.assertEqual(devices.preferences()["profile"], str(onboard.dashboard()))


class Apply(Base):
    def window(self):
        onboard.create("simple", 90)
        w = Workspace()
        w.reveal("design")

        def close():
            with patch.object(W.QMessageBox, "question", return_value=W.QMessageBox.StandardButton.Discard):
                w.quit()
            w.deleteLater()

        self.addCleanup(close)
        return w

    def test_browser_opens_swaps_without_applying_or_discarding(self):
        from scry88.qt import C
        w = self.window()
        w.reveal("playback")
        w.playback.normal.setValue(33)
        w.reveal("design")
        before = w.editor.snapshot()

        def choose_swaps():
            dialog = W.QApplication.activeModalWidget()
            for button in dialog.findChildren(W.QPushButton):
                if button.text() == "Sensor swaps":
                    button.click()
                    return
            dialog.reject()

        C.QTimer.singleShot(0, choose_swaps)
        w.editor.browser()
        self.assertEqual(w.tabs.currentIndex(), 1)
        self.assertEqual(w.playback.tabs.currentIndex(), 2)
        self.assertEqual(w.playback.normal.value(), 33)
        self.assertEqual(w.editor.snapshot(), before)
        self.assertEqual(profile.read(onboard.dashboard())["brightness"], 70)

    def test_same_page_reloads(self):
        self.live.return_value = (456, str(onboard.dashboard()), "1-3")
        w = self.window()
        w.editor.add()
        with patch.object(service, "send") as send:
            w.editor.save_and_apply()
            send.assert_called_once_with(456, "reload")
        self.assertEqual(theme.read(w.editor.layout_path), w.editor.doc)

    def test_new_design(self):
        self.live.return_value = (456, str(onboard.dashboard()), "1-3")
        w = self.window()
        elsewhere = self.root / "other"
        elsewhere.mkdir()
        theme.write(elsewhere / "party.yaml", theme.read("examples/portrait.yaml"))
        w.reveal("design", elsewhere / "party.yaml")
        with patch.object(service, "send") as send:
            for answer, pages in ((None, ["dashboard.yaml"]), ("add", ["dashboard.yaml", "party.yaml"])):
                with patch.object(w, "placement", return_value=answer):
                    w.apply_design()
                plan = profile.read(onboard.dashboard())
                self.assertEqual([p["layout"] for p in plan["pages"]], pages)
            send.assert_called_once()
        self.assertEqual(Path(w.editor.layout_path).parent, onboard.dashboard().parent)
        profile.Playlist(onboard.dashboard())

    def test_unsaved_playback_is_kept(self):
        w = self.window()
        w.reveal("playback")
        w.playback.normal.setValue(33)
        w.reveal("design")
        with patch.object(W.QMessageBox, "warning") as warn:
            w.apply_design()
            warn.assert_called_once()
        self.assertEqual(profile.read(onboard.dashboard())["brightness"], 70)


class Finding(Base):
    def test_follows_a_moved_panel(self):
        path = onboard.create("simple", 90)
        one, two = MagicMock(port="1-3", serial="test-1"), MagicMock(port="1-4", serial="test-1")
        for panel in (one, two):
            panel.__enter__.return_value = panel
        one.frame.side_effect = RuntimeError("unplugged")
        gone = RuntimeError("No panel found")
        with (
            patch.object(lianli, "Panel", side_effect=[one, gone, gone, gone, two]) as factory,
            patch.object(runtime.time, "sleep"),
        ):
            runtime.run(path, usb=True, frames=1)
        self.assertEqual([c.args[0] for c in factory.call_args_list], [None, "1-3", "1-3", "1-3", None])

    def test_reconnect_without_serial_never_widens_search(self):
        path = onboard.create("simple", 90)
        one, two = (MagicMock(port="1-3", serial=None) for _ in range(2))
        for panel in (one, two):
            panel.__enter__.return_value = panel
        one.frame.side_effect = OSError("disconnected")
        sleep, wait = waits.own()
        with (
            patch.object(lianli, "Panel", side_effect=[one] + [PermissionError()] * 7 + [two]) as factory,
            patch.object(runtime.time, "sleep", sleep),
        ):
            runtime.run(path, usb=True, frames=1)
        self.assertEqual([c.args[0] for c in factory.call_args_list], [None] + ["1-3"] * 8)
        self.assertEqual([c.args[0] for c in wait.call_args_list], [1, 2, 4, 8, 16, 30, 30, 30])

    def test_other_serial_is_rejected_before_claim(self):
        path = onboard.create("simple", 90)
        one, wrong, two = (MagicMock(port="1-3", serial=k) for k in ("a", "b", "a"))
        for panel in (one, wrong, two):
            panel.__enter__.return_value = panel
        one.frame.side_effect = OSError("disconnected")
        with (
            patch.object(lianli, "Panel", side_effect=[one, wrong, two]),
            patch.object(runtime.time, "sleep"),
        ):
            runtime.run(path, usb=True, frames=1)
        wrong.__enter__.assert_not_called()
        two.frame.assert_called_once()

    def test_explicit_port_is_respected(self):
        path = onboard.create("simple", 90)
        good = MagicMock(port="1-3")
        good.__enter__.return_value = good
        gone = RuntimeError("No panel found")
        with (
            patch.object(lianli, "Panel", side_effect=[gone] * 5 + [good]) as factory,
            patch.object(runtime.time, "sleep"),
        ):
            runtime.run(path, usb=True, port="1-3", frames=1)
        self.assertEqual({c.args[0] for c in factory.call_args_list}, {"1-3"})

    def test_port_from_open_device(self):
        node = self.root / "node"
        node.touch()
        self.discover.return_value = [("1-3", str(node), "Access available")]
        self.assertEqual(service.port(os.getpid()), service.SEARCHING)
        with node.open():
            self.assertEqual(service.port(os.getpid()), "1-3")
