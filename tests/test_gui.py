import os
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import designer as d
from scry88 import theme


class Designer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = d.W.QApplication.instance() or d.W.QApplication([])

    def test_edit(self):
        for path in ("portrait", "landscape"):
            e = d.Editor(theme.read("examples/" + path + ".yaml"))
            e.show()
            self.app.processEvents()
            e.add()
            e.controls["opacity"].setValue(35)
            e.controls["width"].setValue(150)
            e.current().setPos(10000, 10000)
            e.inspect()
            w = e.doc["widgets"][-1]
            self.assertEqual(w["opacity"], 0.35)
            self.assertEqual(w["width"], 150)
            theme.validate(e.doc)
            e.remove()
            self.assertEqual(len(e.tiles), 4)
            e.close()
