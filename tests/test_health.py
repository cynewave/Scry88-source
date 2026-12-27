import os
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import backup, clips, health, history, privacy, profile, theme, ui
from scry88.designer import Editor
from scry88.qt import C, W
from tests.test_backup import Folders

NAMES = {
    "cpu": "Processor", "memory": "Memory", "time": "Time", "gpu0.temperature": "Graphics card",
    "hw.k10temp.0.temp1": "Processor temperature", "hw.nvme.0.temp1": "Drive", "hw.fan.0.fan1": "Fan",
}


def widget(source="cpu", x=0, y=0, width=300, height=200, **more):
    return dict(source=source, label="", accent="#ffffff", x=x, y=y, width=width, height=height, opacity=1,
                background_opacity=0.5) | more


def page(*widgets):
    return {"version": 1, "rotation": 0, "background": "#000000", "widgets": list(widgets)}


class Look(Folders):
    def look(self, *widgets, **options):
        return health.look("a.yaml", page(*widgets), NAMES, **options)

    def test_missing_sensor(self):
        found = self.look(widget("hw.k10temp.0.temp9"))
        self.assertEqual([(i.level, i.sensor) for i in found if i.sensor], [("problem", "hw.k10temp.0.temp9")])

    def test_suggestions(self):
        self.assertEqual(health.suggest("hw.k10temp.3.temp9", NAMES)[0], "hw.k10temp.0.temp1")
        self.assertEqual(health.suggest("gpu4.temperature", NAMES)[0], "gpu0.temperature")
        self.assertNotIn("cpu", health.suggest("hw.fan.9.fan3", NAMES))

    def test_small_text(self):
        self.assertTrue(any("pixels high" in i.text for i in self.look(widget(width=64, height=64, label="A long name for it"))))
        self.assertEqual(self.look(widget()), [])

    def test_overlap(self):
        a, b = widget(), widget("memory", x=150)
        self.assertEqual(len(self.look(a, b)), 1)
        self.assertEqual(self.look(a, widget("memory", y=200)), [])
        # Meant: a group, something small on something large, and what is hidden.
        self.assertEqual(self.look({**a, "group": "g"}, {**b, "group": "g"}), [])
        self.assertEqual(self.look(widget(width=900, height=400), widget("memory", x=50, y=50)), [])
        self.assertEqual(self.look(a, {**b, "hidden": True}), [])
        # A widget that covers another one whole is rarely meant.
        self.assertEqual(len(self.look(a, widget("memory"))), 1)

    def test_intended_is_remembered(self):
        doc = theme.read(self.layout)
        doc["widgets"] = [widget(), widget("memory", x=150)]
        theme.write(self.layout, doc)
        found = health.examine(backup.current(self.path), NAMES)
        self.assertEqual(len(found), 1)
        health.intend(found[0])
        doc["widgets"][1]["x"] = 140
        theme.write(self.layout, doc)
        self.assertEqual(health.examine(backup.current(self.path), NAMES), [])
        health.intend(found[0], False)
        self.assertEqual(len(health.examine(backup.current(self.path), NAMES)), 1)
        for bad in ("", "{}", "[" * 9000, "[1, null]"):
            health.path().write_text(bad)
            self.assertEqual(health.intended(), [])

    def test_terminal(self):
        w = widget("terminal", width=900, height=400, style={"kind": "terminal"})
        allowed = privacy.DEFAULTS | {"terminal": True}
        self.assertTrue(any("locked" in i.text for i in self.look(w, policy=allowed)))
        self.assertTrue(self.look(w, policy=allowed | {"locked": True, "lock_show": "rules"}))
        self.assertEqual(self.look(w, policy=allowed | {"locked": True, "lock_show": "off"}), [])
        self.assertEqual(self.look(w, policy=privacy.DEFAULTS), [])


class Whole(Folders):
    def test_media(self):
        wall, photo = self.with_media()
        texts = lambda **o: [i.text for i in health.examine(backup.current(self.path), NAMES, **o) if i.level == "problem"]
        clean = texts()
        self.assertFalse([t for t in clean if "secret" in t])
        photo.write_bytes(b"no picture")
        self.assertTrue(any("cannot be shown" in t for t in texts()))
        self.assertFalse(any("cannot be shown" in t for t in texts(thorough=False)))
        wall.unlink()
        self.assertTrue(any("secret-holiday.png is missing" in t for t in texts()))
        clips.binding(self.layout).unlink()
        self.assertTrue(any("not linked" in t for t in texts()))

    def test_broken_files(self):
        self.layout.write_text("a: [")
        self.assertIn("cannot be opened", health.examine(backup.current(self.path), NAMES)[0].text)
        self.layout.unlink()
        self.assertIn("missing", health.examine(backup.current(self.path), NAMES)[0].text)
        self.path.write_text("a: [")
        self.assertEqual(len(health.examine(backup.current(self.path), NAMES)), 1)

    def test_swap(self):
        doc = theme.read(self.layout)
        doc["widgets"] = [widget("hw.old.0.temp1")]
        theme.write(self.layout, doc)
        self.assertTrue(health.examine(backup.current(self.path), NAMES)[0].sensor)
        kept = health.swap(self.path, {"hw.old.0.temp1": "hw.nvme.0.temp1"}, NAMES)
        self.assertEqual(kept.why, "swap")
        self.assertEqual(health.examine(backup.current(self.path), NAMES), [])
        # The computer changed again.
        health.swap(self.path, {"hw.nvme.0.temp1": "hw.k10temp.0.temp1"}, NAMES)
        self.assertEqual(profile.read(self.path)["remap"]["hw.old.0.temp1"], "hw.k10temp.0.temp1")
        with self.assertRaises(ValueError):
            health.swap(self.path, {"cpu": "nothing"}, NAMES)


class Screens(Folders):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def settle(self):
        for _ in range(5):
            self.app.processEvents()

    def test_restore(self):
        old = backup.keep(self.path, "name", "Good")
        self.edit(label="Other")
        done = []
        box = history.Backups(None, self.path, done.append)
        self.addCleanup(box.deleteLater)
        box.show()
        self.settle()
        self.assertEqual(box.chosen(), [self.layout.name])
        self.assertIn("renamed", box.words.text())
        self.assertFalse(box.pictures[1].pixmap().isNull())
        yes = W.QMessageBox.StandardButton
        with patch.object(W.QMessageBox, "question", return_value=yes.Cancel):
            box.restore()
        self.assertEqual((done, theme.read(self.layout)["widgets"][1]["label"]), ([], "Other"))
        with patch.object(W.QMessageBox, "question", return_value=yes.Yes), patch.object(W.QMessageBox, "information"):
            box.restore()
        self.assertEqual(done, [[self.layout.name]])
        self.assertEqual(self.layout.read_text(), old.files[self.layout.name])
        self.assertEqual(box.version().why, "restore")
        box.files.item(0).setCheckState(C.Qt.CheckState.Unchecked)
        self.assertFalse(box.buttons["Restore…"].isEnabled())

    def test_empty(self):
        box = history.Backups(None, self.path)
        self.addCleanup(box.deleteLater)
        self.assertIn("No backups yet", box.note.text())
        self.assertFalse(box.buttons["Export…"].isEnabled())
        with patch.object(W.QInputDialog, "getText", return_value=("First", True)):
            box.save_version()
        self.assertEqual(box.version().name, "First")

    def test_export_and_import(self):
        self.with_media()
        backup.keep(self.path, "name", "Good")
        box = history.Backups(None, self.path)
        self.addCleanup(box.deleteLater)
        ask = history.Export(box, box.version())
        self.addCleanup(ask.deleteLater)
        self.assertEqual(ask.chosen(), [])
        for i in range(ask.list.count()):
            ask.list.item(i).setCheckState(C.Qt.CheckState.Checked)
        self.assertEqual(len(ask.chosen()), 2)
        self.assertIn("exact copies", ask.size_words.text())
        ask.redact.setChecked(True)
        self.assertEqual(ask.chosen(), [])
        ask.redact.setChecked(False)
        file = str(self.root / "x.scrybackup")
        with (
            patch.object(history, "Export", return_value=ask),
            patch.object(ask, "exec", return_value=1),
            patch.object(W.QFileDialog, "getSaveFileName", return_value=(file, "")),
            patch.object(W.QMessageBox, "information"),
        ):
            box.export()
        yes = W.QMessageBox.StandardButton
        assets = self.root / "one/DATA/scry88/assets"
        with (
            patch.object(W.QFileDialog, "getOpenFileName", return_value=(file, "")),
            patch.object(W.QMessageBox, "question", side_effect=[yes.Cancel, yes.Yes]) as question,
        ):
            box.load_file()
            self.assertFalse(assets.exists())
            box.load_file()
        self.assertEqual(question.call_count, 2)
        self.assertEqual(len(list(assets.iterdir())), 2)
        self.assertEqual(box.version().why, "import")

    def test_busy(self):
        self.assertEqual(history.busy(None, "x", lambda stop: 5), 5)
        self.assertEqual(history.busy(None, "x", lambda stop: time.sleep(0.6) or 6), 6)
        with self.assertRaises(KeyError):
            history.busy(None, "x", lambda stop: {}["a"])

    def test_checkup(self):
        doc = theme.read(self.layout)
        doc["widgets"] = [widget("hw.old.0.temp1"), widget("memory", x=150)]
        theme.write(self.layout, doc)
        done = []
        box = history.Checkup(None, backup.current(self.path), self.path, NAMES, swapped=lambda: done.append(1))
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.summary.text(), "1 problem and 1 suggestion found.")
        self.assertFalse(box.swap_button.isEnabled())
        box.choices["hw.old.0.temp1"].setCurrentIndex(1)
        box.swap()
        self.assertEqual(done, [1])
        self.assertEqual(box.summary.text(), "1 suggestion found.")
        box.intend(box.issues[0])
        self.settle()
        self.assertEqual(box.summary.text(), "Everything looks good.")

    def test_saving_in_the_editor(self):
        editor = Editor(theme.read(self.layout))
        editor.action("open", str(self.layout))
        self.addCleanup(editor.deleteLater)
        before = self.layout.read_text()
        editor.doc["widgets"][1]["label"] = "Edited"
        editor.action("save", str(self.layout))
        found, _ = backup.versions(self.path)
        self.assertEqual(found[0].files[self.layout.name], before)
        # Files that were put back show at once, but never over edits.
        backup.restore(self.path, found[0], [self.layout.name])
        editor.restored([self.layout.name])
        self.assertNotEqual(editor.doc["widgets"][1]["label"], "Edited")
        editor.doc["widgets"][1]["label"] = "Unsaved"
        with patch.object(editor, "reload_file") as again:
            editor.restored([self.layout.name])
        again.assert_not_called()


    def test_search_shows(self):
        editor = Editor(theme.read(self.layout))
        self.addCleanup(editor.deleteLater)
        editor.select({0})
        field = editor.controls["source"]
        for n in range(500):
            field.addItem(f"Probe {n}", f"sensor.{n}")
        seen = []

        def search():
            box = field.findChild(W.QDialog)
            line = box.findChild(W.QLineEdit)
            rows = box.findChild(W.QListWidget)
            line.setText("nothing-matches-this")
            seen.append(rows.currentRow())
            line.setText("PROBE 493")
            seen.append(rows.currentItem().text())
            seen.append(field.screen().availableGeometry().contains(box.geometry()))
            line.returnPressed.emit()

        C.QTimer.singleShot(10, search)
        field.showPopup()
        self.assertEqual(seen, [-1, "Probe 493", True])
        self.assertEqual(editor.current().widget["source"], "sensor.493")

    def test_video_after_options(self):
        doc = theme.read(self.layout)
        key = "a" * 32
        video = widget("video", clip=key, style={"kind": "video"})
        doc["widgets"] = [video]
        editor = Editor(doc)
        self.addCleanup(editor.deleteLater)
        editor.select({0})
        with patch("scry88.designer.Wizard") as wizard, patch.object(clips, "player") as player:
            player.return_value.error = ""
            player.return_value.animated = False
            player.return_value.frame = None
            dialog = wizard.return_value
            dialog.exec.return_value = 1
            dialog.clip_path = "/sample.mp4"
            dialog.draft = dict(video, style={"kind": "video", "sound": True, "volume": 70})
            editor.widget_dialog(video)
            self.assertEqual(player.call_args.args[-1], 70)
            editor.volume_field.setValue(35)
            self.assertEqual(player.return_value.volume, 35)
            editor.stop_listening()
            self.assertEqual(player.return_value.volume, 0)
            self.assertTrue(editor.current().widget["style"]["sound"])

    def test_sound_beside_the_canvas(self):
        doc = theme.read(self.layout)
        doc["widgets"] = [widget("video", clip="a" * 32, style={"kind": "video"}), widget("memory", y=300)]
        editor = Editor(doc)
        self.addCleanup(editor.deleteLater)
        editor.select({0})
        form, volume = editor.data_form, editor.volume_field
        self.assertTrue(form.isRowVisible(volume))
        self.assertFalse(volume.isEnabled())
        editor.sound_field.click()
        self.assertTrue(volume.isEnabled())
        volume.setValue(20)
        self.assertEqual({k: editor.doc["widgets"][0]["style"].get(k) for k in ("sound", "volume")}, {"sound": True, "volume": 20})
        editor.undo()
        editor.undo()
        self.assertNotIn("sound", editor.doc["widgets"][0]["style"])
        editor.select({1})
        self.assertFalse(form.isRowVisible(volume) or form.isRowVisible(editor.sound_field))


if __name__ == "__main__":
    unittest.main()
