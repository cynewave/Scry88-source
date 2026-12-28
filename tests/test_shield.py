"""Privacy and screen care in the windows."""

import os
import unittest
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import __main__, manager, privacy, shield, theme
from tests.test_alerting import Base


class Pages(Base):
    def setUp(self):
        super().setUp()
        self.watcher = MagicMock(ready=False, known=True)
        self.watcher.begin.return_value = self.watcher
        for name, value in (("lock.Lock", lambda: self.watcher), ("idle_known", lambda: False)):
            patcher = patch("scry88.shield." + name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.page = manager.Manager()
        self.addCleanup(self.page.icon.hide)

    def test_nothing_is_written_until_asked(self):
        self.assertFalse(privacy.path().exists())

    def test_choices_are_saved_at_once(self):
        p, c = self.page.privacy, self.page.care
        p.now.click()
        self.assertTrue(privacy.load()["now"])
        self.assertTrue(self.page.privacy_action.isChecked())
        self.page.privacy_action.trigger()
        self.assertFalse(privacy.load()["now"])
        self.assertFalse(p.now.isChecked())
        p.media.click()
        p.show_what.setCurrentIndex(1)
        p.show_what.activated.emit(1)
        self.assertTrue(p.media.isHidden())
        c.ceiling.setValue(60)
        c.shift.click()
        c.level.setValue(30)
        self.assertIsNone(privacy.load()["dim"], "Not until it is turned on")
        c.dim.click()
        c.minutes.setValue(7)
        self.assertEqual(privacy.load(), dict(now=False, locked=False, show="clock", lock_show=None, backdrop=False, terminal=False, awake=False, media=True, ceiling=60,
                                              shift=True, dim=dict(minutes=7, level=30)))
        self.assertIn("does not report", c.note.text())
        c.dim.click()
        self.assertIsNone(privacy.load()["dim"])
        again = manager.Manager()
        self.addCleanup(again.icon.hide)
        self.assertEqual((again.care.ceiling.value(), again.privacy.show_what.currentData()), (60, "clock"))

    def test_staying_on_without_a_monitor(self):
        c = self.page.care
        self.assertFalse(c.awake.isChecked())
        self.assertIn("turns off with your monitor", c.note.text())
        c.awake.click()
        self.assertTrue(privacy.load()["awake"])
        self.assertIn("under Privacy", c.note.text())
        c.shift.click()
        again = manager.Manager()
        self.addCleanup(again.icon.hide)
        self.assertTrue(again.care.awake.isChecked(), "Another choice must not undo it")
        c.awake.click()
        self.assertNotIn("awake", privacy.path().read_text(), "Older versions can read the file again")

    def test_command_line_and_lock_answer(self):
        with patch("sys.argv", ["scry88", "privacy", "on"]), patch("builtins.print") as said:
            self.assertEqual(__main__.main(), 0)
            self.assertIn("hidden", said.call_args[0][0])
        self.page.watch()
        self.assertTrue(self.page.privacy.now.isChecked())
        self.pick("widgets")
        self.assertIn("terminal is always", self.page.privacy.note.text())
        self.watcher.ready, self.watcher.known = True, False
        self.page.watch()
        self.assertIn("cannot tell", self.page.privacy.note.text())
        self.assertIsNone(self.page.privacy.watch)

    def test_rules_survive_scrolling_other_changes_and_reopening(self):
        from scry88.qt import C, G, W
        self.assertGreaterEqual(self.page.privacy.locked.findData("rules"), 0)
        self.pick("rules")
        self.page.show_privacy()
        for box in (self.page.privacy.locked, self.page.privacy.show_what):
            pt = C.QPointF(5, 5)
            for _ in range(2):
                event = G.QWheelEvent(pt, pt, C.QPoint(), C.QPoint(0, -120),
                                      C.Qt.MouseButton.NoButton, C.Qt.KeyboardModifier.NoModifier,
                                      C.Qt.ScrollPhase.ScrollUpdate, False)
                W.QApplication.sendEvent(box, event)
        self.page.care.shift.click()
        self.page.privacy.now.click()
        self.page.privacy.now.click()
        again = manager.Manager()
        self.addCleanup(again.icon.hide)
        self.assertEqual(again.privacy.locked.currentData(), "rules")
        self.assertEqual(again.privacy.show_what.currentData(), "widgets")

    def pick(self, choice):
        box = self.page.privacy.locked
        box.setCurrentIndex(box.findData(choice))
        box.activated.emit(box.currentIndex())

    def test_what_the_computer_lock_does(self):
        box = self.page.privacy.locked
        self.assertEqual(box.currentData(), "keep", "Nothing changes until asked")
        for choice in privacy.SHOW:
            self.pick(choice)
            policy = privacy.load()
            self.assertEqual((policy["locked"], policy["lock_show"], policy["show"]), (True, choice, "widgets"))
            self.assertEqual(box.currentData(), choice)
        what = self.page.privacy.show_what
        what.setCurrentIndex(1)
        what.activated.emit(1)
        self.assertEqual(box.currentData(), "off", "The two choices are separate")
        self.pick("keep")
        self.assertFalse(privacy.load()["locked"])
        self.assertEqual(privacy.load()["show"], "clock")

    def test_terminal_while_locked_needs_a_yes(self):
        box, choice = self.page.privacy.terminal, shield.W.QMessageBox.StandardButton
        for lock in ("clock", "widgets", "off", "keep"):
            self.pick(lock)
            with patch.object(shield.W.QMessageBox, "question", return_value=choice.Cancel):
                box.click()
            self.assertFalse(box.isChecked() or privacy.load()["terminal"])
            with patch.object(shield.W.QMessageBox, "question", return_value=choice.Yes):
                box.click()
            self.assertTrue(box.isChecked() and privacy.load()["terminal"])
            self.assertEqual(self.page.privacy.locked.currentData(), lock, "Never changes the lock choice")
            with patch.object(shield.W.QMessageBox, "question") as ask:
                box.click()
                ask.assert_not_called()
            self.assertFalse(privacy.load()["terminal"])
        privacy.change(terminal=True)
        self.pick("clock")
        self.assertTrue(box.isChecked(), "Kept when the lock choice changes")

    def test_wallpaper_behind_the_clock(self):
        box = self.page.privacy.backdrop
        self.assertFalse(box.isChecked())
        self.assertTrue(box.isHidden(), "Only for the clock")
        self.pick("clock")
        box.click()
        self.assertTrue(privacy.load()["backdrop"])
        self.assertFalse(box.isHidden())
        self.pick("off")
        self.assertTrue(box.isHidden())
        self.assertTrue(box.isChecked(), "Remembered")

    def test_status_words(self):
        base = dict(state="showing", page="a.yaml", level=50, scheduled=False, detail="", problem="", stale=False)
        for reason, words in (("chosen", "you chose"), ("locked", "is locked"), ("unknown", "cannot tell")):
            label, _, text = manager.describe(base | {"private": reason})
            self.assertEqual(label, "Private")
            self.assertIn(words, text)
        self.assertEqual(manager.describe(base | {"private": ""})[0], "Panel live")
        self.assertIn("private", manager.describe(base | dict(state="sleeping", detail="private"))[2])

    def test_clock_choices_and_search(self):
        from scry88 import clockface, clockbox, findsetting, render
        self.assertTrue(any("privacy" in name.lower() for name, _, _ in findsetting.entries(self.page)))
        dlg = clockbox.ClockOptions(self.page)
        for mode in clockface.NAMES:
            dlg.mode.setCurrentText(mode)
            dlg.orientation.setCurrentIndex(1)
            dlg.orientation.setCurrentIndex(0)
            self.assertFalse(dlg.preview.pixmap().isNull())
        dlg.sliders["scale"].setValue(80)
        dlg.accept()
        self.assertEqual(clockface.load()["scale"], 80)
        for mode in clockface.NAMES:
            clockface.save(dict(clockface.DEFAULT, mode=mode))
            for rotation in (0, 90, 180, 270):
                doc = privacy.layout(rotation)
                self.assertEqual(doc["widgets"][0].settings["mode"], mode)
                image = render.render(doc, dict(time="10:09 PM", date="Wed 30 Sep"))
                self.assertEqual(image.size, theme.validate(doc))
        clockface.path().write_text("{}")
        self.assertEqual(clockface.load(), clockface.DEFAULT)

    def test_lock_preview_visibility(self):
        only = dict(source="time", visible=dict(when="locked"))
        hide = dict(source="date", visible=dict(when="locked", invert=True))
        doc = dict(widgets=[only, hide, dict(source="terminal")])
        self.assertEqual(shield.Preview.visibility(doc, True, False)["widgets"], [dict(source="time")])
        self.assertEqual(shield.Preview.visibility(doc, False, False)["widgets"], [dict(source="date")])

    def test_preview(self):
        for angle in (0, 90, 180, 270):
            wide = angle % 180
            doc = dict(version=1, rotation=angle, background="#101010", widgets=[
                dict(source=s, label=s, x=x if wide else 0, y=0 if wide else x, width=300, height=300, accent="#53ead6",
                     opacity=1, background_opacity=1) | more
                for s, x, more in (("cpu", 0, {}), ("memory", 400, {"private": True}))])
            theme.write(self.root / "a.yaml", doc)
            theme.write_yaml(self.root / "a.scryprofile", dict(version=1, pages=[dict(layout="a.yaml", seconds=5)]))
            for show in privacy.SHOW:
                privacy.change(show=show)
                dlg = shield.Preview(None, self.root / "a.scryprofile")
                normal, hidden = dlg.images
                spot = (500, 100) if wide else (100, 500)
                self.assertEqual(normal.size, hidden.size)
                self.assertNotEqual(normal.getpixel(spot), (16, 16, 16))
                if show == "widgets":
                    self.assertEqual(hidden.getpixel(spot), (16, 16, 16))
                    self.assertIn("1 private widget hidden", dlg.words.text())
                dlg.moment.setCurrentIndex(1)
                dlg.moment.activated.emit(1)
                self.assertEqual(dlg.images[0].tobytes(), dlg.images[1].tobytes(), "Not set to follow the lock")
                privacy.change(locked=True, lock_show="off")
                dlg.draw()
                self.assertIsNone(dlg.images[1].getbbox())
                privacy.change(locked=False)
                dlg.alert.click()
                self.assertNotEqual(dlg.images[0].tobytes(), normal.tobytes())


del Base

if __name__ == "__main__":
    unittest.main()
