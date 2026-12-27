import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scry88 import designer as d
from scry88 import render, styles, theme


class StyleTests(unittest.TestCase):
    def setUp(self):
        self.doc = theme.read("examples/cpu-gauge.yaml")
        self.widget = self.doc["widgets"][0]

    def test_bounded_shared_samples(self):
        history = styles.History()
        self.widget["style"]["kind"] = "graph"
        for i in range(180):
            result = history.update([self.widget] * 16, {"cpu": i})
        self.assertEqual(list(result), ["cpu"])
        self.assertEqual(result["cpu"], tuple(range(60, 180)))
        self.assertIsNone(history.update([self.widget], {})["cpu"][-1])
        self.assertEqual(history.update([], {}), {})

    def test_date_above_time(self):
        for style in ({}, {"kind": "value", "align": "center"}):
            w = dict(self.widget, source="datetime", label="", style=style)
            with patch.object(render.ImageDraw.ImageDraw, "text") as draw:
                render.tile(w, {"time": "15:04", "date": "Sat 26 Dec"})
            lines = {call.args[1]: call for call in draw.call_args_list}
            self.assertLess(lines["Sat 26 Dec"].args[0][1], lines["15:04"].args[0][1])
            if style:
                for name, call in lines.items():
                    left, _, right, _ = call.kwargs["font"].getbbox(name)
                    self.assertAlmostEqual(call.args[0][0] + (left + right) / 2, w["width"] / 2, delta=2)

    def test_numbers(self):
        for v in ("67°C", "67 W", "67 RPM", "67 MB/s", 67, "67%"):
            self.assertEqual(styles.number("gpu0.load", v), 67)
        self.assertIsNone(styles.number("time", "12:01"))
        self.assertIsNone(styles.number("cpu", "—"))

    def test_style_roundtrip_and_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "styled.yaml"
            theme.write(p, self.doc)
            self.assertEqual(self.doc, theme.read(p))
        for key, value in [
            ("font", "/tmp/x.ttf"),
            ("stroke", True),
            ("kind", "script"),
            ("history", 121),
            ("radius", -1),
            ("end", "red"),
            ("opacity", 10),
            ("border", 17),
        ]:
            self.widget["style"] = {key: value}
            with self.assertRaises(ValueError):
                theme.validate(self.doc)

    def test_bounds(self):
        for kind in styles.CHOICES["kind"]:
            for width, height in [(64, 64), (64, 480), (480, 64)]:
                for weight in ("regular", "bold"):
                    w = {
                        **self.widget,
                        "label": "LONG TITLE " * 5,
                        "width": width,
                        "height": height,
                        "style": dict(
                            kind=kind,
                            weight=weight,
                            gradient="vertical",
                            stroke=48,
                            padding=96,
                            shadow=24,
                            radius=240,
                            text_opacity=50,
                            border=16,
                        ),
                    }
                    for v in (None, 0, 100):
                        im = render.tile(
                            w, {"cpu": v, "_history": {"cpu": (18, None, 44, 20)}}
                        )
                        self.assertEqual(im.size, (width, height))

    def test_opacity_and_alert(self):
        w = self.widget
        w["style"].update(shadow=0, warning=60, warning_color="#ff0000")
        data = render.tile(w, {"cpu": 75})
        self.assertIn((255, 0, 0, 255), (pixel for _, pixel in data.getcolors(200000)))
        w["opacity"] = 0
        self.assertIsNone(render.tile(w, {"cpu": 75}).getbbox())


class WizardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = d.W.QApplication.instance() or d.W.QApplication([])

    def setUp(self):
        self.e = d.Editor(theme.read("examples/landscape.yaml"))
        self.e.show()
        self.app.processEvents()

    def tearDown(self):
        self.e.original = self.e.snapshot()
        self.e.close()
        self.app.processEvents()

    def test_clock_alignment(self):
        e = self.e
        e.insert(d.panels.build("datetime", e))
        field = e.clock_align
        self.assertTrue(e.data_form.isRowVisible(field))
        self.assertEqual(field.currentData(), "center")
        field.setCurrentIndex(field.findData("right"))
        field.activated.emit(field.currentIndex())
        self.assertEqual(e.current().widget["style"]["align"], "right")
        e.undo()
        self.assertEqual(field.currentData(), "center")

    def test_create_edit_cancel_undo(self):
        e = self.e
        old = e.snapshot()

        def create():
            dlg = self.app.activeModalWidget()
            dlg.label.setText("Core load")
            dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData("graph"))
            dlg.next.click()
            dlg.preset(2)
            dlg.next.click()
            dlg.fields["shadow"].setValue(8)
            dlg.finish.click()

        d.C.QTimer.singleShot(0, create)
        e.create_widget()
        self.assertEqual(len(e.tiles), 5)
        w = e.current().widget
        self.assertEqual(w["style"]["kind"], "graph")
        self.assertEqual(w["style"]["shadow"], 8)
        self.assertEqual(w["label"], "Core load")
        self.assertIsNone(e.pending_source)
        self.assertIsNone(e.draft_graph)
        theme.validate(e.doc)
        saved = e.snapshot()

        def reject():
            dlg = self.app.activeModalWidget()
            dlg.label.setText("do not save")
            dlg.reject()

        d.C.QTimer.singleShot(0, reject)
        e.edit_widget()
        self.assertEqual(saved, e.snapshot())
        e.undo()
        self.assertEqual(old, e.snapshot())
        e.redo()
        self.assertEqual(saved, e.snapshot())

    def test_import_export_and_non_numeric(self):
        e = self.e
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "widget.scrywidget")
            with patch.object(
                d.W.QFileDialog, "getSaveFileName", return_value=(path, "")
            ):
                e.export_widget()
            with patch.object(
                d.W.QFileDialog, "getOpenFileName", return_value=(path, "")
            ):
                e.import_widget()
            self.assertEqual(len(e.tiles), 5)
        dlg = d.Wizard(e)
        dlg.source.setCurrentIndex(dlg.source.findData("time"))
        self.assertFalse(dlg.finish.isEnabled())
        dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData("value"))
        self.assertTrue(dlg.finish.isEnabled())
        dlg.reject()
