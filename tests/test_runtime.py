import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import designer, media, playback, profile, runtime, theme

sys.path.insert(0, str(Path(__file__).parent))
import waits


class Runtime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        # The real tool waits in its own thread, which patched sleep calls would also count.
        tool = patch("scry88.sensors.NVIDIA", self.root / "none")
        tool.start()
        self.addCleanup(tool.stop)
        self.file = self.root / "day.scryprofile"
        self.plan = profile.read("examples/day.scryprofile")
        for name in ("landscape.yaml", "styled-16.yaml"):
            theme.write(self.root / name, theme.read("examples/" + name))
        self.plan["schedule"][0]["days"] = ["Sun"]
        self.plan["remap"] = {"cpu": "cpu2"}
        theme.write_yaml(self.file, self.plan)

    def test_week_boundary(self):
        p = profile.Playlist(self.file)
        self.assertEqual(p.docs["landscape.yaml"][1]["widgets"][1]["source"], "cpu2")
        self.assertEqual(
            theme.read(self.root / "landscape.yaml")["widgets"][1]["source"], "cpu"
        )
        day = datetime(2026, 12, 27, 21)
        self.assertEqual(p.pick(day, 0), "landscape.yaml")
        self.assertEqual(p.pick(day, 15), "styled-16.yaml")
        self.assertEqual(p.pick(day.replace(hour=22), 16), "landscape.yaml")
        self.assertEqual(p.pick(datetime(2026, 12, 28, 6, 59), 150), "landscape.yaml")
        self.assertEqual(p.pick(datetime(2026, 12, 28, 7), 151), "landscape.yaml")
        self.assertEqual(p.pick(datetime(2026, 12, 28, 7, 1), 166), "styled-16.yaml")

    def test_invalid(self):
        for key, value in (
            ("pages", []),
            ("remap", {"cpu": "bad"}),
            ("pages", [dict(layout="../secret.yaml", seconds=2)]),
            ("pages", [dict(layout="x.yaml", seconds=True)]),
            ("usb", True),
        ):
            with self.assertRaises(ValueError):
                profile.validate({**self.plan, key: value})
        self.plan["schedule"].append(
            dict(days=["Mon"], layout="landscape.yaml", start="06:59", end="10:00")
        )
        with self.assertRaisesRegex(ValueError, "overlap"):
            profile.validate(self.plan)

    def test_reconnect(self):
        one, two = MagicMock(), MagicMock()
        one.port = two.port = "2-4"
        for panel in (one, two):
            panel.__enter__.return_value = panel
        one.frame.side_effect = RuntimeError("disconnect")
        sleep, wait = waits.own()
        with (
            patch(
                "scry88.lianli.Panel", side_effect=[one, FileNotFoundError(), two]
            ) as factory,
            patch("scry88.runtime.time.sleep", sleep),
        ):
            self.assertEqual(runtime.run(self.file, usb=True, frames=1), 0)
        self.assertEqual(
            [x.args[0] for x in factory.call_args_list], [None, "2-4", "2-4"]
        )
        self.assertEqual([x.args[0] for x in wait.call_args_list], [1, 2])
        for panel in (one, two):
            panel.start.assert_called_once()
            panel.frame.assert_called_once()
            panel.__exit__.assert_called_once()

    def test_refresh_breaks_retry_wait_and_reopens_with_fresh_samples(self):
        one, two = (MagicMock(port="2-4", serial=None) for _ in range(2))
        for panel in (one, two):
            panel.__enter__.return_value = panel
        one.frame.side_effect = OSError("lost")
        control = MagicMock(reload=False, override=None, request="01234567")
        def refresh():
            if control.poll.call_count == 2:
                control.reload = True
        control.poll.side_effect = refresh
        sleep, wait = waits.own()
        with (
            patch("scry88.lianli.Panel", side_effect=[one, two]),
            patch.object(runtime.time, "sleep", sleep),
            patch.object(runtime.render, "Sensors", wraps=runtime.render.Sensors) as samples,
        ):
            runtime.run(self.file, usb=True, frames=1, controls=control)
        wait.assert_not_called()
        self.assertEqual(samples.call_count, 2)
        one.__exit__.assert_called_once()
        two.frame.assert_called_once()
        self.assertEqual(control.status.call_args.args[0]["request"], "01234567")

    def test_simulation(self):
        output = self.root / "latest.png"
        with patch("scry88.lianli.Panel") as panel:
            runtime.run(self.file, frames=1, output=output)
            panel.assert_not_called()
        self.assertTrue(output.read_bytes().startswith(b"\x89PNG"))

    def test_still(self):
        doc = theme.read(self.root / "landscape.yaml")
        sensor = MagicMock()
        sensor.sample.side_effect = lambda wanted: {"cpu": 30}
        with patch.object(
            media, "load_binding", return_value=("/missing.png", media.Crop())
        ):
            p = runtime.Page(self.file, doc)
        self.assertIsNotNone(p.frame(sensor, 0))
        self.assertIsNone(p.frame(sensor, 0.5))
        self.assertIsNone(p.frame(sensor, 1))
        self.assertEqual(sensor.sample.call_count, 2)
        p.close()

    def test_restricted_worker(self):
        code = """
from scry88._decoder import confine
import ctypes,os,resource,signal,socket,sys
libc=ctypes.CDLL(None,use_errno=True)
def signal_parent():
    if libc.sigqueue(os.getppid(),0,None)<0: raise OSError(ctypes.get_errno(),"")
confine()
resource.setrlimit(resource.RLIMIT_NOFILE,(32,32))
own=os.getppid()
for op in (lambda:open(sys.argv[1],"rb"),lambda:open(sys.argv[2],"wb"),socket.socket,
    lambda:os.chmod(sys.argv[1],0o600),lambda:os.utime(sys.argv[1]),lambda:os.setxattr(sys.argv[1],"user.a",b"b"),
    lambda:resource.prlimit(own,resource.RLIMIT_NOFILE),lambda:os.setpriority(os.PRIO_PROCESS,0,5),
    lambda:os.sched_setaffinity(0,{0}),lambda:os.pidfd_open(own),signal_parent):
    try: op()
    except PermissionError: continue
    raise AssertionError("operation unexpectedly allowed")
"""
        subprocess.run(
            [sys.executable, "-c", code, str(self.file), str(self.root / "sentinel")],
            check=True,
            timeout=6,
        )

    def test_profile_editor(self):
        app = designer.W.QApplication.instance() or designer.W.QApplication([])
        e = designer.Editor(theme.read(self.root / "landscape.yaml"))
        try:
            dlg = playback.Playback(e)
            dlg.populate(self.plan, self.file)
            self.assertEqual(dlg.check(), self.plan)
            dlg.move(-1)
            self.assertEqual(dlg.check()["pages"][0], self.plan["pages"][1])
            with patch.object(
                designer.W.QMessageBox,
                "question",
                return_value=designer.W.QMessageBox.StandardButton.Cancel,
            ):
                self.assertFalse(dlg.confirm())
            dlg.move(1)
            dlg.reject()
        finally:
            e.close()
            app.processEvents()

    def test_idle_keepalive(self):
        panel = MagicMock()
        panel.__enter__.return_value = panel
        with (
            patch("scry88.lianli.Panel", return_value=panel),
            patch("scry88.runtime.time.sleep"),
            patch("scry88.runtime.time.monotonic", side_effect=[1, 1, 1, 2, 2, 11]),
            patch("scry88.runtime.render.Sensors") as sensors,
        ):
            sensors.return_value.sample.side_effect = lambda wanted: {"cpu2": 22}
            runtime.run(self.file, usb=True, frames=3)
        self.assertEqual(panel.frame.call_count, 2)
        self.assertIs(
            panel.frame.call_args_list[0].args[0], panel.frame.call_args_list[1].args[0]
        )

    def test_decoder_dies(self):
        import time

        from PIL import Image

        wall = self.root / "loop.gif"
        a, b = [Image.new("RGB", (48, 48), color) for color in ("red", "blue")]
        a.save(wall, save_all=True, append_images=[b], duration=80, loop=0)
        media.save_binding(self.file, wall, media.Crop())
        p = runtime.Page(self.file, theme.read(self.root / "landscape.yaml"))
        self.addCleanup(p.close)
        self.assertIsNotNone(p.source)
        p.source.proc.kill()
        p.source.thread.join(2)
        self.assertTrue(p.source.error)
        sensor = MagicMock()
        sensor.sample.return_value = {}
        self.assertIsNotNone(p.frame(sensor, time.monotonic()))
        self.assertIsNone(p.source)

    def test_reload_rejected(self):
        import signal

        def change(seconds):
            self.file.write_text("broken: true")
            signal.raise_signal(signal.SIGHUP)

        with (
            patch("scry88.runtime.time.sleep", side_effect=change),
            patch("scry88.runtime.log") as log,
        ):
            self.assertEqual(runtime.run(self.file, frames=2), 0)
        self.assertIn("Reload rejected", str(log.call_args_list))

    def test_scheduled_library_theme(self):
        from scry88 import library

        app = designer.W.QApplication.instance() or designer.W.QApplication([])
        e = designer.Editor(theme.read(self.root / "landscape.yaml"))
        try:
            with patch.dict(os.environ, XDG_DATA_HOME=str(self.root)):
                path = library.save_copy("Home", e.doc)
                dlg = playback.Playback(e)
                with patch.object(
                    designer.W.QInputDialog, "getItem", return_value=(path.name, True)
                ):
                    dlg.add_theme(0)
                    dlg.add_theme(1)
                self.assertEqual(dlg.check()["schedule"][0]["layout"], "Home.yaml")
                dlg.populate({"pages": []}, None)
                dlg.reject()
        finally:
            e.close()
            app.processEvents()
