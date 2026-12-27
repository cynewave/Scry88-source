import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import devices, onboard, service, theme
from scry88.application import Workspace, W


class Application(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                XDG_CONFIG_HOME=str(self.root),
                XDG_RUNTIME_DIR=str(self.root),
                XDG_STATE_HOME=str(self.root),
            )
        )
        self.enterContext(patch.object(onboard, "state", return_value=(False, False)))
        self.enterContext(
            patch.object(
                devices, "discover", return_value=[("1-3", "test", "Interface in use")]
            )
        )
        self.active = self.enterContext(
            patch.object(service, "active", return_value=None)
        )
        self.layout = self.root / "page.yaml"
        self.plan = self.root / "display.scryprofile"
        theme.write(self.layout, theme.read("examples/portrait.yaml"))
        theme.write_yaml(
            self.plan,
            dict(version=1, pages=[dict(layout=self.layout.name, seconds=10)]),
        )
        devices.remember(self.plan, "")

    def window(self):
        window = Workspace()

        def close():
            with patch.object(
                W.QMessageBox,
                "question",
                return_value=W.QMessageBox.StandardButton.Discard,
            ):
                window.quit()
            window.deleteLater()

        self.addCleanup(close)
        return window

    def test_navigation_and_drafts(self):
        w = self.window()
        w.reveal("design")
        e = w.editor
        self.assertEqual(e.layout_path, str(self.layout))
        w.reveal("playback")
        self.assertFalse(e.timer.isActive())
        p = w.playback
        self.assertTrue(p.isVisible())
        self.assertIs(p.window(), w)
        w.add_design()
        self.assertEqual(p.tables[0].rowCount(), 2)
        p.tables[0].selectRow(0)
        w.edit_page()
        self.assertTrue(e.timer.isActive())
        e.add()
        w.reveal("manager")
        self.assertTrue(w.manager.isVisible())
        self.assertIs(w.manager.window(), w)
        w.manager.navigate("design")
        self.assertIs(e, w.editor)
        self.assertEqual(len(e.doc["widgets"]), 5)
        self.assertIs(p, w.playback)
        with patch.object(
            W.QMessageBox, "question", return_value=W.QMessageBox.StandardButton.Cancel
        ):
            w.quit()
        self.assertTrue(w.isVisible())
        self.assertFalse(e._closed)
        with patch.object(p, "save_now") as save:
            w.use_profile()
        save.assert_called_once()
        self.assertNotEqual(p.collect(), p.saved, "Saving was cancelled, so nothing went on")

    def test_live_service_does_not_claim_usb(self):
        self.active.return_value = (456, str(self.plan), "1-3")
        w = self.window()
        w.reveal("manager")
        m = w.manager
        self.assertIsNone(w.editor)
        self.assertTrue(m.attached())
        self.assertFalse(m.start_button.isEnabled())
        self.assertFalse(m.stop_button.isEnabled())
        with (
            patch.object(service, "send") as send,
            patch.object(m.child, "start") as start,
        ):
            m.start()
            start.assert_not_called()
            m.reload_button.click()
            send.assert_called_once_with(456, "reload")
        w.edit_profile()
        with patch.object(service, "send") as send:
            w.use_profile()
        send.assert_called_once_with(456, "reload")
        self.assertTrue(m.attached())
        m.outputs.setCurrentIndex(m.outputs.findData(""))
        self.assertTrue(m.start_button.isEnabled())
        self.assertFalse(m.reload_button.isEnabled())

    def test_service_protocol(self):
        ch = service.Channel()
        self.addCleanup(ch.close)
        self.assertTrue(service.valid(ch.path.lstat()))
        for value, level in [("45", 45), ("0", 0), ("auto", None)]:
            service.send(os.getpid(), value)
            ch.poll()
            self.assertEqual(ch.override, level)
        with self.assertRaises(ValueError):
            service.send(os.getpid(), "stop")
        os.write(ch.fd, b"stop\n999\ninvalid\n")
        ch.poll()
        self.assertIsNone(ch.override)
        service.send(os.getpid(), "reload")
        ch.poll()
        self.assertTrue(ch.reload)
