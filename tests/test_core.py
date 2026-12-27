import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from scry88 import lianli, render, theme


class Core(unittest.TestCase):
    def setUp(self):
        self.doc = theme.read("examples/portrait.yaml")

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "saved.yaml"
            theme.write(p, self.doc)
            self.assertEqual(theme.read(p), self.doc)

    def test_invalid_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "bad.yaml"
            for data in [
                "version: 1\n" + Path("examples/portrait.yaml").read_text(),
                "a: &a [*a]",
                "a: !!str test",
                "[[[[[[[a]]]]]]]",
                " " * 65537,
            ]:
                p.write_text(data)
                with self.assertRaises((ValueError, yaml.YAMLError)):
                    theme.read(p)

    def test_limits(self):
        for k, v in [
            ("opacity", float("nan")),
            ("width", 10000),
            ("x", True),
            ("source", "shell"),
            ("path", "file"),
        ]:
            with self.assertRaises(ValueError):
                theme.validate(
                    {**self.doc, "widgets": [{**self.doc["widgets"][0], k: v}]}
                )

    def test_transparent(self):
        w = self.doc["widgets"][0]
        w["opacity"] = 0
        self.assertIsNone(render.tile(w, {}).getbbox())
        w.update(opacity=1, background_opacity=0)
        im = render.tile(w, {})
        self.assertIsNotNone(im.getbbox())
        self.assertEqual(im.getpixel((30, 30))[3], 0)

    def test_render(self):
        for name, size in [("portrait", (480, 1920)), ("landscape", (1920, 480))]:
            doc = theme.read("examples/" + name + ".yaml")
            im = render.render(doc, render.Sensors().sample())
            self.assertEqual(im.size, size)
            self.assertLessEqual(len(lianli.jpeg(im, doc["rotation"])), 512000)

    def test_usb_mock(self):
        with patch.object(lianli, "find", return_value=("fake", "fake")):
            dev = lianli.Panel()
        with patch.object(dev, "transfer", side_effect=[516, 0, 512]) as transfer:
            dev.frame(b"jpeg")
            self.assertEqual(
                [len(x.args[1]) for x in transfer.call_args_list], [516, 512, 512]
            )
