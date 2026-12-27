import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import designer, fontbox, matching, panels, portable, render, runtime, terminal, theme, typefaces, widgetfile, wizard
from scry88.qt import W

SANS = dict(family="DejaVu Sans", style="Bold")
MONO = dict(family="DejaVu Sans Mono", style="Book")
MISSING = dict(family="Scry88 Absent", style="Missing")


class Fonts(unittest.TestCase):
    def test_names_only(self):
        doc = theme.read("examples/landscape.yaml")
        for invalid in ("../test.ttf", "/tmp/x", "", "x\ny", "x"*129, None, [], 2):
            doc["typeface"] = dict(SANS, family=invalid)
            with self.assertRaises(ValueError):
                theme.validate(doc)
        doc.pop("typeface")
        doc["widgets"][0]["typeface"] = dict(SANS, path="/tmp/test")
        with self.assertRaises(ValueError):
            theme.validate(doc)

    def test_missing_font(self):
        for mono, fallback in [(False, "Sans"), (True, "Mono")]:
            key = MISSING["family"], MISSING["style"], mono
            self.assertEqual(typefaces.font(17, key).path, typefaces.font(17, fallback, "regular").path)
        self.assertIsNone(typefaces.resolve(("DejaVu Sans", "Bold", True)))

    def test_round_trip_and_copy(self):
        doc = theme.read("examples/landscape.yaml")
        doc["typeface"] = SANS
        w = doc["widgets"][0]
        w["typeface"] = MISSING
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "saved.yaml"
            theme.write(path, doc)
            self.assertEqual(theme.read(path), doc)
        other = doc["widgets"][1]
        self.assertEqual(typefaces.inherit(other, doc)["typeface"], SANS)
        matching.dress(other, matching.style_of(w), {})
        self.assertEqual(other["typeface"], MISSING)
        spec = widgetfile.spec_of(w, {"cpu": "Processor"})
        parsed = widgetfile.parse(widgetfile.dump(spec))
        self.assertEqual(widgetfile.build(parsed, w["source"])["typeface"], MISSING)

    def test_portable_theme(self):
        doc = theme.read("examples/landscape.yaml")
        doc["typeface"] = MONO
        doc["widgets"][0]["typeface"] = MISSING
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fonts.scrytheme"
            portable.export(path, doc)
            again, _, _ = portable.unpack(path, Path(folder), lambda *_: False)
            self.assertEqual(again, portable.shared(doc))
            self.assertEqual(again["widgets"][0]["typeface"], MISSING)

    def test_panel_inheritance(self):
        doc = theme.read("examples/landscape.yaml")
        doc["typeface"] = MONO
        doc["widgets"][0]["typeface"] = SANS
        page = runtime.Page(Path("examples/landscape.yaml"), doc, wallpaper=False)
        self.addCleanup(page.close)
        self.assertEqual(page.visible[0]["typeface"], SANS)
        self.assertEqual(page.visible[1]["typeface"], MONO)
        self.assertNotIn("typeface", doc["widgets"][1])
        self.assertEqual(render.render(doc, {}).tobytes(), render.render(page.doc, {}).tobytes())

    def test_mono_metrics(self):
        w = dict(source="terminal", width=460, height=258, style=dict(kind="terminal"))
        self.assertEqual(terminal.grid(w), terminal.grid(dict(w, typeface=SANS)))
        key = typefaces.key(dict(w, typeface=MONO))
        face = typefaces.font(18, key)
        self.assertIs(face, typefaces.font(18, key))
        self.assertEqual(face.getlength("W"), face.getlength("i"))


class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        if not typefaces.options("DejaVu Sans Mono", True):
            self.skipTest("Fontconfig with DejaVu required")

    def test_search_styles_and_preview(self):
        p = fontbox.Picker(None, mono=True)
        self.addCleanup(p.deleteLater)
        self.assertNotIn("DejaVu Sans", p.families)
        p.search.setText("no such family 987654")
        self.assertFalse(p.use.isEnabled())
        p.search.setText("MONO dejavu")
        self.assertTrue(p.use.isEnabled())
        p.faces.setCurrentText("Bold")
        before = p.preview.pixmap().cacheKey()
        p.sample.setText("123")
        self.assertNotEqual(before, p.preview.pixmap().cacheKey())
        p.accept()
        self.assertEqual(p.choice, dict(MONO, style="Bold"))

    def test_whole_gallery(self):
        editor = designer.Editor(theme.read("examples/landscape.yaml"))
        self.addCleanup(editor.deleteLater)
        self.addCleanup(editor.timer.stop)
        values = dict(time="12:30", date="Sat 26 Dec", terminal=dict(
            cols=16, rows=3, cursor=None, lines=[[[0, "Terminal", 8, "", "", 0]]]))
        for kind in panels.KINDS:
            with self.subTest(kind=kind):
                w = panels.build(kind, editor)
                w["label"] = "Sample"
                im = render.tile(typefaces.inherit(w, {"typeface": MONO}), values)
                self.assertEqual(im.size, (w["width"], w["height"]))

    def test_missing_style(self):
        key = MONO["family"], "Absent style", True
        self.assertEqual(typefaces.resolve(key), typefaces.resolve((MONO["family"], "Book", True)))

    def test_default_and_override(self):
        editor = designer.Editor(theme.read("examples/landscape.yaml"))
        self.addCleanup(editor.deleteLater)
        self.addCleanup(editor.timer.stop)
        with patch.object(fontbox.Picker, "exec", lambda picker: self.choose(picker, MONO)):
            editor.dashboard_font()
        self.assertEqual(editor.doc["typeface"], MONO)
        dialog = wizard.Wizard(editor, editor.doc["widgets"][0])
        self.addCleanup(dialog.reject)
        self.assertFalse(dialog.fields["font"].isEnabled())
        with patch.object(fontbox.Picker, "exec", lambda picker: self.choose(picker, SANS)):
            dialog.choose_typeface()
        self.assertEqual(dialog.draft["typeface"], SANS)
        with patch.object(fontbox.Picker, "exec", lambda picker: self.choose(picker, None)):
            dialog.choose_typeface()
        self.assertNotIn("typeface", dialog.draft)
        editor.undo()
        self.assertNotIn("typeface", editor.doc)

    @staticmethod
    def choose(picker, choice):
        picker.choice = choice
        return 1
