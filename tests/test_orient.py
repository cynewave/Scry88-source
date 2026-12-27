import os
import random
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from scry88 import designer, grid, library, media, onboard, orient, theme

APP = designer.W.QApplication.instance() or designer.W.QApplication([])


def widget(x, y, width, height, **extra):
    return dict(
        source="cpu", label="CPU", x=x, y=y, width=width, height=height,
        accent="#ffffff", opacity=1, background_opacity=1, **extra,
    )


def board(*widgets, rotation=90):
    return dict(version=1, rotation=rotation, background="#000000", widgets=list(widgets))


def boxes(doc):
    return [(w["x"], w["y"], w["width"], w["height"]) for w in doc["widgets"]]


class Turning(unittest.TestCase):
    def test_built_in_themes(self):
        files = {p.stem for p in onboard.TEMPLATES.glob("*.yaml")}
        self.assertEqual(files, set(onboard.STARTERS))
        self.assertEqual(len(files), 13)
        for name in onboard.SCENES:
            for rotation in (0, 90, 180, 270):
                doc = onboard.starting_layout(name, rotation)
                self.assertEqual(doc["rotation"], rotation)
                self.assertEqual(grid.overlaps(doc["widgets"]), 0)
                with library.Image.open(onboard.artwork(name, rotation)) as image:
                    self.assertEqual(image.size, theme.validate(doc))
        for name in files:
            with self.subTest(name):
                doc = theme.read(onboard.TEMPLATES / (name + ".yaml"))
                tall = orient.turn(doc, 0)
                self.assertEqual(theme.validate(tall), (480, 1920))
                self.assertEqual(grid.overlaps(tall["widgets"]), 0)
                for a, b in zip(doc["widgets"], tall["widgets"]):
                    if a.get("style", {}).get("kind") == "gauge":
                        self.assertEqual((a["width"], a["height"]), (b["width"], b["height"]))
                self.assertEqual(orient.turn(tall, 90), doc)

    def test_same_side_only_changes_the_angle(self):
        doc = board(widget(3, 7, 333, 99))
        before = deepcopy(doc)
        self.assertEqual(orient.turn(doc, 270), dict(before, rotation=270))
        self.assertEqual(doc, before)

    def test_one_widget_keeps_its_shape(self):
        for box in ((100, 100, 300, 200), (1500, 6, 228, 228)):
            tall = orient.turn(board(widget(*box)), 0)
            self.assertEqual(boxes(tall)[0][2:], box[2:])

    def test_stacks_of_squares_go_side_by_side(self):
        doc = board(*(widget(240 * i + 6, y, 228, 228) for i in range(8) for y in (6, 246)))
        self.assertTrue(all(b[2:] == (228, 228) for b in boxes(orient.turn(doc, 0))))

    def test_full_background_and_special_widgets(self):
        doc = board(
            widget(0, 0, 1920, 480),
            widget(6, 6, 468, 468),
            widget(1200, 6, 700, 460, hidden=True),
            widget(500, 20, 640, 360, lock_ratio=True),
        )
        tall = orient.turn(doc, 0)
        theme.validate(tall)
        self.assertEqual(boxes(tall)[0], (0, 0, 480, 1920))
        self.assertEqual(boxes(tall)[1], (6, 6, 468, 468))
        _, _, width, height = boxes(tall)[3]
        self.assertAlmostEqual(width / height, 640 / 360, delta=0.02)

    def test_banner_is_packed_below(self):
        doc = board(widget(6, 6, 900, 360), widget(960, 6, 900, 360), widget(6, 390, 1908, 84))
        tall = orient.turn(doc, 0)
        self.assertEqual(theme.validate(tall), (480, 1920))
        self.assertEqual(grid.overlaps(tall["widgets"]), 0)
        self.assertGreaterEqual(tall["widgets"][2]["height"], 64)

    def test_any_layout_stays_valid(self):
        chance = random.Random(88)
        for _ in range(400):
            rotation = chance.choice((0, 90))
            size = (1920, 480) if rotation else (480, 1920)
            doc = board(rotation=rotation)
            for _ in range(chance.randint(0, 16)):
                w, h = (chance.randint(64, chance.choice((300, n))) for n in size)
                extra = {k: True for k in ("hidden", "lock_ratio", "locked") if chance.random() < 0.1}
                if chance.random() < 0.2:
                    extra["group"] = chance.randint(1, 3)
                doc["widgets"].append(
                    widget(chance.randint(0, size[0] - w), chance.randint(0, size[1] - h), w, h, **extra)
                )
            new = orient.turn(doc, chance.choice((90, 270) if rotation == 0 else (0, 180)))
            self.assertEqual(theme.validate(new), size[::-1])
            for a, b in zip(doc["widgets"], new["widgets"]):
                self.assertEqual(set(a), set(b))


class Desk(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                {k: str(self.root) for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")},
            )
        )
        self.e = designer.Editor(theme.read(onboard.TEMPLATES / "retro.yaml"))
        self.addCleanup(self.shut)

    def shut(self):
        # Nothing to save, so closing does not ask.
        self.e.original = self.e.snapshot()
        self.e.close()

    def test_menu_turns_and_undoes(self):
        e = self.e
        self.assertEqual(e.facing.text(), "Landscape")
        before = e.snapshot()
        e.select(3)
        e.angles[0].trigger()
        self.assertEqual((e.facing.text(), e.size_px, e.rows), ("Portrait", (480, 1920), {3}))
        self.assertTrue(e.angles[0].isChecked())
        e.angles[90].trigger()
        now = e.snapshot()
        orient.forget(now[0])
        self.assertEqual(now, before)
        e.undo()
        self.assertEqual(e.facing.text(), "Portrait")
        e.undo()
        self.assertEqual(e.snapshot(), before)
        self.assertTrue(e.angles[90].isChecked())
        e.angles[270].trigger()
        self.assertEqual(boxes(e.doc), boxes(before[0]))
        self.assertEqual(e.doc["rotation"], 270)

    def test_edits_survive_turning(self):
        e = self.e
        e.turn(0)
        e.set_accent("#123456")
        changed = [w["accent"] for w in e.doc["widgets"]]
        e.turn(90)
        self.assertEqual([w["accent"] for w in e.doc["widgets"]], changed)

    def test_wallpaper_follows(self):
        from PIL import Image

        path = self.root / "wall.png"
        Image.new("RGB", (64, 32), "blue").save(path)
        self.e.set_wall(media.Background(path), media.Crop(2, 0.2, 0.3))
        self.e.turn(0)
        self.assertEqual(self.e.wall.size, (480, 1920))
        self.assertEqual(self.e.crop, media.Crop(2, 0.2, 0.3))

    def test_paired_art_in_gallery(self):
        for angle in (90, 180):
            self.e.turn(angle)
            gallery = library.ThemeManager(self.e)
            self.addCleanup(gallery.deleteLater)
            for name in onboard.SCENES:
                gallery.search.setText(name)
                self.assertEqual(gallery.fitted, onboard.starting_layout(name, angle))
                self.assertEqual(Path(gallery.binding()[0]), onboard.artwork(name, angle))
                self.assertIsNotNone(gallery.art(gallery.path))
            gallery.apply()
            self.assertEqual(self.e.source.path, onboard.artwork(name, angle))
            other = 0 if angle == 90 else 90
            self.e.turn(other)
            self.assertEqual(self.e.source.path, onboard.artwork(name, other))
            self.e.undo()
            self.assertEqual(self.e.source.path, onboard.artwork(name, angle))

    def test_themes_follow_the_dashboard(self):
        self.e.turn(180)
        page = library.ThemeManager(self.e)
        self.addCleanup(page.deleteLater)
        self.assertEqual(len(page.names), len(onboard.STARTERS))
        page.search.setText("neon")
        self.assertIn("portrait", page.info.text())
        page.apply()
        self.assertEqual(self.e.doc["rotation"], 180)
        self.assertEqual(self.e.size_px, (480, 1920))
        # Sharing or duplicating keeps the theme as it was made.
        self.assertEqual(page.doc["rotation"], 90)
        self.e.turn(90)
        page.reload(page.path)
        self.assertIn("landscape", page.info.text())
        self.assertEqual(page.path.stem, "neon")


if __name__ == "__main__":
    unittest.main()
