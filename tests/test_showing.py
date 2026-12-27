"""Editing conditions, switching rules and sound in the windows."""

import os
import unittest
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import clips, conditions, context, designer, manager, playback, profile, showing, theme, wizard
from tests.test_alerting import NAMES, Base

SAMPLES = [
    dict(when="playing"), dict(when="locked"), dict(when="alert"), dict(when="running", app="game"),
    dict(when="above", source="cpu", at=80.5, clear=70), dict(when="below", source="cpu", at=5, clear=9),
    dict(when="missing", source="gpu9.load"), dict(when="idle", minutes=20),
    dict(when="between", start="22:00", end="06:30", days=["Mon", "Sun"]),
]


class Showing(Base):
    def setUp(self):
        super().setUp()
        known = patch.object(showing, "idle_known", return_value=False)
        known.start()
        self.addCleanup(known.stop)

    def design(self):
        doc = theme.read("examples/landscape.yaml")
        editor = designer.Editor(doc)
        editor.sensors = MagicMock(names=NAMES)
        self.addCleanup(editor.pool.shutdown)
        self.addCleanup(editor.timer.stop)
        return editor

    def test_rule_round_trip(self):
        for c in SAMPLES:
            for c in (c, c | {"invert": True}):
                rule = {"layout": "gone.yaml", "while": c, "stay": 40}
                e = showing.Rule(None, NAMES, ["a.yaml"], rule)
                self.assertEqual(e.rule(), rule)
                self.assertTrue(e.done_button.isEnabled())
                visible = {k for k, f in e.fields.rows.items() if e.form.isRowVisible(f)}
                self.assertEqual(visible, conditions.FIELDS[c["when"]])
        self.assertIn("will not work here", showing.Rule(None, NAMES, ["a.yaml"], {"layout": "a.yaml", "while": SAMPLES[7], "stay": 5}).words.text())

    def test_problems(self):
        e = showing.Rule(None, NAMES, ["a.yaml"], {"layout": "a.yaml", "while": SAMPLES[4], "stay": 5})
        e.fields.clear.setValue(90)
        self.assertIn("must not be higher", e.words.text())
        self.assertFalse(e.done_button.isEnabled())
        e.fields.kind.setCurrentIndex(e.fields.kind.findData("running"))
        self.assertFalse(e.done_button.isEnabled(), "No app chosen yet")

    def test_widget_page(self):
        editor = self.design()
        w = editor.doc["widgets"][0]
        for c in SAMPLES:
            w["visible"] = c | {"invert": True}
            dlg = wizard.Wizard(editor, w)
            self.assertEqual(dlg.draft["visible"], w["visible"])
            dlg.way.setCurrentIndex(1)
            self.assertEqual(dlg.draft["visible"], c)
            dlg.way.setCurrentIndex(0)
            self.assertNotIn("visible", dlg.draft, "Older versions refuse files with this key")
            self.assertFalse(dlg.condition.form.isRowVisible(dlg.condition.kind))
            dlg.reject()
        w["visible"] = SAMPLES[0]
        self.assertIn("Shows by itself", editor.caption(w))
        w["hidden"] = True
        self.assertNotIn("Shows by itself", editor.caption(w))

    def test_widget_problem_blocks_apply(self):
        editor = self.design()
        w = editor.doc["widgets"][0]
        w["visible"] = SAMPLES[4]
        dlg = wizard.Wizard(editor, w)
        self.addCleanup(dlg.reject)
        dlg.condition.clear.setValue(95)
        self.assertFalse(dlg.finish.isEnabled())
        dlg.condition.clear.setValue(60)
        self.assertTrue(dlg.finish.isEnabled())

    def test_lock_choices(self):
        editor = self.design()
        dlg = wizard.Wizard(editor, editor.doc["widgets"][0])
        self.addCleanup(dlg.reject)
        dlg.way.setCurrentIndex(dlg.way.findData("locked"))
        self.assertEqual(dlg.draft["visible"], {"when": "locked"})
        self.assertFalse(dlg.condition.form.isRowVisible(dlg.condition.kind))
        dlg.way.setCurrentIndex(dlg.way.findData("unlocked"))
        self.assertEqual(dlg.draft["visible"], {"when": "locked", "invert": True})
        self.assertTrue(dlg.finish.isEnabled())

    def test_a_terminal_has_one_choice(self):
        from scry88 import privacy, shield

        self.addCleanup(lambda: privacy.path().unlink(missing_ok=True))
        privacy.change(locked=True, lock_show="clock")
        editor = self.design()
        editor.doc["widgets"][0].update(private=True, visible={"when": "locked", "invert": True})
        dlg = wizard.Wizard(editor, editor.doc["widgets"][0])
        self.addCleanup(dlg.reject)
        shown = dlg.show_form.isRowVisible
        self.assertFalse(shown(dlg.stay))
        dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData("terminal"))
        self.assertTrue(shown(dlg.stay))
        self.assertEqual(dlg.tabs.tabText(dlg.showing_tab), "While locked")
        for row in (dlg.way, dlg.private, dlg.private_words, dlg.condition.kind, *dlg.condition.rows.values()):
            self.assertFalse(shown(row))
        self.assertFalse({"visible", "private"} & set(dlg.draft))
        self.assertTrue(dlg.finish.isEnabled())
        box = shield.W.QMessageBox
        with patch.object(box, "question", return_value=box.StandardButton.Cancel):
            dlg.stay.click()
        self.assertFalse(dlg.stay.isChecked() or privacy.load()["terminal"])
        with patch.object(box, "question", return_value=box.StandardButton.Yes):
            dlg.stay.click()
        self.assertTrue(dlg.stay.isChecked())
        self.assertFalse(privacy.load()["terminal"], "Cancel must still undo it")
        self.assertIn("not shared yet", dlg.when_words.text())
        dlg.accept()
        self.assertTrue(privacy.load()["terminal"])
        self.assertEqual(privacy.load()["lock_show"], "clock")
        with patch.object(box, "question") as ask:
            dlg.stay.click()
            ask.assert_not_called()
        dlg.accept()
        self.assertFalse(dlg.stay.isChecked() or privacy.load()["terminal"])
        dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData("number"))
        self.assertTrue(shown(dlg.way) and shown(dlg.private) and not shown(dlg.stay))

    def test_private_choice(self):
        editor = self.design()
        w = editor.doc["widgets"][0]
        dlg = wizard.Wizard(editor, w)
        self.addCleanup(dlg.reject)
        self.assertNotIn("private", dlg.draft, "Older versions refuse files with this key")
        dlg.private.click()
        self.assertTrue(dlg.draft["private"])
        self.assertIn("Private", editor.caption(dlg.draft))
        dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData("terminal"))
        self.assertNotIn("private", dlg.draft, "A terminal always is")

    def test_sound_rows(self):
        editor = self.design()
        opened = []

        def player(value, box=None, volume=0):
            opened.append(MagicMock(volume=volume, frame=None, error="", wanted=volume))
            return opened[-1]

        with patch.object(clips, "player", player):
            dlg = wizard.Wizard(editor, kind="video")
            self.addCleanup(dlg.reject)
            form = dlg.data_form
            self.assertTrue(form.isRowVisible(dlg.fields["sound"]))
            self.assertTrue(form.isRowVisible(dlg.loudness))
            self.assertFalse(dlg.loudness.isEnabled())
            self.assertNotIn("sound", dlg.draft["style"])
            dlg.clip_path = "/x.mp4"
            dlg.fields["sound"].setChecked(True)
            self.assertTrue(form.isRowVisible(dlg.loudness))
            dlg.fields["volume"].setValue(35)
            self.assertEqual(dlg.percent.text(), "35%")
            self.assertEqual((dlg.draft["style"]["sound"], dlg.draft["style"]["volume"]), (True, 35))
            self.assertEqual(opened, [], "Silent until asked")
            dlg.listen.setChecked(True)
            self.assertEqual(opened[-1].wanted, 35)
            dlg.fields["volume"].setValue(60)
            self.assertEqual(opened[-1].volume, 60)
            self.assertEqual(len(opened), 1)
            dlg.fields["sound"].setChecked(False)
            self.assertFalse(dlg.listen.isChecked())
            self.assertEqual(opened[-1].wanted, 0)
            dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData("photo"))
            self.assertFalse(form.isRowVisible(dlg.fields["sound"]))
            self.assertFalse(form.isRowVisible(dlg.loudness))

    def test_schedule_keeps_rules(self):
        doc = theme.read("examples/landscape.yaml")
        doc["widgets"][0]["visible"] = dict(when="missing", source="gpu8.load")
        for name in ("page.yaml", "game.yaml"):
            theme.write(self.root / name, doc)
        editor = self.design()
        dlg = playback.Playback(editor)
        dlg.sensors = NAMES
        first = {"layout": "game.yaml", "while": SAMPLES[3], "stay": 15}
        second = {"layout": "page.yaml", "while": SAMPLES[6], "stay": 60}
        plan = dict(version=1, pages=[dict(layout="page.yaml", seconds=9)], schedule=[], remap={}, switch=[first, second])
        dlg.populate(plan, self.root / "a.scryprofile")
        self.assertEqual(dlg.check(), plan)
        for missing in ("gpu8.load", "gpu9.load"):
            self.assertIn(missing, dlg.message.text())
        dlg.tables[5].selectRow(1)
        dlg.move_rule(-1)
        self.assertEqual(dlg.collect()["switch"], [second, first])
        with patch.object(showing.Rule, "exec", lambda e: e.stay.setValue(99) or True):
            dlg.edit_rule()
            self.assertEqual(dlg.collect()["switch"][0]["stay"], 99)
            for _ in range(context.LIMIT - 2):
                dlg.add_rule()
            with self.assertRaisesRegex(ValueError, "full"):
                dlg.add_rule()
        dlg.tables[5].setRowCount(0)
        self.assertNotIn("switch", dlg.collect(), "Older versions refuse files with this key")

    def test_show_for_a_while(self):
        doc = theme.read("examples/landscape.yaml")
        for name in ("page.yaml", "game.yaml"):
            theme.write(self.root / name, doc)
        file = self.root / "a.scryprofile"
        theme.write_yaml(file, dict(version=1, pages=[dict(layout="page.yaml", seconds=9)],
                                    switch=[{"layout": "game.yaml", "while": SAMPLES[0], "stay": 5}]))
        page = manager.Manager()
        self.addCleanup(page.icon.hide)
        report = dict(stale=False, reason="manual", alerts=[], safe="")
        page.live = (1, str(file))
        with patch.object(page, "attached", return_value=True), patch.object(page, "report", lambda: report), \
                patch.object(manager.service, "send") as send:
            page.show_choices()
            self.assertEqual([page.choice.itemData(i) for i in range(2)], profile.layouts(profile.read(file)))
            self.assertTrue(page.auto_button.isEnabled())
            page.choice.setCurrentIndex(1)
            page.minutes.setValue(5)
            page.show_choices()
            self.assertEqual(page.choice.currentIndex(), 1, "Refreshing keeps the choice")
            page.show_choice()
            send.assert_called_once_with(1, "show 1 5")
            del report["reason"]
            page.show_choices()
            self.assertFalse(page.show_button.isEnabled(), "An older panel program cannot do this")


if __name__ == "__main__":
    unittest.main()
