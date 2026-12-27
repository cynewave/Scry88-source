import io
import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import arrange, backup, grid, lianli, matching, media, orient, profile, resources, runtime, sensors, theme, ui
from scry88.designer import Editor
from scry88.qt import C, G, W


def widget(x, y, width=200, height=100, **more):
    return dict(source="cpu", label="CPU", accent="#53ead6", x=x, y=y, width=width, height=height, opacity=1, background_opacity=0.9, style={"kind": "value"}) | more


def sixteen(rotation=90):
    doc = json.loads(json.dumps(theme.read("examples/styled-16.yaml")))
    return doc if doc["rotation"] == rotation else orient.turn(doc, rotation)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root / k) for k in ("CONFIG", "STATE", "DATA")}))

    def editor(self, *widgets, doc=None, **more):
        e = Editor(doc or dict(version=1, rotation=90, background="#000000", widgets=list(widgets)), **more)
        self.addCleanup(e.deleteLater)
        return e


class Sides(Base):
    def geometry(self, doc):
        return [(w["x"], w["y"], w["width"], w["height"]) for w in doc["widgets"]]

    def test_rotate_edit_save_reopen_and_back(self):
        doc = sixteen()
        doc["widgets"][0]["group"] = doc["widgets"][1]["group"] = 7
        doc["widgets"][2]["locked"] = True
        doc["widgets"][3]["lock_ratio"] = True
        Image.new("RGB", (400, 300), "#204060").save(self.root / "wall.png")
        e = self.editor(doc=deepcopy(doc), wall=str(self.root / "wall.png"), crop=media.Crop(2, 0.25, 0.75))
        wide = self.geometry(e.doc)
        e.turn(0)
        self.assertEqual(len(e.doc["widgets"]), 16)
        # Arrange the tall side by hand, with other framing.
        w = e.doc["widgets"][5]
        w.update(x=17, y=23, width=77, height=99)
        e.crop = media.Crop(1.5, 0.1, 0.2)
        tall = self.geometry(e.doc)
        path = self.root / "both.yaml"
        theme.write(path, e.doc)
        again = self.editor(doc=theme.read(path), wall=str(self.root / "wall.png"), crop=e.crop)
        again.turn(90)
        self.assertEqual(self.geometry(again.doc), wide)
        self.assertEqual(again.crop, media.Crop(2, 0.25, 0.75))
        self.assertEqual([w.get("group") for w in again.doc["widgets"][:2]], [7, 7])
        self.assertTrue(again.doc["widgets"][2]["locked"] and again.doc["widgets"][3]["lock_ratio"])
        theme.validate(again.doc)
        again.turn(180)
        self.assertEqual((self.geometry(again.doc), again.crop), (tall, media.Crop(1.5, 0.1, 0.2)))
        again.undo()
        self.assertEqual((self.geometry(again.doc), again.crop), (wide, media.Crop(2, 0.25, 0.75)))
        # Two versions, side by side
        names = backup.dashboard_changes(theme.read(path), again.doc)
        self.assertIn("Orientation", names)

    def test_new_widget_finds_room(self):
        e = self.editor(widget(0, 0, 480, 480), widget(500, 0, 480, 200))
        e.turn(0)
        before = self.geometry(e.doc)
        e.turn(90)
        e.insert(widget(0, 0, 300, 200))
        e.turn(0)
        self.assertEqual(self.geometry(e.doc)[:2], before)
        self.assertEqual(grid.overlaps(e.doc["widgets"]), 0)
        self.assertEqual(len(e.tiles), 3)

    def test_again_from_the_other_side(self):
        e = self.editor(widget(0, 0, 480, 480), widget(500, 0, 480, 200))
        e.arrange_again()
        self.assertEqual(e.undo_stack, [])
        e.turn(0)
        first = self.geometry(e.doc)
        e.doc["widgets"][0].update(x=0, y=1000)
        e.arrange_again()
        self.assertEqual(self.geometry(e.doc), first)
        e.turn(90)
        self.assertEqual(self.geometry(e.doc), [(0, 0, 480, 480), (500, 0, 480, 200)])

    def test_clip_framing_belongs_to_its_side(self):
        w = widget(0, 0, 300, 300, source="photo", clip="0" * 32, style=dict(kind="photo", zoom=200, pan_x=1000))
        doc = dict(version=1, rotation=90, background="#000000", widgets=[w])
        tall, _ = orient.pair(doc, 0)
        tall["widgets"][0]["style"].update(zoom=300)
        wide, _ = orient.pair(tall, 90)
        self.assertEqual(wide["widgets"][0]["style"], w["style"])
        self.assertEqual(orient.pair(wide, 0)[0]["widgets"][0]["style"]["zoom"], 300)

    def test_bad_other_side(self):
        for bad in (5, {}, dict(x=0, y=0, width=300, height=63), dict(x=400, y=0, width=300, height=100), dict(x=0, y=0, width=300, height=100, zoom=9000), dict(x=0, y=0, width=300, height=100, path="/x")):
            with self.assertRaises(ValueError):
                theme.validate(dict(version=1, rotation=90, background="#000000", widgets=[widget(0, 0, other=bad)]))
        for bad in (dict(zoom=float("nan"), x=0, y=0), dict(zoom=1, x=2, y=0), dict(zoom=1)):
            with self.assertRaises(ValueError):
                theme.validate(dict(version=1, rotation=90, background="#000000", widgets=[], other=bad))


class Together(Base):
    def test_gaps(self):
        row = [widget(10, 0), widget(230, 50), widget(700, 0)]
        arrange.spread(row, 0, 24, 1920)
        self.assertEqual([w["x"] for w in row], [10, 234, 458])
        with self.assertRaises(ValueError):
            arrange.spread(row, 0, 900, 1920)
        # A group moves as one.
        row = [widget(0, 0, group=1), widget(210, 0, group=1), widget(900, 0)]
        arrange.spread(row, 0, 5, 1920)
        self.assertEqual([w["x"] for w in row], [0, 210, 415])

    def test_equal_gap_marks(self):
        others = [(0, 100, 0, 100), (500, 600, 0, 100), (0, 1000, 300, 400)]
        self.assertEqual(grid.rhythm(0, (240, 100, 0, 100), others)[0][:2], (250, 150))
        line = [(0, 100, 0, 100), (120, 220, 0, 100)]
        self.assertEqual(grid.rhythm(0, (238, 50, 0, 100), line), [(240, 20, ((100, 120), (220, 240)))])
        line = [(500, 600, 0, 100), (630, 700, 0, 100)]
        self.assertEqual(grid.rhythm(0, (420, 50, 0, 100), line)[0][:2], (420, 30))
        self.assertEqual(grid.rhythm(0, (0, 50, 200, 300), line), [])

    def test_dragging_catches_equal_gaps(self):
        e = self.editor(widget(0, 0, 100, 100), widget(131, 7, 100, 100), widget(400, 190, 100, 100))
        e.canvas["mode"] = "guides"
        e.select({2})
        event = MagicMock()
        event.modifiers.return_value = C.Qt.KeyboardModifier.NoModifier
        # 31 px beside its neighbour, like the first two. Nothing else is near.
        e.drag(e.snapshot()[0], C.QPointF(-141, -160), event)
        self.assertEqual(e.doc["widgets"][2]["x"], 262)
        self.assertTrue(e.gaps[0].isVisible())
        e.show_grid()
        self.assertFalse(e.gaps[0].isVisible())

    def test_linked_sizes(self):
        e = self.editor(widget(0, 0), widget(300, 0, 150, 150), widget(1800, 0, 100, 100), widget(600, 0, 90, 90))
        e.select({0, 1, 2})
        e.link_sizes()
        self.assertEqual([w["width"] for w in e.doc["widgets"]], [200, 200, 200, 90])
        self.assertEqual(e.doc["widgets"][2]["x"], 1720)
        e.select({1})
        e.controls["width"].setValue(260)
        self.assertEqual([w["width"] for w in e.doc["widgets"]], [260, 260, 260, 90])
        theme.validate(e.doc)
        e.undo()
        self.assertEqual([w["width"] for w in e.doc["widgets"]], [200, 200, 200, 90])
        e.select({2})
        e.toggle("locked")
        e.select({0})
        e.controls["height"].setValue(120)
        self.assertEqual([w["height"] for w in e.doc["widgets"]], [120, 120, 100, 90])
        e.unlink_sizes()
        e.controls["height"].setValue(130)
        self.assertEqual([w["height"] for w in e.doc["widgets"]], [130, 120, 100, 90])

    def test_same_size_and_padding(self):
        e = self.editor(widget(0, 0, style=dict(kind="value", padding=30)), widget(300, 0, 150, 150), widget(600, 0))
        e.select({0, 1})
        e.same_size("width")
        e.same_padding()
        self.assertEqual([(w["width"], w["height"], w["style"].get("padding")) for w in e.doc["widgets"]], [(200, 100, 30), (200, 150, 30), (200, 100, None)])

    def test_copied_style(self):
        a = widget(0, 0, opacity=0.5, accent="#ff0000", style=dict(kind="gauge", radius=3, font="Mono", maximum=300, thresholds="5 #ffffff"))
        e = self.editor(a, widget(300, 0, label="OTHER"), dict(widget(600, 0), source="text"))
        e.select({0})
        e.copy_style()
        e.select({1, 2})
        e.paste_style()
        for w, kind in zip(e.doc["widgets"][1:], ("value", "value")):
            self.assertEqual((w["accent"], w["opacity"], w["style"]["radius"], w["style"]["font"], w["style"]["kind"]), ("#ff0000", 0.5, 3, "Mono", kind))
            self.assertNotIn("maximum", w["style"])
        self.assertEqual(e.doc["widgets"][1]["label"], "OTHER")
        theme.validate(e.doc)
        e.undo()
        self.assertEqual(e.doc["widgets"][1]["accent"], "#53ead6")


class Colors(Base):
    def test_colors_and_exceptions(self):
        e = self.editor(widget(0, 0), widget(300, 0), widget(600, 0, accent="#123456"), widget(900, 0, locked=True))
        box = matching.Colors(e)
        self.addCleanup(box.deleteLater)
        box.follow(None)
        self.assertEqual([w["accent"] for w in e.doc["widgets"]], ["#53ead6"] * 4)
        with patch.object(W.QColorDialog, "getColor", return_value=G.QColor("#ff0000")):
            box.pick("main")
            box.pick("card")
        box.accept()
        self.assertEqual([w["accent"] for w in e.doc["widgets"]], ["#ff0000"] * 3 + ["#53ead6"])
        self.assertEqual(e.doc["widgets"][0]["style"]["fill"], "#ff0000")
        self.assertEqual(len(e.undo_stack), 1)
        theme.validate(e.doc)
        # A color chosen for one widget is its own from then on.
        before = e.snapshot()
        e.doc["widgets"][1]["accent"] = "#00ff00"
        e.record(before)
        self.assertNotIn("accent", e.doc["widgets"][1]["uses"])
        self.assertIn("fill", e.doc["widgets"][1]["uses"])
        matching.recolor(e.doc, "main", "#0000ff")
        self.assertEqual([w["accent"] for w in e.doc["widgets"]], ["#0000ff", "#00ff00", "#0000ff", "#53ead6"])

    def test_the_panel_needs_none_of_it(self):
        doc = dict(version=1, rotation=90, background="#000000", widgets=[widget(0, 0)])
        plain = runtime.render.render(doc, {"cpu": 5}).tobytes()
        matching.follow(doc, doc["widgets"])
        doc["widgets"][0]["linked"] = 1
        self.assertEqual(runtime.render.render(orient.pair(orient.pair(doc, 0)[0], 90)[0], {"cpu": 5}).tobytes(), plain)
        for bad in ({"accent": "nothing"}, {"font": "main"}, 5):
            with self.assertRaises(ValueError):
                theme.validate({**doc, "widgets": [widget(0, 0, uses=bad)]})


class Fading(Base):
    def play(self, transition, still=False, seconds=6):
        (self.root / "run").mkdir(mode=0o700, exist_ok=True)
        for name, color in (("a", "#000000"), ("b", "#ffffff")):
            theme.write(self.root / f"{name}.yaml", dict(version=1, rotation=0, background=color, widgets=[]))
        path = self.root / "p.scryprofile"
        plan = dict(version=1, pages=[dict(layout="a.yaml", seconds=3), dict(layout="b.yaml", seconds=60)])
        theme.write_yaml(path, plan | ({"transition": "fade"} if transition else {}))
        if still:
            resources.change(still=True)
        clock, sent = [1000.0], []
        panel = MagicMock(port="1-3", serial="x")
        panel.__enter__.return_value = panel
        panel.frame.side_effect = lambda data: sent.append(Image.open(io.BytesIO(data)).convert("L").getpixel((5, 5)))
        control = MagicMock(reload=False, override=None, request="", measure=False, dismiss=False, show=None, preview=None)

        def wait(n):
            clock[0] += max(n, 0.01)
            if clock[0] > 1000 + seconds:
                raise KeyboardInterrupt

        with (
            patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root / "run")), patch.object(lianli, "Panel", return_value=panel), patch.object(sensors, "nvidia", return_value=[]),
            patch.object(runtime.time, "monotonic", side_effect=lambda: clock[0]), patch.object(runtime.time, "sleep", side_effect=wait),
            self.assertRaises(KeyboardInterrupt),
        ):
            runtime.run(path, usb=True, port="1-3", controls=control, power=MagicMock(resumed=False, sleeping=False, poll=lambda: False))
        return sent

    def test_fade(self):
        sent = self.play(True)
        steps = [v for v in sent if 10 < v < 245]
        self.assertEqual(len(steps), 3)
        self.assertEqual(steps, sorted(steps))
        self.assertGreater(sent[-1], 245)

    def test_none_unless_asked_and_with_reduced_motion(self):
        self.assertFalse([v for v in self.play(False) if 10 < v < 245])
        self.assertFalse([v for v in self.play(True, still=True) if 10 < v < 245])

    def test_desktop_setting(self):
        self.assertFalse(resources.still())
        config = Path(os.environ["XDG_CONFIG_HOME"])
        config.mkdir(parents=True, exist_ok=True)
        (config / "kdeglobals").write_text("[KDE]\nAnimationDurationFactor=0.5\n")
        self.assertFalse(resources.still())
        (config / "kdeglobals").write_text("[KDE]\nAnimationDurationFactor=0\n")
        self.assertTrue(resources.still())
        resources.path().parent.mkdir(parents=True, exist_ok=True)
        resources.path().write_text('{"mode": "eco", "ease": false}')
        self.assertEqual(resources.load(), {"mode": "eco", "ease": False, "still": False}, "Settings of the version before")
        with self.assertRaises(ValueError):
            profile.validate(dict(version=1, pages=[dict(layout="a.yaml", seconds=1)], transition="spin"))


if __name__ == "__main__":
    unittest.main()
