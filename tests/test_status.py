"""Saving is all or nothing, and the app only claims what the panel confirmed."""

import errno
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import clips, designer, devices, media, onboard, runtime, service, store, theme
from scry88.application import W, Workspace

FULL = OSError(errno.ENOSPC, "No space left on device")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        names = ("CONFIG_HOME", "RUNTIME_DIR", "STATE_HOME", "DATA_HOME")
        self.enterContext(
            patch.dict(os.environ, {f"XDG_{n}": str(self.root) for n in names})
        )
        for name in ("landscape", "portrait"):
            doc = theme.read(f"examples/{name}.yaml")
            theme.write(self.root / (name + ".yaml"), doc)
        self.layout = self.root / "landscape.yaml"
        self.profile = self.root / "day.scryprofile"
        self.plan(["landscape"])

    def plan(self, names, **extra):
        pages = [dict(layout=n + ".yaml", seconds=60) for n in names]
        theme.write_yaml(self.profile, dict(version=1, pages=pages, **extra))

    def window(self):
        self.enterContext(patch.object(onboard, "state", return_value=(False, False)))
        self.enterContext(patch.object(devices, "discover", return_value=[]))
        self.enterContext(patch.object(service, "active", return_value=None))
        self.warning = self.enterContext(patch.object(W.QMessageBox, "warning"))
        devices.remember(self.profile, "")
        w = Workspace()
        w.reveal("design")

        def close():
            w.editor.original = w.editor.snapshot()
            w.manager.icon.hide()
            with patch.object(W.QApplication, "quit"):
                w.quit()
            w.manager.child.waitForFinished(3000)

        self.addCleanup(close)
        return w

    def spin(self, check, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if check():
                return True
            time.sleep(0.01)
        return False


class Saving(Base):
    def files(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file() and "recovery" not in p.parts and p.suffix != ".lock"
        }

    def test_every_failure_keeps_the_old_version(self):
        w = self.window()
        e = w.editor
        # A failed backup does not stop a save, so only the save itself is broken here.
        self.enterContext(patch.object(designer.backup, "before_saving", return_value=""))
        walls = [self.root / f"{c}.png" for c in ("red", "blue")]
        for wall in walls:
            Image.new("RGB", (40, 40), wall.stem).save(wall)
        e.set_wall(media.Background(str(walls[0])), media.Crop())
        self.assertTrue(e.save_now())
        before = self.files()
        saved = e.original
        e.set_wall(media.Background(str(walls[1])), media.Crop())
        e.select(0)
        e.set_accent("#123456")
        for name in ("mkstemp", "fsync", "copystat", "replace"):
            place = {
                "mkstemp": store.tempfile,
                "copystat": store.shutil,
            }.get(name, store.os)
            real = getattr(place, name)
            for step in range(1, 20):
                count = 0

                def fail(*args, **kw):
                    nonlocal count
                    count += 1
                    if count == step:
                        raise FULL
                    return real(*args, **kw)

                self.warning.reset_mock()
                with patch.object(place, name, side_effect=fail):
                    done = e.save_now()
                if count < step:
                    self.assertTrue(done)
                    break
                self.assertFalse(done, (name, step))
                self.warning.assert_called_once()
                self.assertEqual(self.files(), before, (name, step))
                self.assertEqual(e.original, saved)
            self.assertGreater(step, 1)
            # Put the old version back for the next kind of failure.
            for path, data in before.items():
                (self.root / path).write_bytes(data)
            e.original = saved
            e.known(store.fingerprint(self.layout))
        self.assertTrue(e.save_now())
        self.assertEqual(media.load_binding(self.layout)[0], str(walls[1]))
        self.assertEqual(theme.read(self.layout), e.doc)
        self.assertFalse([p for p in self.files() if ".scry88-" in p])

    def test_failed_save_sends_nothing(self):
        w = self.window()
        with (
            patch.object(clips, "save_all", side_effect=FULL),
            patch.object(w.manager, "send") as send,
            patch.object(w, "running", return_value=True),
        ):
            # Unchanged, so comparing with the last save would look like success.
            self.assertFalse(w.editor.save_now())
            w.put_on_display()
        send.assert_not_called()
        self.assertIsNone(w.sent)

    def pair(self):
        a, b = self.root / "a", self.root / "b"
        a.write_bytes(b"old a")
        b.write_bytes(b"old b")
        return a, b

    def strays(self):
        return [p for p in self.root.rglob(".scry88-*")] + store.pending()

    def test_folder_in_the_way(self):
        a, b = self.pair()
        b.unlink()
        b.mkdir()
        with self.assertRaises(OSError):
            store.commit({a: b"new", b: b"data"})
        self.assertEqual(a.read_bytes(), b"old a")
        self.assertTrue(b.is_dir())
        self.assertEqual(self.strays(), [])

    def test_undo_fails_too(self):
        real = os.replace
        for retry in ("start", "save"):
            a, b = self.pair()
            count = 0

            def broken(*args):
                nonlocal count
                count += 1
                if count > 1:
                    raise FULL
                return real(*args)

            with patch.object(store.os, "replace", side_effect=broken):
                with self.assertRaises(store.RecoveryError) as failed:
                    store.commit({a: b"new a", b: b"new b"})
            self.assertIn("restore a", str(failed.exception))
            self.assertEqual(len(store.pending()), 1)
            if retry == "start":
                self.assertEqual(store.recover(), (["a"], []))
                self.assertEqual((a.read_bytes(), b.read_bytes()), (b"old a", b"old b"))
            else:
                store.commit({a: b"new a", b: b"new b"})
                self.assertEqual(store.recover(), ([], []))
                self.assertEqual((a.read_bytes(), b.read_bytes()), (b"new a", b"new b"))
            self.assertEqual(self.strays(), [])

    def test_killed_at_every_step(self):
        """Ended without warning, the files are all old or all new next time."""
        code = """
import os, sys
from scry88 import store
step, count = int(sys.argv[1]), 0
def wrap(name):
    real = getattr(os, name)
    def call(*args, **kw):
        global count
        count += 1
        if count == step:
            os._exit(9)
        return real(*args, **kw)
    setattr(os, name, call)
for name in ("fsync", "replace", "unlink"):
    wrap(name)
store.commit({sys.argv[2]: b"new a", sys.argv[3]: b"new b", sys.argv[4]: b"c"})
"""
        ends = set()
        for step in range(1, 40):
            a, b = self.pair()
            c = self.root / "c"
            c.unlink(missing_ok=True)
            done = subprocess.run([sys.executable, "-c", code, str(step), a, b, c])
            store.recover()
            found = a.read_bytes(), b.read_bytes(), c.exists()
            self.assertIn(
                found, [(b"old a", b"old b", False), (b"new a", b"new b", True)], step
            )
            self.assertEqual(store.pending(), [])
            ends.add(found)
            if not done.returncode:
                break
        self.assertEqual(done.returncode, 0)
        self.assertEqual(len(ends), 2)

    def test_recovery_can_itself_be_interrupted(self):
        a, b = self.pair()
        code = """
import os, sys
from scry88 import store
real = os.replace
def interrupted(src, dst):
    real(src, dst)
    if str(dst) == sys.argv[1]:
        os._exit(9)
os.replace = interrupted
if len(sys.argv) == 3:
    store.commit({sys.argv[2]: b"new a", sys.argv[1]: b"new b"})
else:
    store.recover()
"""
        # End the writer just after both replacements, then stop recovery
        # after it restores the first original but before it removes the journal.
        for args, expected in [
            ([b, a], (b"new a", b"new b")),
            ([a], (b"old a", b"new b")),
        ]:
            done = subprocess.run([sys.executable, "-c", code, *args], timeout=10)
            self.assertEqual(done.returncode, 9)
            self.assertEqual((a.read_bytes(), b.read_bytes()), expected)
            self.assertEqual(len(store.pending()), 1)
        self.assertEqual(store.recover(), (["b"], []))
        self.assertEqual(store.recover(), ([], []))
        self.assertEqual((a.read_bytes(), b.read_bytes()), (b"old a", b"old b"))
        self.assertEqual(self.strays(), [])

    def test_recovery_respects_later_edits_and_live_programs(self):
        a, b = self.pair()
        with patch.object(store, "put_back", side_effect=FULL), patch.object(
            store.os, "replace", side_effect=[None, FULL]
        ):
            with self.assertRaises(store.RecoveryError):
                store.commit({a: b"new a", b: b"new b"})
        journal = store.pending()[0]
        data = json.loads(journal.read_text())
        other = subprocess.Popen(["sleep", "30"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        journal.write_text(json.dumps({**data, "pid": other.pid, "start": store.owner(other.pid)}))
        a.write_bytes(b"edited by hand")
        self.assertEqual(store.recover(), ([], []))
        self.assertTrue(journal.exists(), "that program is still saving")
        journal.write_text(json.dumps(data))
        fixed, stuck = store.recover()
        self.assertEqual(a.read_bytes(), b"edited by hand")
        self.assertEqual(fixed, [])
        self.assertIn("older copy", stuck[0])
        for text in ("{", '{"files": 3}', '{"pid":1,"start":1,"files":[{"path":"x","old":null,"wrote":""}]}'):
            (store.journals() / "x.json").write_text(text)
            self.assertEqual(store.recover(), ([], []))
            self.assertEqual(store.pending(), [])

    def test_removes_and_restores(self):
        a, b = self.root / "a", self.root / "b"
        a.write_text("1")
        store.commit({a: None, b: b"2"})
        self.assertFalse(a.exists())
        self.assertEqual(b.read_text(), "2")
        with patch.object(store.os, "replace", side_effect=FULL):
            with self.assertRaises(OSError):
                store.commit({a: b"3"})
        self.assertFalse(a.exists())


class ChangedElsewhere(Base):
    def edit_outside(self):
        doc = theme.read(self.layout)
        doc["background"] = "#445566"
        theme.write(self.layout, doc)
        return doc

    def answer(self, label):
        """Press a button in the question, or fail if none is asked."""
        self.asked = 0

        def run(box):
            self.asked += 1
            self.assertEqual(box.defaultButton().text().replace("&", ""), "Cancel")
            next(b for b in box.buttons() if b.text().replace("&", "") == label).click()

        return patch.object(W.QMessageBox, "exec", run)

    def setUp(self):
        super().setUp()
        self.w = self.window()
        self.e = self.w.editor
        self.e.select(0)
        self.e.set_accent("#123456")
        self.mine = self.e.snapshot()

    def test_own_saves_never_ask(self):
        with self.answer("Cancel"):
            for color in ("#111111", "#222222"):
                self.e.set_accent(color)
                self.assertTrue(self.e.save_now())
                self.e.refresh()
                self.assertEqual(self.e.state.text(), "Saved")
            os.utime(self.layout)
            self.e.refresh()
            self.assertEqual(self.e.state.text(), "Saved")
            self.layout.unlink()
            self.e.refresh()
            self.assertTrue(self.e.save_now(), "a deleted file is written again")
        self.assertEqual(self.asked, 0)

    def test_notice_cancel_and_replace(self):
        self.edit_outside()
        theirs = self.layout.read_bytes()
        self.e.refresh()
        self.assertEqual(self.e.state.text(), "Changed elsewhere")
        with (
            self.answer("Cancel"),
            patch.object(self.w, "running", return_value=True),
            patch.object(self.w.manager, "send") as send,
        ):
            self.w.put_on_display()
            send.assert_not_called()
        self.assertEqual(self.asked, 1)
        self.assertEqual(self.layout.read_bytes(), theirs)
        self.assertEqual(self.e.snapshot(), self.mine)
        with self.answer("Replace with mine"):
            self.assertTrue(self.e.save_now())
        self.assertEqual(theme.read(self.layout), self.mine[0])
        self.assertEqual(self.e.state.text(), "Saved")
        # A copy under another name leaves the changed file alone.
        self.edit_outside()
        with self.answer("Cancel"):
            self.assertTrue(self.e.action("save", str(self.root / "copy.yaml")))
        self.assertEqual(self.asked, 0)

    def test_asks_even_before_the_notice(self):
        self.edit_outside()
        with self.answer("Cancel"):
            self.assertFalse(self.e.save_now())
        self.assertEqual(self.asked, 1)

    def test_load_changed_file_and_undo(self):
        doc = self.edit_outside()
        with self.answer("Load the changed file"):
            self.assertFalse(self.e.save_now())
        self.assertEqual(self.e.doc, doc)
        self.assertEqual(self.e.state.text(), "Saved")
        self.e.undo()
        self.assertEqual(self.e.snapshot(), self.mine)
        self.assertEqual(self.e.state.text(), "Unsaved")
        with self.answer("Cancel"):
            self.assertTrue(self.e.save_now(), "already settled")
        self.assertEqual(self.asked, 0)

    def test_unreadable_file_asks_first(self):
        self.layout.unlink()
        self.layout.mkdir()
        with self.answer("Cancel"):
            self.assertFalse(self.e.save_now())
        self.assertEqual(self.asked, 1)
        self.layout.rmdir()
        if os.getuid():
            theme.write(self.layout, self.e.doc)
            self.layout.chmod(0)
            with self.answer("Cancel"):
                self.assertFalse(self.e.save_now())
            self.assertEqual(self.asked, 1)

    def test_schedule_file(self):
        self.w.reveal("playback")
        p = self.w.playback

        def seconds(value):
            p.tables[0].cellWidget(0, 1).setValue(value)

        with self.answer("Cancel"):
            for value in (77, 78):
                seconds(value)
                p.save_now()
        self.assertEqual(self.asked, 0, "own saves never ask")
        self.plan(["portrait"])
        theirs = self.profile.read_bytes()
        seconds(79)
        with self.answer("Cancel"):
            p.save_now()
        self.assertEqual(self.asked, 1)
        self.assertEqual(self.profile.read_bytes(), theirs)
        self.assertEqual(p.collect()["pages"][0]["seconds"], 79)
        with self.answer("Replace with mine"):
            p.save_now()
        self.assertIn(b"79", self.profile.read_bytes())
        self.profile.write_bytes(theirs)
        with self.answer("Load the changed file"):
            p.save_now()
        self.assertEqual(self.profile.read_bytes(), theirs)
        self.assertEqual(p.collect()["pages"][0]["layout"], "portrait.yaml")
        self.assertEqual(p.collect(), p.saved)

    def test_damaged_file_keeps_the_edits(self):
        self.layout.write_text("version: 9")
        with self.answer("Load the changed file"):
            self.assertFalse(self.e.save_now())
        self.warning.assert_called_once()
        self.assertEqual(self.e.snapshot(), self.mine)
        self.assertEqual(self.layout.read_text(), "version: 9")


class Reports(Base):
    def play(self, panel=None, frames=1, polls=(), **options):
        """Run a panel. polls holds one action for each turn of the loop."""
        said = []
        steps = iter(polls)
        controls = MagicMock(override=None, reload=False, request="")
        controls.status.side_effect = lambda r: said.append(service.check(dict(r)))
        controls.poll.side_effect = lambda: next(steps, lambda c: None)(controls)
        with (
            patch("scry88.lianli.Panel", return_value=panel),
            patch("scry88.runtime.time.sleep"),
        ):
            runtime.run(
                self.profile, usb=bool(panel), frames=frames, controls=controls, **options
            )
        return said

    def panel(self, **kw):
        p = MagicMock(**kw)
        p.__enter__.return_value = p
        return p

    def test_showing_only_after_the_picture_arrives(self):
        panel = self.panel()
        panel.frame.side_effect = [RuntimeError("unplugged"), None, None]
        said = self.play(panel, frames=1)
        self.assertEqual(
            [r["state"] for r in said], ["starting", "retrying", "showing"]
        )
        self.assertEqual(said[1]["detail"], "unplugged")
        self.assertEqual(said[-1]["page"], "landscape.yaml")

    def test_reload_is_counted_and_refusal_explained(self):
        def change(c):
            self.plan(["portrait"])
            c.reload = True

        def spoil(c):
            self.profile.write_text("version: 9")
            c.reload = True

        said = self.play(frames=4, polls=[lambda c: None, change, spoil])
        shown = [(r["reloads"], r["page"], bool(r["problem"])) for r in said[1:]]
        self.assertEqual(
            shown,
            [
                (0, "landscape.yaml", False),
                (1, "portrait.yaml", False),
                (2, "portrait.yaml", True),
            ],
        )

    def test_screen_off_and_schedule(self):
        def off(c):
            c.override = 0

        self.assertEqual(self.play(frames=1, polls=[off])[-1]["state"], "sleeping")
        clock = datetime.now()
        start, end = (
            (clock + timedelta(hours=h)).strftime("%H:%M") for h in (-1, 1)
        )
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        now = dict(layout="portrait.yaml", days=days, start=start, end=end)
        self.plan(["landscape"], schedule=[now])
        last = self.play(frames=1)[-1]
        self.assertEqual((last["page"], last["scheduled"]), ("portrait.yaml", True))

    def test_private_record(self):
        self.assertIsNone(service.report(os.getpid()))
        ch = service.Channel()
        self.assertEqual(service.channels(), {ch.path.name})
        good = dict(
            state="showing", page="a.yaml", level=70, scheduled=False, reloads=2,
            problem="", detail="", request="",
        )
        ch.status(good)
        path = service.record(os.getpid())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(service.report(os.getpid()), good | {"stale": False})
        old = time.monotonic() - service.STALE - 5
        os.utime(path, (old, old))
        self.assertTrue(service.report(os.getpid())["stale"])
        ch.beat()
        self.assertFalse(service.report(os.getpid())["stale"])
        os.utime(path)
        self.assertFalse(service.report(os.getpid())["stale"], "older services")
        for change in (dict(state="x"), dict(level="1"), dict(reloads=None), dict(page=1)):
            path.write_text(json.dumps({**good, **change}))
            self.assertIsNone(service.report(os.getpid()), change)
        ch.status(good)
        path.chmod(0o644)
        self.assertIsNone(service.report(os.getpid()))
        with patch.object(devices, "save", side_effect=FULL):
            ch.status(good)
        self.assertIsNone(service.report(os.getpid()))
        ch.status(good)
        ch.close()
        self.assertFalse(path.exists())
        gone = subprocess.Popen(["true"])
        gone.wait()
        (service.folder() / f"display-{gone.pid}.fifo").touch()
        self.assertEqual(service.channels(), set())


class Sending(Base):
    def test_outcomes(self):
        w = self.window()
        base = dict(
            state="showing", page="landscape.yaml", level=70, scheduled=False,
            reloads=1, problem="", detail="", request="",
        )
        for change, words in (
            ({}, "shown on your panel"),
            (dict(page="b.yaml"), "will reach this one in turn"),
            (dict(page="b.yaml", scheduled=True), "schedule is showing b"),
            (dict(state="sleeping"), "screen is off"),
            (dict(state="retrying"), "not responding"),
            (dict(problem="Bad file"), "kept its previous dashboard. Bad file"),
            (dict(stale=True), "not responding"),
            (None, "has not confirmed"),
        ):
            report = None if change is None else {**base, "stale": False, **change}
            text = w.outcome("landscape.yaml", report, True)
            self.assertIn(words, text)
            self.assertEqual("shown on your panel" in text, change == {})
        self.assertIn("not confirmed", w.outcome("landscape.yaml", {**base, "stale": False}, False))

    def test_service(self):
        w = self.window()
        service.active.return_value = (os.getpid(), str(self.profile), "1-3")
        ch = service.Channel()
        self.addCleanup(ch.close)
        base = dict(
            state="showing", page="portrait.yaml", level=70, scheduled=False,
            reloads=4, problem="", detail="", request="",
        )
        ch.status(base)
        w.follow()
        self.assertEqual(w.display.text(), "Panel live")
        self.assertIn("Showing portrait at 70%", w.display.toolTip())
        self.assertIn("editing landscape", w.display.toolTip())
        w.put_on_display()
        bar = w.editor.statusBar()
        w.follow()
        self.assertIn("Waiting", bar.currentMessage())
        ch.poll()
        self.assertTrue(ch.reload)
        first = ch.request
        self.assertRegex(first, "^[0-9a-f]{8}$")
        # Sent again before the first was answered: its answer is not enough.
        w.put_on_display()
        done = {**base, "page": "landscape.yaml"}
        for request in (first, ""):
            ch.status({**done, "reloads": 5, "request": request})
            w.follow()
            self.assertIn("Waiting", bar.currentMessage())
        ch.poll()
        self.assertNotEqual(ch.request, first)
        ch.status({**done, "reloads": 6, "request": ch.request})
        w.follow()
        self.assertEqual(bar.currentMessage(), "Saved and shown on your panel.")
        with patch.object(service, "STALE", -1):
            w.follow()
        self.assertEqual(w.display.text(), "No response")
        w.follow()
        # A service from before requests had names gets a plain reload.
        ch.status({k: v for k, v in base.items() if k != "request"})
        with patch.object(service, "send") as send:
            w.put_on_display()
        send.assert_called_once_with(os.getpid(), "reload")
        w.sent = None
        ch.status({**base, "state": "retrying"})
        w.follow()
        self.assertEqual(w.display.text(), "Reconnecting")
        w.put_on_display()
        w.follow()
        self.assertIn("once it reconnects", bar.currentMessage())
        # An older or stuck service never confirms.
        service.record(os.getpid()).unlink()
        w.put_on_display()
        w.sent = (*w.sent[:2], 0)
        w.follow()
        self.assertIn("not confirmed", bar.currentMessage())

    def test_real_simulator(self):
        w = self.window()
        m = w.manager
        m.outputs.setCurrentIndex(m.outputs.findData(""))
        m.start()
        self.assertTrue(
            self.spin(lambda: w.display.text() == "Simulator"), w.display.text()
        )
        self.assertIn("in the simulator only", m.status.text())
        w.put_on_display()
        self.assertTrue(self.spin(lambda: w.sent is None))
        self.assertEqual(
            w.editor.statusBar().currentMessage(),
            "Saved and shown in the simulator. Your panel has not changed.",
        )
        m.stop()
        self.assertTrue(self.spin(lambda: w.display.text() == "Not running"))

    def test_frozen_simulator(self):
        w = self.window()
        m = w.manager
        m.outputs.setCurrentIndex(m.outputs.findData(""))
        # The simulator is a real child process with the normal BEAT.
        with patch.object(service, "STALE", service.BEAT + 2):
            m.start()
            self.assertTrue(self.spin(lambda: w.display.text() == "Simulator"))
            self.spin(lambda: False, service.BEAT + 3)
            self.assertEqual(w.display.text(), "Simulator", "still beating")
            pid = m.child.processId()
            os.kill(pid, signal.SIGSTOP)
            try:
                self.assertTrue(self.spin(lambda: w.display.text() == "No response"))
            finally:
                os.kill(pid, signal.SIGCONT)
            self.assertTrue(self.spin(lambda: w.display.text() == "Simulator"))
            m.stop()
            self.assertTrue(self.spin(lambda: w.display.text() == "Not running"))

    def test_version(self):
        out = subprocess.check_output([sys.executable, "-m", "scry88", "--version"], text=True)
        self.assertRegex(out, r"^Scry88 \d+\.\d+\.\d+(rc\d+)? · source copy\n$")


if __name__ == "__main__":
    unittest.main()
