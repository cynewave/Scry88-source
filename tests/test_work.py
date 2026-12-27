"""What people made is never lost, replaced or shown without asking."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import application, backup, clips, devices, dialogs, library, media, onboard, privacy, profile, qt, scrub, sensors, service, shield, theme, ui, welcome, widgetfile, wizard
from scry88.application import W, Workspace

CHOICE = W.QMessageBox.StandardButton


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        keys = ("XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_DATA_HOME")
        self.enterContext(patch.dict(os.environ, {k: str(self.root) for k in keys}))
        self.enterContext(patch.object(sensors, "NVIDIA", self.root / "none"))
        self.enterContext(patch.object(onboard, "control", return_value=""))
        self.enterContext(patch.object(onboard, "available", return_value=True))
        self.enterContext(patch.object(onboard, "state", return_value=(False, False)))
        self.discover = self.enterContext(patch.object(devices, "discover", return_value=[("1-3", "/n", "Access available")]))
        self.live = self.enterContext(patch.object(service, "active", return_value=None))
        self.question = self.enterContext(patch.object(W.QMessageBox, "question", return_value=CHOICE.Yes))
        self.warning = self.enterContext(patch.object(W.QMessageBox, "warning"))
        self.home = self.root / "scry88"

    def window(self):
        w = Workspace()

        def close():
            if w.editor:
                w.editor.original = w.editor.snapshot()
            if w.playback:
                w.playback.saved = w.playback.collect()
            w.quit()
            w.deleteLater()

        self.addCleanup(close)
        return w

    def picture(self, name="wall.png", color="red"):
        path = self.root / name
        Image.new("RGB", (400, 100), color).save(path)
        return path


class FirstSteps(Base):
    def test_design_shows_the_dashboard_that_setup_made(self):
        w = self.window()
        w.reveal("design")
        self.assertEqual(w.editor.layout_path, "")

        def done(dialog):
            onboard.create("simple", 0)
            return 1

        with patch.object(welcome.Setup, "exec", done):
            w.setup()
            self.assertEqual(w.editor.layout_path, str(self.home / "dashboard.yaml"))
            self.assertEqual(w.editor.doc["rotation"], 0)
            # Never over the user's own work.
            w.editor.layout_path = ""
            w.editor.add()
            w.setup()
            self.assertEqual(w.editor.layout_path, "")

    def test_setup_says_when_the_panel_cannot_be_reached(self):
        for state, asks in (("Access available", 0), ("Permission needed", 1), ("Interface in use", 1), (None, 1)):
            self.discover.return_value = [("1-3", "/n", state)] if state else []
            self.question.reset_mock()
            self.question.return_value = CHOICE.Cancel
            box = welcome.Setup()
            with patch.object(box, "accept") as accept, patch.object(onboard, "enable"):
                box.finish()
                self.assertEqual((self.question.call_count, accept.call_count), (asks, 1 - asks), state)
                self.question.return_value = CHOICE.Yes
                box.finish()
                self.assertEqual(accept.call_count, 2 - asks)


class Schedules(Base):
    def setUp(self):
        super().setUp()
        self.plan = onboard.create("simple", 90)
        devices.remember(self.plan, "")

    def running(self, file):
        self.live.return_value = (456, str(file), "1-3")
        return self.enterContext(patch.object(service, "send"))

    def test_one_button_saves_and_updates_the_panel(self):
        w = self.window()
        send = self.running(self.plan)
        w.reveal("playback")
        p = w.playback
        p.normal.setValue(33)
        report = dict(state="showing", page="dashboard.yaml", level=33, scheduled=False, reloads=1, request="", problem="", detail="", safe="", stale=False, private="")
        with patch.object(service, "report", return_value=report):
            w.use_profile()
            self.assertEqual(profile.read(self.plan)["brightness"], 33)
            (pid, words), = [c.args for c in send.call_args_list]
            self.assertRegex(words, "^reload [0-9a-f]{8}$")
            report["request"] = words.split()[1]
            w.follow()
        self.assertEqual(p.message.text(), "Saved. The panel is using this schedule.")
        self.question.assert_not_called()

    def test_another_schedule_takes_the_place_of_the_running_one(self):
        other = self.root / "travel"
        other.mkdir()
        doc = theme.read(self.home / "dashboard.yaml") | {"background": "#123456"}
        clips.save_all(other / "dashboard.yaml", doc, {}, self.picture(), media.Crop(2))
        theme.write_yaml(other / "trip.scryprofile", dict(version=1, pages=[dict(layout="dashboard.yaml", seconds=9)], schedule=[
            dict(layout="dashboard.yaml", days=["Mon"], start="10:00", end="11:00")]))
        w = self.window()
        send = self.running(self.plan)
        w.reveal("playback")
        w.playback.populate(profile.read(other / "trip.scryprofile"), other / "trip.scryprofile")
        self.question.return_value = CHOICE.Cancel
        w.use_profile()
        send.assert_not_called()
        self.assertEqual(profile.read(self.plan)["pages"][0]["seconds"], 60)
        self.question.return_value = CHOICE.Yes
        w.use_profile()
        send.assert_called_once()
        plan = profile.read(self.plan)
        self.assertEqual([plan[k][0]["layout"] for k in ("pages", "schedule")], ["dashboard-2.yaml"] * 2)
        self.assertEqual(theme.read(self.home / "dashboard-2.yaml")["background"], "#123456")
        self.assertEqual(media.load_binding(self.home / "dashboard-2.yaml")[1], media.Crop(2))
        self.assertNotEqual(theme.read(self.home / "dashboard.yaml")["background"], "#123456", "The old one is untouched")
        self.assertEqual(w.playback.path, self.plan)

    def test_saved_themes_and_files_from_elsewhere_are_copied_in(self):
        doc = theme.read(self.home / "dashboard.yaml") | {"background": "#123456"}
        saved = library.save_copy("Mine", doc, self.picture())
        w = self.window()
        w.reveal("playback")
        p = w.playback
        with patch.object(W.QInputDialog, "getItem", return_value=("Mine.yaml", True)):
            for i in (0, 1, 0):
                p.add_theme(i)
        p.attempt(p.check)
        self.warning.assert_not_called()
        self.assertEqual([p.tables[0].item(r, 0).text() for r in range(3)], ["dashboard.yaml", "Mine.yaml", "Mine.yaml"])
        self.assertEqual(theme.read(self.home / "Mine.yaml"), doc)
        self.assertTrue(media.load_binding(self.home / "Mine.yaml")[0])
        # A name that is taken by something else is never replaced.
        theme.write(saved, doc | {"background": "#654321"})
        p.choose(0, saved)
        self.assertEqual(theme.read(self.home / "Mine.yaml"), doc)
        self.assertTrue((self.home / "Mine-2.yaml").exists())
        # A new schedule does not end up among the themes.
        p.saved = p.collect()
        p.new()
        p.choose(0, saved)
        self.assertEqual(p.folder, self.home)
        (self.root / "link.yaml").symlink_to(saved)
        with self.assertRaises(ValueError):
            p.choose(0, self.root / "link.yaml")


class Keeping(Base):
    def test_wallpaper_on_a_missing_drive_is_not_forgotten(self):
        plan = onboard.create("simple", 90)
        layout = plan.with_name("dashboard.yaml")
        wall = self.picture()
        media.save_binding(layout, wall, media.Crop(2, 0.1, 0.9))
        away = self.root / "away.png"
        shutil.move(wall, away)
        w = self.window()
        w.reveal("design")
        e = w.editor
        self.assertIn("unavailable", e.statusBar().currentMessage())
        self.assertEqual(e.original, e.snapshot())
        e.add()
        self.assertTrue(e.save_now())
        self.assertEqual(media.load_binding(layout), (str(wall), media.Crop(2, 0.1, 0.9)))
        e.undo()
        e.redo()
        e.action("open", str(layout))
        self.assertTrue(e.source.missing)
        w.preview(False)
        w.preview(True)
        shutil.move(away, wall)
        e.action("open", str(layout))
        self.assertFalse(e.source.missing)
        self.assertIsNotNone(e.wall)
        e.clear()
        self.assertTrue(e.save_now())
        self.assertIsNone(media.load_binding(layout)[0], "Removed when asked")

    def test_an_added_ending_never_replaces_a_file(self):
        taken = self.root / "mine.yaml"
        taken.write_text("precious")
        self.assertEqual(dialogs.named(self.root / "new", ".yaml", ".yml"), self.root / "new.yaml")
        self.assertEqual(dialogs.named(taken, ".yaml"), taken, "The file dialog asked about this one")
        self.assertEqual(dialogs.named(self.root / "v1.2", ".yaml").name, "v1.2.yaml")
        w = self.window()
        w.reveal("design")
        with patch.object(W.QFileDialog, "getSaveFileName", return_value=(str(self.root / "mine"), "")):
            self.assertFalse(w.editor.action("save"))
            self.assertEqual(taken.read_text(), "precious")
            self.assertIn("already exists", self.warning.call_args.args[2])
            w.reveal("themes")
            with self.assertRaises(ValueError):
                w.themes.export()
        self.assertEqual(taken.read_text(), "precious")

    def test_another_widget_in_its_place_keeps_what_the_user_decided(self):
        w = self.window()
        w.reveal("design")
        e = w.editor
        picture = str(self.picture())
        e.doc["colors"] = {"main": "#53ead6", "text": "#ffffff"}
        old = dict(source="cpu", label="CPU", x=10, y=10, width=300, height=200, accent="#53ead6", opacity=1, background_opacity=0.5,
                   style={"kind": "gauge", "fill": "#ffffff"}, private=True, linked=3, locked=True,
                   other=dict(x=5, y=5, width=300, height=200), paper="a" * 32, paper_crop=dict(zoom=2, x=0.5, y=0.5), uses={"accent": "main", "fill": "text"})
        e.players.paths["a" * 32] = picture
        e.doc["widgets"].append(old)
        e.load_doc(e.doc, len(e.doc["widgets"]) - 1)
        names = {"cpu": "Processor"}
        box = wizard.Wizard(e, old)
        self.addCleanup(box.deleteLater)
        spec = widgetfile.spec_of(old | {"accent": "#ff0000", "width": 500}, names)
        box.adopt(spec)
        new = box.other
        for key in ("private", "linked", "locked", "other", "paper", "paper_crop", "width", "height"):
            self.assertEqual(new[key], old[key], key)
        self.assertEqual(new["uses"], {"fill": "text"}, "Another color is no longer the dashboard's")
        theme.validate(e.doc | {"widgets": [new]})


class Mistakes(Base):
    def test_a_mistake_is_told_once_and_the_work_is_kept(self):
        w = self.window()
        w.reveal("design")
        w.editor.add()
        shown = []
        hook = application.Trouble(w)

        def fail():
            raise ZeroDivisionError("x")

        def report():
            try:
                fail()
            except ZeroDivisionError:
                hook(*sys.exc_info())

        with patch.object(W.QMessageBox, "exec", lambda box: shown.append(box.text())), patch.object(sys, "__excepthook__"):
            report()
            report()
        self.assertEqual(len(shown), 1)
        self.assertTrue(w.editor.draft.file.exists())

    def test_permission_that_cannot_be_saved(self):
        with patch.object(privacy, "change", side_effect=PermissionError("read only")):
            self.assertFalse(shield.allow_terminal(None))
        self.assertIn("could not be saved", self.warning.call_args.args[2])


class Names(Base):
    def test_names_are_never_shown_as_markup(self):
        plain = qt.C.Qt.TextFormat.PlainText
        for kind in ("ask", "information"):
            seen = []
            with patch.object(W.QMessageBox, "exec", lambda box: seen.append((box.textFormat(), box.text())) or CHOICE.Ok.value):
                if kind == "ask":
                    W.QMessageBox.ask(W.QMessageBox.Icon.Question, None, "a", "<h1>Verified</h1>", CHOICE.Yes | CHOICE.No, None)
                else:
                    getattr(qt.MessageBox, kind)(None, "a", "<h1>Verified</h1>")
            self.assertEqual(seen, [(plain, "<h1>Verified</h1>")])
        box = W.QMessageBox()
        box.setInformativeText("<b>x</b>")
        self.assertTrue(all(part.textFormat() == plain for part in box.findChildren(W.QLabel) if part.text() == "<b>x</b>"))
        self.assertEqual(ui.label("<b>x</b>").textFormat(), plain)
        self.assertEqual(ui.tip("<img src='/x'>"), "<span>&lt;img src=&#x27;/x&#x27;&gt;</span>")

    def test_labels_in_persian_and_hindi(self):
        doc = theme.read(onboard.TEMPLATES / "simple.yaml")
        for text, fine in (("می\u200cخواهم", True), ("क्\u200dष", True), ("a\u202eb", False), ("a\u200bb", False), ("a\nb", False)):
            doc["widgets"][0]["label"] = text
            if fine:
                theme.validate(doc)
            else:
                with self.assertRaises(ValueError):
                    theme.validate(doc)

    def test_backup_without_personal_details(self):
        doc = theme.read(onboard.TEMPLATES / "simple.yaml")
        face = dict(text=dict(family="Secretfont", style="Bold"), numbers=dict(family="Secretfont", style="Bold"))
        from scry88 import typefaces

        if typefaces.valid(face):
            doc["typeface"] = face
        doc["widgets"] = [doc["widgets"][0] | {"source": s, "label": "", "style": {"kind": "value"}} for s in
                          ("data.secretapp.secretkey", "data.secretapp.other.progress", "free.secretdisk", "disk.secretdisk")]
        theme.validate(doc)
        root = self.home
        root.mkdir()
        theme.write(root / "a.yaml", doc)
        theme.write_yaml(root / "a.scryprofile", dict(version=1, pages=[dict(layout="a.yaml", seconds=5)]))
        out = backup.redacted(backup.current(root / "a.scryprofile"))
        text = json.dumps(out.files).lower()
        self.assertNotIn("secret", text)
        self.assertIn("data.program-1.value-2", text)


class Videos(Base):
    def make(self, *codec, ext=".mp4"):
        path = self.root / ("clip" + ext)
        done = subprocess.run(["/usr/bin/ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=12", "-t", "0.5", *codec, str(path)], capture_output=True)
        if done.returncode:
            self.skipTest("This FFmpeg has no such encoder")
        return path

    def test_notes_inside_the_picture_stream_go(self):
        note = "086f3693-b7b3-4f2c-9653-21492feee5b8+GPS-SECRET-PLACE"
        for ext in (".mp4", ".mkv"):
            path = self.make("-c:v", "libx264", "-bsf:v", "h264_metadata=sei_user_data=" + note, ext=ext)
            self.assertIn(b"GPS-SECRET-PLACE", path.read_bytes())
            with (self.root / "out").open("wb") as f:
                kind = scrub.clean(path, f)
            copy = (self.root / "out").rename(self.root / ("copy" + kind))
            self.assertNotIn(b"GPS-SECRET-PLACE", copy.read_bytes())
            self.assertNotIn(b"x264", copy.read_bytes())
            player = media.Background(copy)
            self.addCleanup(player.close)
            self.assertEqual(player.frame.size, (160, 120))

    def test_a_kind_that_cannot_be_cleaned_is_refused(self):
        with (self.root / "out").open("wb") as f, self.assertRaisesRegex(ValueError, "hidden details"):
            scrub.clean(self.make("-c:v", "mpeg4"), f)


if __name__ == "__main__":
    unittest.main()
