"""Free, guided and grid placement, driven by real mouse and key events."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from scry88 import designer, grid, theme
from scry88.qt import C, G, W


class Placement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=folder.name))
        self.root = Path(folder.name)
        self.e = self.editor()

    def editor(self):
        doc = theme.read("examples/landscape.yaml")
        for w, x in zip(doc["widgets"], (13, 507, 990, 1430)):
            w.update(x=x, y=17, width=301, height=203)
        e = designer.Editor(doc)
        e.resize(1300, 700)
        e.show()
        self.app.processEvents()
        e.fit()
        self.addCleanup(e.close)
        self.addCleanup(lambda: setattr(e, "original", e.snapshot()))
        return e

    def drag(self, start, end, key=C.Qt.KeyboardModifier.NoModifier):
        view = self.e.view.viewport()
        left, none = C.Qt.MouseButton.LeftButton, C.Qt.MouseButton.NoButton
        kinds = C.QEvent.Type
        a, b = (
            C.QPointF(self.e.view.mapFromScene(C.QPointF(*p))) for p in (start, end)
        )
        for kind, p, button, held, mods in (
            (kinds.MouseButtonPress, a, left, left, C.Qt.KeyboardModifier.NoModifier),
            (kinds.MouseMove, (a + b) / 2, none, left, key),
            (kinds.MouseMove, b, none, left, key),
            (kinds.MouseButtonRelease, b, left, none, key),
        ):
            where = C.QPointF(view.mapToGlobal(p.toPoint()))
            self.app.sendEvent(view, G.QMouseEvent(kind, p, where, button, held, mods))

    def key(self, key, mods=C.Qt.KeyboardModifier.NoModifier):
        self.app.sendEvent(
            self.e.view, G.QKeyEvent(C.QEvent.Type.KeyPress, key, mods)
        )

    def box(self, i=0):
        w = self.e.doc["widgets"][i]
        return w["x"], w["y"], w["width"], w["height"]

    def test_grid_move_resize_and_undo(self):
        self.e.placement.modes["grid"].trigger()
        self.assertTrue(self.e.lines.isVisible())
        old = self.box()
        self.drag((150, 120), (280, 250))
        x, y, w, h = self.box()
        self.assertEqual((w, h), old[2:])
        for pos, size in ((x, w), (y, h)):
            self.assertTrue((pos - 6) % 60 == 0 or (pos + size + 6) % 60 == 0)
        self.assertEqual(self.e.lines.zValue(), 0)
        self.drag((x + w - 6, y + h - 6), (x + w + 70, y + h + 70))
        x, y, w, h = self.box()
        self.assertEqual(((x + w + 6) % 60, (y + h + 6) % 60), (0, 0))
        self.e.undo()
        self.e.undo()
        self.assertEqual(self.box(), old)

    def test_free_guides_and_alt(self):
        self.e.placement.modes["guides"].trigger()
        self.drag((150, 120), (150 + 499, 320))
        self.assertEqual(self.box()[0], 507)
        self.assertFalse(any(g.isVisible() for g in self.e.guides))
        self.e.undo()
        self.e.placement.modes["free"].trigger()
        self.drag((150, 120), (150 + 499, 320))
        free = self.box()
        self.assertNotEqual(free[0], 507)
        self.assertLess(abs(free[0] - 512), 4)
        self.e.undo()
        self.e.placement.modes["grid"].trigger()
        self.drag((150, 120), (150 + 499, 320), C.Qt.KeyboardModifier.AltModifier)
        self.assertEqual(self.box(), free)

    def test_selection_moves_as_one(self):
        self.e.placement.modes["grid"].trigger()
        self.e.select({0, 1})
        self.drag((150, 120), (260, 230))
        self.assertEqual(self.box(1)[0] - self.box(0)[0], 494)
        left, right = self.box(0)[0], self.box(1)[0] + self.box(1)[2]
        self.assertTrue((left - 6) % 60 == 0 or (right + 6) % 60 == 0)

    def test_arrow_keys(self):
        self.e.placement.modes["grid"].trigger()
        self.e.select({0})
        self.key(C.Qt.Key.Key_Right)
        self.assertEqual(self.box()[0], 66)
        self.key(C.Qt.Key.Key_Right)
        self.assertEqual(self.box()[0], 126)
        self.key(C.Qt.Key.Key_Left, C.Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.box()[0], 125)
        self.key(C.Qt.Key.Key_Left)
        self.assertEqual(self.box()[0], 66)

    def test_fit_everything_except_locked(self):
        self.e.doc["widgets"][3]["locked"] = True
        old = self.box(3)
        self.e.placement.modes["grid"].trigger()
        self.e.placement.tidy.trigger()
        self.assertEqual(self.box(3), old)
        for i in range(3):
            x, y, w, h = self.box(i)
            self.assertEqual([(x - 6) % 60, (y - 6) % 60], [0, 0])
            self.assertEqual([(w + 12) % 60, (h + 12) % 60], [0, 0])
        theme.validate(self.e.doc)
        self.e.undo()
        self.assertEqual(self.box(), (13, 17, 301, 203))

    def test_new_widget_lands_on_grid(self):
        self.e.placement.modes["grid"].trigger()
        w = dict(self.e.doc["widgets"][0], width=300, height=140)
        self.e.place(w)
        self.assertEqual([(w["x"] - 6) % 60, (w["y"] - 6) % 60], [0, 0])
        self.assertEqual(grid.overlaps([w, *self.e.doc["widgets"]]), 0)

    def test_choice_is_remembered_and_checked(self):
        self.e.placement.modes["grid"].trigger()
        self.e.placement.step.setCurrentIndex(grid.STEPS.index(120))
        self.assertEqual(self.editor().canvas, {"mode": "grid", "step": 120, "gap": 12})
        for bad in ("{", "[]", json.dumps({"mode": "grid", "step": 0, "gap": 12})):
            grid.path().write_text(bad)
            self.assertEqual(grid.load(), grid.DEFAULTS)

    def test_every_grid_stays_inside_and_apart(self):
        for size in ((480, 1920), (1920, 480)):
            for step in grid.STEPS:
                self.assertEqual([n % step for n in size], [0, 0])
                for gap in grid.GAPS:
                    for x in range(0, size[0] - 64, 37):
                        for width in (64, 227, size[0]):
                            width = min(width, size[0] - x)
                            w = dict(x=x, y=size[1] - 64, width=width, height=64)
                            box = grid.fit(w, size, step, gap)
                            for axis, (p, d) in enumerate((("x", "width"), ("y", "height"))):
                                self.assertGreaterEqual(box[p], 0)
                                self.assertGreaterEqual(box[d], 64)
                                self.assertLessEqual(box[p] + box[d], size[axis])
                            p = grid.move(x, width, size[0], step, gap)
                            self.assertTrue(0 <= p <= size[0] - width)


if __name__ == "__main__":
    unittest.main()
