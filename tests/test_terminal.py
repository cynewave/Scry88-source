import json
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import console, designer, lock, panels, privacy, render, runtime, terminal, theme
from scry88.qt import C, G, W


def spin(app, check, seconds=6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if check():
            return True
        time.sleep(0.01)
    return False


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(
            patch.dict(os.environ, XDG_RUNTIME_DIR=folder.name, HOME=folder.name)
        )
        self.file = Path(folder.name) / "scry88/terminal.json"
        self.doc = theme.read("examples/landscape.yaml")
        self.doc["widgets"] = []
        self.w = panels.build("terminal", designer.Editor(self.doc))
        self.doc["widgets"] = [self.w]
        theme.validate(self.doc)

    def put(self, mode=0o600, **change):
        self.file.parent.mkdir(exist_ok=True, mode=0o700)
        lease = self.file.with_suffix(".lease")
        token = "a" * 32
        lease.write_text(
            json.dumps(
                dict(
                    token=token,
                    issued=terminal.boot_time(),
                    slept=terminal.suspend_time(),
                )
            )
        )
        lease.chmod(0o600)
        data = dict(
            token=token,
            pid=os.getpid(),
            start=terminal.identity(os.getpid()),
            cols=20,
            rows=5,
            cursor=[2, 0],
            lines=[[["hi ", 3, "#ff0000", "", 0], ["there", 5, "", "#00ff00", 1]]],
        )
        self.file.unlink(missing_ok=True)
        self.file.write_text(json.dumps({**data, **change}))
        self.file.chmod(mode)


class Display(Base):
    def test_unshared_terminal_is_transparent(self):
        for values in ({}, {"terminal": None}):
            self.assertIsNone(render.tile(self.w, values).getbbox())

    def test_nothing_remains_after_hiding(self):
        layout = self.file.parent.parent / "t.yaml"
        theme.write(layout, self.doc)
        sensors = render.Sensors()

        def page():
            p = runtime.Page(layout, self.doc)
            self.addCleanup(p.close)
            return p

        never = page().frame(sensors, 0).tobytes()
        self.put()
        shown = page()
        self.assertNotEqual(shown.frame(sensors, 0).tobytes(), never)
        self.file.unlink()
        self.assertEqual(shown.frame(sensors, 0.2).tobytes(), never)

    def test_permission_is_required_even_for_cached_text(self):
        feed = terminal.Feed()
        self.put()
        lease = self.file.with_suffix(".lease")
        self.assertIsNotNone(feed.read())
        lease.unlink()
        self.assertIsNone(feed.read())
        for change in (
            {"token": "b" * 32},
            {"issued": None},
            {"issued": terminal.boot_time() + 10},
            {"slept": -20.0},
        ):
            self.put()
            self.assertIsNotNone(feed.read())
            lease.write_text(json.dumps(json.loads(lease.read_text()) | change))
            self.assertIsNone(feed.read())
        self.put()
        lease.chmod(0o644)
        self.assertIsNone(feed.read())
        lease.write_text("broken")
        lease.chmod(0o600)
        self.assertIsNone(feed.read())

    def test_expired_permission_clears_rendered_pixels(self):
        sensors = render.Sensors()
        page = runtime.Page("test.yaml", self.doc)
        self.addCleanup(page.close)
        private = page.frame(sensors, 0).tobytes()
        self.put()
        self.assertNotEqual(page.frame(sensors, 0.2).tobytes(), private)
        slept = terminal.suspend_time()
        with (
            patch.object(
                terminal, "boot_time", return_value=terminal.boot_time() + 3.1
            ),
            patch.object(terminal, "suspend_time", return_value=slept),
        ):
            self.assertEqual(page.frame(sensors, 0.4).tobytes(), private)
            self.assertIsNone(page.values["terminal"])
        self.assertTrue(self.file.exists())

    def test_reads_only_a_safe_screen(self):
        feed = terminal.Feed()
        self.assertIsNone(feed.read())
        self.put()
        screen = feed.read()
        self.assertEqual(screen["lines"][0][1][:3], (3, "there", 5))
        self.assertIs(feed.read(), screen)
        bad = [
            dict(cols=100000),
            dict(rows=True),
            dict(cursor=[0, 9]),
            dict(lines=[[["x\x1b[2J", 5, "", "", 0]]]),
            dict(lines=[[["x" * 30, 30, "", "", 0]]]),
            dict(lines=[[["x", 1, "red", "", 0]]]),
            dict(lines=[[]] * 6),
            dict(lines=[[["x"]]]),
            dict(pid=-1),
            dict(pid=2**22 + 5),
            dict(start=1),
            dict(start=None),
        ]
        for change in bad:
            self.put(**change)
            self.assertIsNone(feed.read(), change)
        self.put(mode=0o644)
        self.assertIsNone(feed.read())
        self.put(extra="x" * terminal.LIMIT)
        self.assertIsNone(feed.read())
        self.put()
        real = self.file.rename(self.file.with_name("real"))
        self.file.symlink_to(real)
        self.assertIsNone(feed.read())

    def test_layout_cannot_carry_a_command(self):
        for extra in ({"command": "id"}, {"style": {"kind": "terminal", "run": "id"}}):
            with self.assertRaises(ValueError):
                theme.validate({**self.doc, "widgets": [{**self.w, **extra}]})
        with self.assertRaises(ValueError):
            theme.validate({**self.doc, "widgets": [dict(self.w, source="cpu")]})
        with patch("subprocess.Popen", side_effect=AssertionError):
            page = runtime.Page("x.yaml", self.doc)
            self.addCleanup(page.close)
            sensors = render.Sensors.__new__(render.Sensors)
            sensors.terminal = terminal.Feed()
            sensors.sample = lambda _: {"terminal": sensors.terminal.read()}
            self.assertIsNotNone(page.frame(sensors, 0))

    def test_panel_follows_typing_without_redrawing_the_rest(self):
        clock = dict(self.w, source="time", y=0, x=1400, width=300, label="T")
        clock["style"] = {**self.w["style"], "kind": "value"}
        self.doc["widgets"].append(clock)
        sensors = render.Sensors.__new__(render.Sensors)
        sensors.terminal = terminal.Feed()
        sensors.sample = lambda _: {"time": "1:00", "terminal": sensors.terminal.read()}
        page = runtime.Page("x.yaml", self.doc)
        self.addCleanup(page.close)
        page.frame(sensors, 0)
        self.assertEqual(page.interval, 1)
        self.put()
        self.assertIsNotNone(page.frame(sensors, 0.1))
        self.assertEqual(page.interval, 1 / 8)
        self.assertIsNone(page.frame(sensors, 0.2))
        self.put(cursor=[4, 0])
        with patch.object(render, "tile", wraps=render.tile) as tile:
            self.assertIsNotNone(page.frame(sensors, 0.3))
            self.assertEqual(
                [c.args[0]["source"] for c in tile.call_args_list], ["terminal"]
            )

    def test_text_fits(self):
        for size in (0, 10, 40):
            self.w["style"]["font_size"] = size
            for box in ((948, 348), (96, 96), (448, 900)):
                self.w["width"], self.w["height"] = box
                cols, rows = terminal.grid(self.w)
                screen = {
                    "cols": cols,
                    "rows": rows,
                    "lines": (((0, "W" * cols, cols, "", "", 0),),) * rows,
                    "cursor": (0, 0),
                }
                tile = render.tile(self.w, {"terminal": screen})
                self.assertEqual(tile.size, box)


@unittest.skipIf(console.pyte is None, "pyte is not installed")
class Shell(Base):
    def test_closing_at_once_never_signals_this_app(self):
        # Until the shell takes the terminal, Linux reports group 0, which means the caller's own.
        heard = []
        old = signal.signal(signal.SIGHUP, lambda *_: heard.append(1))
        self.addCleanup(signal.signal, signal.SIGHUP, old)
        for _ in range(20):
            console.Session(20, 5, command=["/bin/sh"]).close()
        with patch.object(console.os, "tcgetpgrp", return_value=0):
            s = console.Session(20, 5, command=["/bin/sh"])
            self.assertFalse(s.busy())
            s.close()
        self.assertIsNotNone(s.proc.returncode)
        self.assertEqual(heard, [])

    def start(self, *command, size=(40, 8)):
        s = console.Session(*size, command=list(command) or ["/bin/sh"])
        self.assertFalse(s.sharing)
        s.sharing = True
        self.addCleanup(s.close)
        return s

    def text(self, s):
        return "\n".join("".join(r[0] for r in row) for row in s.screen()["lines"])

    def wait(self, s, wanted, seconds=6):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if s.receive() is None or wanted in self.text(s):
                break
            time.sleep(0.01)
        self.assertIn(wanted, self.text(s))

    def feed(self, s, text):
        with patch.object(os, "read", return_value=text.encode()):
            s.receive()

    def test_type_and_show(self):
        s = self.start()
        s.send(b"echo $((40+2))-$TERM; tty\n")
        self.wait(s, "42-xterm-256color")
        self.wait(s, "/dev/pts/")
        s.publish(s.screen())
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        screen = terminal.Feed().read()
        self.assertTrue(any("42-xterm" in r[1] for row in screen["lines"] for r in row))
        self.assertFalse(list(self.file.parent.glob("terminal-*")))
        s.close()
        self.assertIsNone(terminal.Feed().read())
        self.assertIsNotNone(s.proc.poll())

    def test_ctrl_c_works_when_started_by_a_script(self):
        import signal

        old = signal.signal(signal.SIGINT, signal.SIG_IGN)  # As a script does for what it starts with &
        try:
            self.test_interrupt_resize_and_busy()
            self.assertIs(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGINT, old)

    def test_interrupt_resize_and_busy(self):
        s = self.start()
        self.wait(s, "$" if os.getuid() else "#")
        self.assertFalse(s.busy())
        s.send(b"sleep 50\n")
        end = time.monotonic() + 4
        while not s.busy() and time.monotonic() < end:
            s.receive()
            time.sleep(0.01)
        self.assertTrue(s.busy())
        s.send(b"\x03")
        s.resize(50, 12)
        s.send(b"stty size\n")
        self.wait(s, "12 50")

    def test_full_screen_program_restores_text(self):
        s = self.start("/bin/cat")
        self.feed(s, "before\x1b[?1049h\x1b[H\x1b[2Jinside")
        self.assertIn("inside", self.text(s))
        self.assertNotIn("before", self.text(s))
        self.feed(s, "\x1b[?1049l")
        self.assertIn("before", self.text(s))
        self.assertNotIn("inside", self.text(s))

    def test_unusual_output_is_harmless(self):
        s = self.start("/bin/cat")
        self.feed(s, "\x1b[>4;1mplain\x1b[>4")
        self.feed(s, ";2m \x1bP+q544e\x1b\\ok")
        screen = s.screen()
        self.assertIn("plain ok", self.text(s))
        self.assertFalse(any(r[4] for row in screen["lines"] for r in row))
        for text in (
            "\x1b[999999;999999H",
            "\x1b[1;2;3;4;5;6r",
            "\x1b[38;2;1m",
            "\x1b[?25l\x1b[38;5;208mor\x1b[7mange\x1b[0m",
            "日本語 e\u0301 \ue0b0 \u200d\x00",
            "\x1b]0;title\x07",
            "\x1b" * 50,
        ):
            self.feed(s, text)
            s.publish(s.screen())
            self.assertIsNotNone(terminal.Feed().read(), repr(text))
        import random

        noise = random.Random(4)
        for _ in range(150):
            self.feed(
                s,
                "".join(
                    noise.choice("\x1b[]?;>0123mHJKLrhlPX(\\\n日a") for _ in range(60)
                ),
            )
            s.publish(s.screen())
            self.assertIsNotNone(terminal.Feed().read())

    def turn(self, c, answer):
        """Let the desktop answer once, then let the window react."""
        self.answer = answer
        self.clock += 100
        c.lock.poll(self.clock)
        c.follow_lock()

    def sharing_console(self):
        c = console.Console(lambda: (30, 6), lambda: None)
        self.addCleanup(c.stop)
        self.clock = 0
        probe = lock.Lock([lambda: (lambda: None, lambda: self.answer)])
        with patch.object(console, "shell", return_value="/bin/sh"):
            c.start()
        with (
            patch.object(console, "Lock", return_value=probe),
            patch.object(probe, "begin", return_value=probe),
        ):
            c.share.setChecked(True)
        self.turn(c, False)
        return c

    def test_locked_terminal_stays_only_if_allowed(self):
        c = self.sharing_console()
        self.addCleanup(lambda: privacy.path().unlink(missing_ok=True))
        feed = terminal.Feed()
        privacy.change(terminal=True)
        self.turn(c, True)
        self.assertIsNotNone(feed.read())
        self.assertIn("as you chose", c.note.text())
        self.turn(c, MagicMock(__bool__=MagicMock(side_effect=TimeoutError)))
        self.assertIsNone(c.lock.state())
        self.assertIsNone(feed.read(), "Never without a clear answer")
        self.turn(c, True)
        self.assertIsNotNone(feed.read())
        privacy.change(locked=True, lock_show="off")
        c.follow_lock()
        self.assertIsNone(feed.read(), "The panel would not show it")
        privacy.change(lock_show="clock")
        c.follow_lock()
        self.assertIsNotNone(feed.read(), "Beside the clock")
        privacy.change(now=True)
        c.follow_lock()
        self.assertIsNone(feed.read(), "Hidden by hand")
        privacy.change(now=False)
        privacy.change(lock_show="rules")
        c.follow_lock()
        self.assertIsNotNone(feed.read())
        privacy.change(terminal=False)
        c.follow_lock()
        self.assertIsNone(feed.read(), "Taken back while locked")
        privacy.change(terminal=True)
        c.follow_lock()
        self.assertIsNotNone(feed.read())
        privacy.path().write_text("damaged")
        c.follow_lock()
        self.assertIsNone(feed.read())
        privacy.path().unlink()
        self.turn(c, False)
        c.share.setChecked(False)
        privacy.change(terminal=True)
        self.turn(c, True) if c.lock else None
        self.assertIsNone(feed.read(), "Sharing itself still decides")

    def test_text_reaches_the_panel_picture_while_locked(self):
        """The window, the permission, the panel's own filter and the drawing together."""
        self.addCleanup(lambda: privacy.path().unlink(missing_ok=True))
        c = self.sharing_console()
        c.session.send(b"echo WWWWWWWWWWWW\n")
        self.assertTrue(spin(self.app, lambda: str(c.session.screen()["lines"]).count("WWWWWWWWWWWW") > 1))
        watch = MagicMock(ready=True)
        watch.begin.return_value = watch
        watch.state.return_value = True
        feed = terminal.Feed()
        sensors = MagicMock(names={}, terminal=feed)
        sensors.sample = lambda wanted: {"terminal": feed.read()} if "terminal" in wanted else {}

        self.w.update(x=960, y=0, width=960, height=480)
        place = 960, 0, 1920, 480

        def drawn():
            self.turn(c, True)
            _, rules = privacy.Keeper(lambda: watch).look()
            page = runtime.Page(Path("examples/landscape.yaml"), privacy.view(self.doc, rules), wallpaper=False)
            try:
                picture = page.frame(sensors, 0).convert("L")
                return sum(picture.crop(place).histogram()[140:])
            finally:
                page.close()

        self.w["visible"] = {"when": "locked", "invert": True}
        for show in ("rules", "widgets", "clock"):
            privacy.change(locked=True, lock_show=show, terminal=False)
            before = drawn()
            privacy.change(terminal=True)
            self.assertGreater(drawn(), before + 500, show)

    def test_failed_update_revokes_old_text_until_fresh_publish(self):
        c = self.sharing_console()
        feed = terminal.Feed()
        self.assertIsNotNone(feed.read())
        old = c.session.token
        with patch.object(console.devices, "save", side_effect=OSError("full")):
            c.session.dirty = True
            c.show_screen()
            c.follow_lock()
            self.assertIsNone(feed.read())
            self.assertIn("Retrying", c.note.text())
            self.assertIsNone(c.session.token)
        c.check()
        self.assertIsNotNone(feed.read())
        self.assertNotEqual(old, c.session.token)
        self.assertIn("Showing", c.note.text())

    def test_idle_retry_after_update_and_cleanup_both_fail(self):
        c = self.sharing_console()
        old = c.session.token
        with (
            patch.object(Path, "unlink", side_effect=PermissionError("busy")),
            patch.object(console.devices, "save", side_effect=OSError("full")),
        ):
            c.session.dirty = True
            c.show_screen()
            c.check()
            self.assertIn("unconfirmed", c.note.text())
        c.retry_cleanup()
        c.check()
        self.assertIsNotNone(terminal.Feed().read())
        self.assertNotEqual(c.session.token, old)

    def test_failed_renewal_and_lease_removal(self):
        c = self.sharing_console()
        feed = terminal.Feed()
        self.assertIsNotNone(feed.read())
        lease = self.file.with_suffix(".lease")
        unlink = Path.unlink

        def fail(path, *args, **kwargs):
            if path == lease:
                raise PermissionError("busy")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", fail), patch.object(
            console.devices, "save", side_effect=OSError("full")
        ):
            c.session.renewed -= 2
            c.follow_lock()
            self.assertIsNone(feed.read())
            self.assertTrue(lease.exists())
            self.assertFalse(self.file.exists())
            self.assertIn("unconfirmed", c.note.text())
            self.turn(c, True)
        c.retry_cleanup()
        c.check()
        self.assertFalse(lease.exists())
        self.assertIsNone(feed.read())
        self.assertIn("Hidden", c.note.text())

    def test_idle_refresh_and_recovery_after_failed_removal(self):
        c = self.sharing_console()
        feed = terminal.Feed()
        self.assertIsNotNone(feed.read())
        stamp = self.file.stat().st_mtime_ns
        token = c.session.token
        c.session.renewed -= 2
        c.follow_lock()
        self.assertEqual(stamp, self.file.stat().st_mtime_ns)
        self.assertIsNotNone(feed.read())
        unlink = Path.unlink

        def fail(path, *args, **kwargs):
            if path == self.file:
                raise PermissionError("busy")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", fail):
            self.turn(c, True)
            self.assertTrue(self.file.exists())
            self.assertIsNone(feed.read())
            self.assertIn("unconfirmed", c.note.text())
            self.assertTrue(c.cleanup.isActive())
        self.assertTrue(
            spin(
                self.app,
                lambda: c.pending_cleanup is None and not self.file.exists(),
                2,
            )
        )
        self.assertIn("Hidden", c.note.text())
        self.turn(c, False)
        self.assertNotEqual(token, c.session.token)
        self.assertIsNotNone(feed.read())
        with patch.object(Path, "unlink", side_effect=PermissionError("busy")):
            c.share.setChecked(False)
            c.retry_cleanup()
            self.assertIn("unconfirmed", c.note.text())
            slept = terminal.suspend_time()
            with (
                patch.object(
                    terminal, "boot_time", return_value=terminal.boot_time() + 4
                ),
                patch.object(terminal, "suspend_time", return_value=slept),
            ):
                self.assertIsNone(feed.read())
        c.retry_cleanup()
        self.assertFalse(self.file.exists())
        self.assertEqual(c.note.text(), "Private")

    def test_without_lock_detection(self):
        self.enterContext(patch.object(lock, "SAVERS", ()))
        self.enterContext(patch.object(lock, "login", side_effect=OSError))
        choice = W.QMessageBox.StandardButton
        c = console.Console(lambda: (20, 5), lambda: None)
        self.addCleanup(c.stop)
        with patch.object(console, "shell", return_value="/bin/sh"):
            c.start()
        for reply in (choice.Cancel, choice.Yes):
            with patch.object(W.QMessageBox, "question", return_value=reply) as ask:
                c.share.setChecked(True)
                self.assertFalse(self.file.exists())
                spin(self.app, lambda: ask.called)
                spin(self.app, lambda: False, 0.5)
            ask.assert_called_once()
            self.assertEqual(c.share.isChecked(), reply == choice.Yes)
            self.assertEqual(self.file.exists(), reply == choice.Yes)
        self.assertIn("also while", c.note.text())

    @staticmethod
    def proven(begin):
        """A desktop whose session service has reported a lock before."""
        def start(source, *args):
            begin(source, *args)
            source.proven = True
        return start

    def test_window(self):
        self.clock = 0

        def respond():
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        idle = patch.object(lock.Lock, "begin", lambda self: self)
        self.enterContext(idle)
        self.enterContext(patch.object(lock, "SAVERS", ()))
        self.enterContext(patch.object(lock, "login", lambda: (lambda: None, respond)))
        self.enterContext(patch.object(lock.Source, "__init__", self.proven(lock.Source.__init__)))
        size = [40, 8]
        left = []
        c = console.Console(lambda: size, lambda: left.append(1))
        self.addCleanup(c.stop)
        with patch.object(console, "shell", return_value="/bin/sh"):
            c.start()
        c.show()
        v = c.view

        def screen():
            return "".join(r[0] for row in v.data["lines"] for r in row)

        def key(code, text="", mods=C.Qt.KeyboardModifier.NoModifier):
            v.keyPressEvent(G.QKeyEvent(C.QEvent.Type.KeyPress, code, mods, text))

        for letter in "echo ab$((1+1))":
            key(0, letter)
        key(C.Qt.Key.Key_Return)
        self.assertTrue(spin(self.app, lambda: "ab2" in screen()), screen())
        # Nothing leaves the window until the user says so.
        self.assertFalse(self.file.exists())
        self.assertEqual(c.note.text(), "Private")
        told = []
        c.sharing.connect(told.append)
        c.share.setChecked(True)
        self.assertFalse(self.file.exists(), "not before the lock is checked")
        self.assertIn("Checking", c.note.text())
        self.turn(c, False)
        self.assertTrue(self.file.exists())
        self.assertIsNotNone(terminal.Feed().read())
        # Locked, no answer, locked again: never shown until surely unlocked.
        for answer in (True, TimeoutError(), True, TimeoutError()):
            self.turn(c, answer)
            self.assertFalse(self.file.exists(), answer)
            self.assertIn("Hidden", c.note.text())
        c.session.send(b"echo still$((3+3))\n")
        self.assertTrue(spin(self.app, lambda: "still6" in screen()))
        self.assertFalse(self.file.exists(), "new output stays hidden")
        self.turn(c, False)
        self.assertTrue(self.file.exists())
        self.assertEqual(told, [True])
        # Pasted text cannot end the paste early or press keys.
        c.session.emulator.mode.add(2004 << 5)
        with patch.object(c.session, "send") as send:
            v.paste("a\x1b[201~b\nc\x03\x9b")
            send.assert_called_with(b"\x1b[200~a[201~b\rc\x1b[201~")
            key(C.Qt.Key.Key_C, "\x03", C.Qt.KeyboardModifier.ControlModifier)
            send.assert_called_with(b"\x03")
            key(C.Qt.Key.Key_Up)
            send.assert_called_with(b"\x1b[A")
        v.anchor, v.head = (0, 0), (0, 5)
        self.assertEqual(len(v.text()), len(v.text().rstrip()))
        v.grab()
        c.share.setChecked(False)
        self.assertFalse(self.file.exists())
        c.share.setChecked(True)
        self.turn(c, False)
        self.assertTrue(self.file.exists())
        size[:] = 60, 12
        c.check()
        self.assertEqual((v.data["cols"], v.data["rows"]), (60, 12))
        c.keep.setChecked(True)
        c.close()
        self.assertTrue(self.file.exists(), "kept by choice")
        c.keep.setChecked(False)
        c.close()
        self.assertFalse(self.file.exists(), "closing hides it")
        self.assertFalse(c.share.isChecked())
        self.assertEqual(left, [1, 1])
        self.assertIsNotNone(c.session)
        c.share.setChecked(True)
        with (
            patch.object(c.session, "busy", return_value=True),
            patch.object(
                W.QMessageBox,
                "question",
                return_value=W.QMessageBox.StandardButton.Cancel,
            ),
        ):
            self.assertFalse(c.allowed("Quit"))
        c.session.send(b"exit\n")
        self.assertTrue(spin(self.app, lambda: c.session is None))
        self.assertFalse(self.file.exists())
        with patch.object(console, "shell", return_value="/bin/sh"):
            c.start()
        self.assertFalse(c.share.isChecked(), "a new shell starts private")

    def test_main_window_owns_the_terminal(self):
        from scry88 import service
        from scry88.application import Workspace

        config = patch.dict(os.environ, XDG_CONFIG_HOME=os.environ["HOME"])
        with config, patch.object(service, "active", return_value=None):
            window = Workspace()
            window.reveal("design")
            e = window.editor
            window.reveal("terminal")
            self.assertIsNotNone(window.console.session, "starts without a widget")
            e.cards["terminal"].click()
            e.terminal_button.click()
            c = window.console
            c.check()
            size = terminal.grid(e.doc["widgets"][-1])
            self.assertEqual((c.session.cols, c.session.rows), size)
            proc = c.session.proc
            self.assertTrue(window.sharing.isHidden())
            c.share.setChecked(True)
            self.assertFalse(window.sharing.isHidden())
            self.assertTrue(window.manager.terminal_action.isVisible())
            window.sharing.click()
            self.assertFalse(c.share.isChecked())
            self.assertTrue(window.sharing.isHidden())
            self.assertIsNone(proc.poll(), "hiding does not end it")
            e.original = e.snapshot()
            window.manager.icon.hide()
            with (
                patch.object(c.session, "busy", return_value=True),
                patch.object(
                    W.QMessageBox,
                    "question",
                    return_value=W.QMessageBox.StandardButton.Cancel,
                ),
            ):
                window.quit()
            self.assertIsNone(proc.poll())
            self.assertFalse(e._closed)
            with (
                patch.object(c.session, "busy", return_value=False),
                patch.object(W.QApplication, "quit") as done,
            ):
                window.quit()
            done.assert_called_once()
            self.assertIsNotNone(proc.poll())
            self.assertFalse(self.file.exists())

    def test_endless_output_stays_responsive(self):
        c = console.Console(lambda: (100, 30), lambda: None)
        self.addCleanup(c.stop)
        with patch.object(console, "shell", return_value="/usr/bin/yes"):
            c.start()
        used, begun = time.process_time(), time.monotonic()
        spin(self.app, lambda: False, 1.5)
        share = (time.process_time() - used) / (time.monotonic() - begun)
        self.assertLess(share, 0.85)
        proc = c.session.proc
        c.stop()
        self.assertIsNotNone(proc.poll())


if __name__ == "__main__":
    unittest.main()
