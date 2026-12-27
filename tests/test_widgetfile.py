import json
import os
import socket
import subprocess
import tempfile
import time
import tracemalloc
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import render, resources, runtime, styles, theme, ui, widgetbox, widgetfile, wizard
from scry88.designer import Editor
from scry88.qt import C, W
from scry88.widgetfile import Problem

GAUGE = Path("examples/gpu-temperature.scrywidget")
HERE = {"cpu": "Processor", "gpu0.temperature": "GPU 0 · Temperature", "gpu0.load": "Load", "time": "Time", "hw.k10temp.0.temp1": "k10temp", "text": "Text"}


def layout(*widgets):
    return dict(version=1, rotation=90, background="#000000", widgets=list(widgets))


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root) for k in ("CONFIG", "STATE", "DATA")}))


class Format(Base):
    def test_the_example(self):
        spec = widgetfile.read(GAUGE)
        w = widgetfile.build(spec, widgetfile.resolve(spec["sensor"], HERE)[0])
        theme.validate(layout(w))
        self.assertEqual((w["source"], w["width"], w["opacity"], w["background_opacity"]), ("gpu0.temperature", 240, 0.85, 0))
        self.assertEqual(w["style"]["thresholds"], "75 #ffaa00, 85 #ff3333")
        again = widgetfile.parse(widgetfile.dump(widgetfile.spec_of(w, HERE, spec["name"])))
        self.assertEqual(widgetfile.build(again, "gpu0.temperature"), w)
        self.assertEqual(again["sensor"], "gpu.temperature")

    def test_every_style_survives(self):
        for name in styles.LOOKS:
            for kind in ("value", "gauge", "bar", "graph", "auto"):
                w = dict(source="cpu", label="CPU", x=0, y=0, width=300, height=200, accent="#000000", opacity=0.5, background_opacity=1, refresh=5000, private=True,
                         style=dict(kind=kind, minimum=-20, maximum=80, unit="pts", history=30, show_value=False, warning=70, warning_color="#123456", thresholds="-5.5 #aaaaaa, 0 #bbbbbb", padding=3, font_size=40, text_opacity=80, align="right"))
                styles.restyle(w, name)
                spec = widgetfile.parse(widgetfile.dump(widgetfile.spec_of(w, HERE)))
                new = widgetfile.build(spec, "cpu")
                full = lambda x: {**x, "style": styles.DEFAULTS | x["style"]}
                if not w["background_opacity"]:
                    # A fill nobody can see is not kept.
                    w["style"]["fill"] = styles.DEFAULTS["fill"]
                self.assertEqual(full(new), full(w), (name, kind))

    def test_text_and_clock(self):
        w = dict(source="time", label="", x=0, y=0, width=300, height=200, accent="#000000", opacity=1, background_opacity=1, clock=12, style={"kind": "value"})
        self.assertEqual(widgetfile.build(widgetfile.spec_of(w, HERE), "time")["clock"], 12)
        plain = dict(source="text", label="Hi: *there* & ünï", x=0, y=0, width=300, height=200, accent="#000000", opacity=1, background_opacity=1)
        spec = widgetfile.parse(widgetfile.dump(widgetfile.spec_of(plain, HERE)))
        self.assertEqual(widgetfile.build(spec, "text")["label"], plain["label"])
        with self.assertRaises(Problem):
            widgetfile.spec_of(plain | dict(source="terminal", style={"kind": "terminal"}), HERE)

    def test_refused(self):
        good = widgetfile.read(GAUGE)

        def change(path, value):
            spec = deepcopy(good)
            *way, last = path.split(".")
            at = spec
            for k in way:
                at = at[int(k)] if isinstance(at, list) else at.setdefault(k, {})
            if value is None:
                del at[last]
            else:
                at[last] = value
            return spec

        for path, value, field in (
            ("version", 2, "version"), ("version", True, "version"), ("version", "1", "version"), ("name", None, "name"), ("name", "a\x07", "name"),
            ("size.width", 63, "size.width"), ("size.height", 5000, "size.height"), ("size.width", 240.5, "size.width"), ("size.depth", 3, "size.depth"),
            ("sensor", "gpu.magic", "sensor"), ("sensor", "/etc/passwd", "sensor"), ("sensor", ["cpu"], "sensor"), ("sensor", "terminal", "sensor"),
            ("display.type", "script", "display.type"), ("display.type", ["bar"], "display.type"), ("display.minimum", 100, "display.minimum"), ("display.maximum", float("inf"), "display.maximum"),
            ("display.unit", "x" * 9, "display.unit"), ("display.unit", "\x1b[0m", "display.unit"), ("display.command", "ls", "display.command"),
            ("style.opacity", float("nan"), "style.opacity"), ("style.opacity", 2, "style.opacity"), ("style.opacity", True, "style.opacity"),
            ("style.background", "url(x)", "style.background"), ("style.accent", "red", "style.accent"), ("style.font", "/tmp/x.ttf", "style.font"),
            ("thresholds.1.above", 75, "thresholds 2.above"), ("thresholds.0.above", float("-inf"), "thresholds 1.above"), ("thresholds.0.color", "red", "thresholds 1.color"),
            ("thresholds", [{"above": i, "color": "#000000"} for i in range(9)], "thresholds"), ("thresholds", "75", "thresholds"),
            ("refresh", 0, "refresh"), ("refresh", 1.5, "refresh"), ("script", "import os", "script"), ("private", 1, "private"), ("image", "../x.png", "image"),
        ):
            with self.subTest(path=path, value=value), self.assertRaises(Problem) as caught:
                widgetfile.check(change(path, value))
            self.assertEqual(caught.exception.field, field)
        for spec in (None, [], "x", 5, {}):
            with self.assertRaises(Problem):
                widgetfile.check(spec)

    def test_hostile_text(self):
        good = GAUGE.read_text()
        cases = [
            good + "name: again\n", "name: &a x\nversion: *a\n", "!!python/object/apply:os.system ['touch x']", "a: " + "[" * 5000, "{" * 9000, "a: {b: {c: {d: {e: {f: {g: 1}}}}}}",
            "x" * 20000, "\x00", b"\xff\xfe\x00", "refresh: " + "9" * 9000, "name: 2026-99-99", "? [a, b]\n: c", "- 1\n- 2", "", "---\na: 1\n---\nb: 2",
            good.replace("refresh: 1000", "refresh: 1e999"), good.replace("0.85", ".nan"), good.replace("maximum: 100", "maximum: .inf"),
        ]
        started = time.monotonic()
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        with patch.object(subprocess, "Popen", side_effect=AssertionError), patch.object(os, "system", side_effect=AssertionError), patch.object(socket, "socket", side_effect=AssertionError):
            for text in cases:
                with self.subTest(text=text[:40]), self.assertRaises(Problem):
                    widgetfile.parse(text)
        self.assertLess(tracemalloc.get_traced_memory()[1], 30 << 20)
        self.assertLess(time.monotonic() - started, 5)

    def test_refresh_is_kept_within_limits(self):
        spec = widgetfile.read(GAUGE)
        self.assertEqual([widgetfile.build({**spec, "refresh": n}, "cpu")["refresh"] for n in (100, 700, 3_600_000)], [500, 700, 60_000])
        for bad in (499, 60_001, 1000.0, True):
            with self.assertRaises(ValueError):
                theme.validate(layout(widgetfile.build(spec, "cpu") | {"refresh": bad}))

    def test_names(self):
        self.assertEqual(widgetfile.resolve("cpu.temperature", HERE), ("hw.k10temp.0.temp1", True))
        self.assertEqual(widgetfile.resolve("gpu.fan", HERE), ("gpu0.fan", False))
        self.assertEqual(widgetfile.logical("gpu1.temperature", HERE), "gpu1.temperature")
        widgetfile.remember("gpu.temperature", "gpu0.load")
        self.assertEqual(widgetfile.resolve("gpu.temperature", HERE), ("gpu0.load", True))
        for text in ("[]", "{", '{"gpu.temperature": "../x"}', '{"gpu.temperature": 5}'):
            widgetfile.path().write_text(text)
            self.assertEqual(widgetfile.mapped(), {})

    def test_presets(self):
        spec = widgetfile.read(GAUGE)
        widgetfile.keep(spec)
        widgetfile.keep({**spec, "refresh": 5000})
        widgetfile.keep({**spec, "name": "../../GPU / temperature?"})
        self.assertEqual(sorted(widgetfile.presets()), ["../../GPU / temperature?", "GPU Temperature"])
        self.assertEqual({p.parent for p in widgetfile.presets().values()}, {widgetfile.shelf()})
        self.assertEqual(widgetfile.read(widgetfile.presets()["GPU Temperature"])["refresh"], 5000)
        (widgetfile.shelf() / "bad.scrywidget").write_text("nonsense")
        widgetfile.forget("GPU Temperature")
        self.assertEqual(list(widgetfile.presets()), ["../../GPU / temperature?"])


class Drawing(Base):
    def test_colors_by_value(self):
        s = styles.DEFAULTS | {"thresholds": "75 #ffaa00, 85 #ff3333"}
        self.assertEqual([styles.tint(s, v, "#00ffaa") for v in (None, 0, 75, 75.1, 85, 86)], ["#00ffaa"] * 3 + ["#ffaa00"] * 2 + ["#ff3333"])
        self.assertEqual(styles.tint(s | {"warning": 80, "warning_color": "#111111"}, 80, "#00ffaa"), "#111111")
        for bad in ("75", "75 red", "85 #ff3333, 75 #ffaa00", "1 #ffffff, 1 #ffffff", "nan #ffffff", "1 #ffffff;", 5, None):
            with self.assertRaises(ValueError):
                styles.validate({"thresholds": bad})

    def test_scale_and_unit(self):
        s = styles.DEFAULTS | dict(minimum=20, maximum=120)
        self.assertEqual([styles.share(s, v) for v in (0, 20, 70, 120, 500)], [0, 0, 0.5, 1, 1])
        self.assertEqual([styles.measured(*x) for x in (("54°C", "deg"), (47, "%"), ("1.25 MB/s", "°"))], ["54 deg", "47%", "1.25°"])
        with self.assertRaises(ValueError):
            styles.validate(dict(minimum=100))
        w = widgetfile.build(widgetfile.read(GAUGE), "gpu0.temperature")
        cool, hot = (render.tile(w, {"gpu0.temperature": t}) for t in ("50°C", "90°C"))
        self.assertIn((255, 51, 51), [c[1][:3] for c in hot.getcolors(1 << 20)])
        self.assertNotIn((255, 51, 51), [c[1][:3] for c in cool.getcolors(1 << 20)])
        self.assertEqual(render.tile(w, {"gpu0.temperature": "194°F"}).getpixel((120, 5)), hot.getpixel((120, 5)))

    def test_own_pace(self):
        w = widgetfile.build(widgetfile.read(GAUGE), "cpu")
        slow, usual = w | dict(refresh=5000), {k: v for k, v in w.items() if k != "refresh"} | dict(x=300)
        with patch.object(resources, "mode", resources.MODES["balanced"]):
            for widgets, expect in (([slow], [0, 5, 10]), ([slow, usual], list(range(12)))):
                page = runtime.Page(self.root / "x.yaml", layout(*widgets))
                drawn = []

                class Sensors:
                    def sample(self, wanted):
                        return {"cpu": now * 3}

                with patch.object(render, "tile", side_effect=lambda w, v: drawn.append((now, w["x"], v["cpu"])) or styled(w, v)):
                    styled = render.styled
                    for now in range(12):
                        page.frame(Sensors(), now)
                page.close()
                self.assertEqual(sorted({t for t, *_ in drawn}), expect)
                self.assertEqual(sorted({v for _, x, v in drawn if x == 0}), [0, 15, 30])


class Building(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def editor(self, names=HERE):
        e = Editor(layout())
        self.addCleanup(e.deleteLater)
        # Shared by reference with the sensor list in the side panel.
        e.sensors.names.clear()
        e.sensors.names.update(names)
        return e

    def choose(self, field, value):
        self.assertGreaterEqual(field.findData(value), 0, value)
        field.setCurrentIndex(field.findData(value))

    def test_the_example_without_writing_any(self):
        e = self.editor()

        def build():
            d = self.app.activeModalWidget()
            self.choose(d.fields["kind"], "gauge")
            self.choose(d.source, "gpu0.temperature")
            d.label.setText("")
            d.preset(d.presets.findText("Midnight"))
            for key, n in dict(width=240, height=240, minimum=0, maximum=100, opacity=85, background_opacity=0, border=0, font_size=0).items():
                d.fields[key].setValue(n)
            self.choose(d.fields["gradient"], "none")
            with patch.object(W.QColorDialog, "getColor", side_effect=lambda c, *_: type(c)(wanted.pop(0))):
                wanted = ["#ffffff", "#00ffaa"]
                d.colors["foreground"].click()
                d.colors["accent"].click()
            d.bands.more.click()
            d.bands.more.click()
            self.choose(d.pace, 1000)
            self.assertTrue(d.finish.isEnabled(), d.note.text())
            d.finish.click()

        C.QTimer.singleShot(0, build)
        e.create_widget()
        made = deepcopy(e.doc["widgets"][0])
        example = widgetfile.build(widgetfile.read(GAUGE), "gpu0.temperature")
        full = lambda w: {**w, "x": 0, "y": 0, "style": styles.DEFAULTS | w["style"] | {"border_opacity": 0}}
        self.assertEqual(full(made), full(example))

        # Resize, duplicate, save, and open where the sensor is missing.
        e.select({0})
        e.controls["width"].setValue(300)
        e.duplicate()
        self.assertEqual([w["width"] for w in e.doc["widgets"]], [300, 300])
        file = str(self.root / "gauge")
        with patch.object(W.QFileDialog, "getSaveFileName", return_value=(file, "")):
            e.export_widget()
        for choice, always, expect in ((0, False, "gpu0.temperature"), (1, True, "hw.k10temp.0.temp1"), (None, False, None)):
            other = self.editor({k: v for k, v in HERE.items() if not k.startswith("gpu")})

            def match():
                box = self.app.activeModalWidget()
                self.assertIsInstance(box, widgetbox.Match)
                if choice is None:
                    return box.reject()
                box.choice.setCurrentIndex(choice)
                box.always.setChecked(always)
                box.accept()

            C.QTimer.singleShot(0, match)
            with patch.object(W.QFileDialog, "getOpenFileName", return_value=(file + ".scrywidget", "")):
                other.import_widget()
                if expect is None:
                    self.assertEqual(other.doc["widgets"], [])
                    continue
                w = other.doc["widgets"][0]
                self.assertEqual(w["source"], expect)
                self.assertEqual(w["style"], widgetfile.build(widgetfile.read(file + ".scrywidget"), expect)["style"])
                theme.validate(other.doc)
                if always:
                    # Not asked again. A second question would block this test.
                    other.import_widget()
                    self.assertEqual(other.doc["widgets"][1]["source"], expect)
                    widgetfile.path().unlink()

    def test_what_is_wrong_and_where(self):
        e = self.editor()
        d = wizard.Wizard(e)
        self.addCleanup(d.deleteLater)
        self.choose(d.source, "cpu")
        for field, bad, good in (
            (d.fields["minimum"], lambda: d.fields["minimum"].setValue(500), lambda: d.fields["minimum"].setValue(0)),
            (d.source, lambda: d.source.setEditText("nothing"), lambda: d.source.setCurrentIndex(d.source.findData("cpu"))),
            (d.fields["kind"], lambda: self.choose(d.source, "time"), lambda: self.choose(d.source, "cpu")),
        ):
            bad()
            d.changed()
            self.assertTrue(field.property("bad"), d.note.text())
            self.assertFalse(d.finish.isEnabled())
            good()
            d.source.setEditText(d.source.itemText(d.source.currentIndex()))
            d.changed()
            self.assertFalse(field.property("bad"))
            self.assertTrue(d.finish.isEnabled(), d.note.text())
        d.bands.add(50, "#ff0000")
        d.bands.add(40, "#00ff00")
        d.changed()
        self.assertTrue(d.bands.property("bad"))

    def test_sample_data(self):
        e = self.editor()
        d = wizard.Wizard(e)
        self.addCleanup(d.deleteLater)
        seen = []
        with patch.object(d, "draw_preview", side_effect=lambda w, v: seen.append(v.get(w["source"]))):
            self.choose(d.source, "gpu0.temperature")
            d.fields["maximum"].setValue(200)
            d.pretend.setChecked(True)
            d.amount.setValue(50)
            self.assertEqual(seen[-1], "100°C")
            self.choose(d.fields["kind"], "graph")
            self.choose(d.fields["kind"], "value")
            self.choose(d.source, "time")
            self.assertTrue(seen[-1])
        self.assertNotIn("gpu0.temperature", e.values)

    def test_text_window(self):
        box = widgetbox.Text(None, GAUGE.read_text())
        self.addCleanup(box.deleteLater)
        self.assertTrue(box.use.isEnabled())
        box.edit.setPlainText(GAUGE.read_text().replace("maximum: 100", "maximum: -5"))
        self.assertFalse(box.use.isEnabled())
        self.assertIn("Line 10.", box.said.text())

    def test_presets_in_the_builder(self):
        e = self.editor()
        widgetfile.keep(widgetfile.read(GAUGE))
        steps = []

        def first():
            d = self.app.activeModalWidget()
            d.fill_menu()
            steps.append([a.text() for a in d.more.menu().actions() if a.text()])
            C.QTimer.singleShot(0, second)
            d.more.menu().actions()[0].trigger()

        def second():
            d = self.app.activeModalWidget()
            steps.append(d.draft["style"]["thresholds"])
            with patch.object(W.QInputDialog, "getText", return_value=("Mine", True)):
                d.save_preset()
            d.finish.click()

        C.QTimer.singleShot(0, first)
        e.create_widget()
        self.assertEqual(steps[0][:2], ["GPU Temperature", "Save as preset…"])
        self.assertEqual(steps[1], "75 #ffaa00, 85 #ff3333")
        self.assertEqual(len(e.doc["widgets"]), 1)
        self.assertEqual(e.doc["widgets"][0]["refresh"], 1000)
        self.assertEqual(sorted(widgetfile.presets()), ["GPU Temperature", "Mine"])

    def test_a_bad_file_changes_nothing(self):
        e = self.editor()
        bad = self.root / "bad.scrywidget"
        bad.write_text(GAUGE.read_text().replace("radial", "script"))
        before = json.dumps(e.doc)
        with patch.object(W.QFileDialog, "getOpenFileName", return_value=(str(bad), "")), patch.object(W.QMessageBox, "warning") as told:
            e.import_widget()
        self.assertIn("display.type", told.call_args[0][2])
        self.assertEqual(json.dumps(e.doc), before)


if __name__ == "__main__":
    unittest.main()
