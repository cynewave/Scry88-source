"""Files made by earlier versions must open in every later 1.x version.

tests/fixtures/v1 is frozen. Add new files beside the old ones, and never change those.
docs/compatibility.md holds the promise these tests keep."""

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import adapters, displays, feeds, media, online, packs, portable, profile, render, resources, theme, widgetfile

V1 = Path(__file__).parent / "fixtures/v1"


class V1Files(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root) for k in ("CONFIG", "STATE", "DATA")}))

    def test_the_fixtures_are_unchanged(self):
        listed = dict(reversed(line.split()) for line in (V1 / "SHA256SUMS").read_text().splitlines())
        self.assertEqual(set(listed), {p.name for p in V1.iterdir()} - {"SHA256SUMS"})
        for name, digest in listed.items():
            self.assertEqual(hashlib.sha256((V1 / name).read_bytes()).hexdigest(), digest, name)

    def test_dashboards(self):
        for path in V1.glob("*.yaml"):
            doc = theme.read(path)
            render.render(doc, {"cpu": 50})
            theme.write(self.root / "again.yaml", doc)
            self.assertEqual(theme.read(self.root / "again.yaml"), doc, "Opening and saving keeps everything")

    def test_schedules(self):
        for path in V1.glob("*.scryprofile"):
            plan = profile.Playlist(path)
            self.assertEqual(len(plan.docs), 2)

    def test_theme(self):
        doc, wall, crop, *_ = portable.unpack(V1 / "theme.scrytheme", self.root / "assets", lambda *_: True)
        self.assertEqual(crop, media.Crop(2, 0.25, 0.75))
        self.assertEqual(len(doc["widgets"]), 10)
        self.assertTrue(Path(wall).is_file())

    def test_widget_and_pack(self):
        self.assertEqual(widgetfile.read(V1 / "gauge.scrywidget"), widgetfile.read(Path("examples/gpu-temperature.scrywidget") if Path("examples").is_dir() else V1 / "gauge.scrywidget"))
        pack = packs.read(V1 / "pack.scrypack")
        packs.install(pack)
        self.assertEqual(len(packs.installed()), 1)

    def test_data(self):
        self.assertEqual(feeds.read(self.copy("data.json", 0o600))["name"], "Fixture")

    def copy(self, name, mode=0o600):
        path = self.root / "scry88" / name
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(V1 / name, path)
        path.chmod(mode)
        return path

    def test_settings(self):
        for name in ("resources.json", "displays.json", "sources.json"):
            self.copy(name)
        self.assertEqual(resources.load()["mode"], "eco")
        self.assertEqual([r["id"] for r in displays.load()], ["main", "2"])
        self.assertEqual([s["id"] for s in online.load()], ["weather", "home"])


class Newer(unittest.TestCase):
    """A file of a later version is refused with a clear reason, and never half understood."""

    def test_words(self):
        doc = theme.read(V1 / "full-dashboard.yaml")
        with self.assertRaisesRegex(ValueError, "newer version of Scry88"):
            theme.validate(doc | {"version": 2, "something": 1})
        with self.assertRaisesRegex(ValueError, "newer version of Scry88"):
            profile.validate({"version": 2, "anything": 1})
        for bad in (0, "1", True, None, 1.0):
            with self.assertRaises(ValueError):
                theme.validate(doc | {"version": bad})
        data = json.loads((V1 / "data.json").read_text())
        with self.assertRaisesRegex(ValueError, "reads version 1"):
            feeds.check(data | {"version": 2, "extra": 1}, "data")

    def test_contracts_have_their_own_versions(self):
        self.assertEqual((feeds.VERSION, widgetfile.VERSION, packs.VERSION, adapters.VERSION), (1, 1, 1, 1))


if __name__ == "__main__":
    unittest.main()
