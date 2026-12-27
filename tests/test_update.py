"""A window that is older than the installed program says so."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import application, devices, onboard, service
from tests.test_alerting import Base


class Update(Base):
    def setUp(self):
        super().setUp()
        for thing, name, value in ((onboard, "control", ""), (service, "active", None), (devices, "discover", [])):
            patcher = patch.object(thing, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.folder = self.root / "new"
        self.folder.mkdir()
        (self.folder / "launch.py").touch()
        (self.folder / "__init__.py").write_text("1")
        (self.root / "scry88-link").symlink_to(self.folder / "launch.py")
        argv = patch.object(application.sys, "argv", [str(self.root / "scry88-link")])
        argv.start()
        self.addCleanup(argv.stop)
        self.w = application.Workspace()
        self.w.pulse.stop()
        self.addCleanup(self.w.manager.icon.hide)

    def ticks(self):
        for _ in range(5):
            self.w.look_for_update()
        return not self.w.newer.isHidden()

    def test_button_appears_only_for_a_new_version(self):
        self.assertFalse(self.ticks())
        (self.folder / "__init__.py").unlink()
        self.assertFalse(self.ticks(), "In the middle of an update")
        (self.folder / "__init__.py").write_text("2")
        self.assertTrue(self.ticks())

    def test_restart_can_be_cancelled(self):
        self.w.reveal("playback")
        with patch.object(self.w.playback, "confirm", return_value=False):
            self.w.restart()
        self.assertEqual((self.w.again, self.w.exiting), (False, False))
        with patch.object(application.W.QApplication, "quit") as leave:
            self.w.restart()
            leave.assert_called_once()
        self.assertTrue(self.w.again)

    def test_starts_the_installed_program(self):
        with patch.object(application, "start", return_value=True), patch.object(application.os, "execv") as go:
            application.run()
            self.assertEqual(go.call_args[0][1][1:], ["-I", str(self.root / "scry88-link"), "design"])
        with patch.object(application, "start", return_value=0), patch.object(application.os, "execv") as go:
            self.assertEqual(application.run(), 0)
            go.assert_not_called()


class Outdated(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.marker = self.root / "workspace.lock"
        self.link = self.root / "launcher"
        self.link.touch()
        argv = patch.object(application.sys, "argv", [str(self.link)])
        argv.start()
        self.addCleanup(argv.stop)
        self.fd = os.open(self.marker, os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, self.fd)
        # Stays until the test ends it, however slow this computer is.
        code = "import fcntl,os,sys;f=os.open(sys.argv[1],os.O_RDWR);fcntl.flock(f,fcntl.LOCK_EX);print('ready',flush=True);sys.stdin.read()"
        self.old = subprocess.Popen([sys.executable, "-c", code, str(self.marker), "scry88"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.old.stdin.close)
        self.addCleanup(self.old.stdout.close)
        self.addCleanup(self.old.wait)
        self.addCleanup(self.old.kill)
        self.old.stdout.readline()

    def answer(self, label):
        app = application.W.QApplication.instance() or application.W.QApplication([])

        def press():
            box = app.activeModalWidget()
            next(b for b in box.buttons() if b.text() == label).click()

        application.C.QTimer.singleShot(50, press)
        return application.replace_old(self.marker, self.fd)

    def test_finds_who_has_it_open(self):
        self.assertEqual(application.holder(self.marker)[0], self.old.pid)
        self.assertIsNone(application.holder(self.link))

    def test_same_version_is_left_alone(self):
        pid, ticks, _ = application.holder(self.marker)
        with patch.object(application, "holder", return_value=(pid, ticks, time.time() + 60)):
            self.assertIsNone(application.outdated(self.marker))
            self.assertFalse(application.replace_old(self.marker, self.fd))

    def test_ends_only_after_a_yes(self):
        time.sleep(1.1)
        self.link.unlink()
        self.link.symlink_to("new")
        self.assertFalse(self.answer("Show the old window"))
        self.assertIsNone(self.old.poll())
        self.assertTrue(self.answer("Open the new version"))
        self.assertEqual(self.old.wait(timeout=5), -15)


if __name__ == "__main__":
    unittest.main()
