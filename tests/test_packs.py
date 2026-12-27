import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import clips, library, media, packbox, packs, store, theme, ui, widgetfile
from scry88.qt import C, W

ABOUT = dict(id="night-set", name="Night set", release="1.0", author="Ann Example", license="CC-BY-4.0", about="Two quiet dashboards.")


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "home"
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.home / k) for k in ("CONFIG", "STATE", "DATA")}))
        Image.new("RGB", (64, 40), "#204060").save(self.root / "wall.png")
        self.doc = json.loads(json.dumps(theme.read("examples/landscape.yaml")))
        self.gauge = widgetfile.read("examples/gpu-temperature.scrywidget")
        self.items = [packs.Item("theme", "Night", self.doc, str(self.root / "wall.png")), packs.Item("theme", "Plain", self.doc), packs.Item("widget", "Gauge", self.gauge)]

    def make(self, name="a.scrypack", items=None, **about):
        return packs.build(self.root / name, ABOUT | about, items or self.items)

    def everything(self):
        return {str(p.relative_to(self.home)): store.digest(p.read_bytes()) for p in self.home.rglob("*") if p.is_file()}

    def rewrite(self, change=lambda data, files: None, extra=(), name="b.scrypack", raw=lambda z: None, resum=True):
        """The good pack with something altered, and its hashes made to fit."""
        self.make()
        with zipfile.ZipFile(self.root / "a.scrypack") as z:
            files = {i.filename: z.read(i) for i in z.infolist()}
        data = json.loads(files.pop("pack.json"))
        change(data, files)
        if resum:
            data["files"] = {n: {"size": len(v), "sha256": store.digest(v)} for n, v in files.items()}
        with zipfile.ZipFile(self.root / name, "w") as z:
            z.writestr("pack.json", json.dumps(data))
            for n, v in files.items():
                z.writestr(n, v)
            for n, v in extra:
                z.writestr(n, v)
            raw(z)
        return self.root / name


class Archive(Base):
    def test_round_trip(self):
        pack = self.make()
        self.assertEqual([(i.kind, i.name) for i in pack.items], [("theme", "Night"), ("theme", "Plain"), ("widget", "Gauge")])
        self.assertEqual(pack.items[2].data["sensor"], "gpu.temperature")
        self.assertEqual((pack.private, pack.outside), ([], []))
        self.assertEqual(self.everything(), {}, "Looking at a pack stores nothing")

    def test_refused(self):
        def set_(key, value):
            return lambda data, files: data.__setitem__(key, value)

        def item(key, value, n=0):
            return lambda data, files: data["items"][n].__setitem__(key, value)

        def swap(name, value):
            return lambda data, files: files.__setitem__(name, value)

        bad = theme.encode(self.doc).replace(b"version: 1", b"version: 9")
        link = zipfile.ZipInfo("items/9")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        packed = zipfile.ZipInfo("items/9")
        packed.compress_type = zipfile.ZIP_DEFLATED
        cases = dict(
            newer=dict(change=set_("version", 2)), needs=dict(change=set_("needs", "99")), screens=dict(change=set_("screens", ["100x100"])),
            id=dict(change=set_("id", "../../x")), license=dict(change=set_("license", "none")), field=dict(change=set_("post_install", "sh")),
            author=dict(change=set_("author", "a\nb")), release=dict(change=set_("release", 1.0)), empty=dict(change=set_("items", [])),
            name=dict(change=item("name", "../../evil")), kind=dict(change=item("kind", "plugin")), file=dict(change=item("file", "pack.json")),
            same=dict(change=item("name", "Night", 1)), wallpaper=dict(change=item("wallpaper", "items/2")), crop=dict(change=item("crop", {"zoom": float("nan"), "x": 0, "y": 0})),
            layout=dict(change=swap("items/1", bad)), widget=dict(change=swap("items/3", b"name: !!python/name:os.system x")),
            unused=dict(change=lambda data, files: files.update({"items/9": b"x"})),
            traversal=dict(extra=[("../evil.yaml", b"x")]), absolute=dict(extra=[("/tmp/evil", b"x")]), stranger=dict(extra=[("run.sh", b"x")]),
            twice=dict(extra=[("items/1", b"x")]), link=dict(raw=lambda z: z.writestr(link, "/etc/passwd")), squeezed=dict(raw=lambda z: z.writestr(packed, b"0" * 100000)),
            tampered=dict(change=swap("items/2", theme.encode({**self.doc, "background": "#123456"})), resum=False),
            many=dict(extra=[(f"items/{i}", b"x") for i in range(4, 60)]),
        )
        import warnings

        for name, how in cases.items():
            with self.subTest(name), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with self.assertRaises(ValueError) as told:
                    packs.read(self.rewrite(**how))
                self.assertLess(len(str(told.exception)), 200)
        good = (self.root / "a.scrypack").read_bytes()
        for name, data in dict(short=good[:-5], empty=b"", text=b"hello" * 50, middle=good[:900] + b"XX" + good[902:], trailing=good + b"x").items():
            (self.root / "c.scrypack").write_bytes(data)
            with self.subTest(name), self.assertRaises(ValueError):
                packs.read(self.root / "c.scrypack")
        with patch.object(packs, "LIMIT", 1000), self.assertRaises(ValueError):
            packs.read(self.root / "a.scrypack")
        self.assertEqual(self.everything(), {})

    def test_personal_parts_are_left_out(self):
        doc = deepcopy(self.doc)
        doc["widgets"][0]["visible"] = {"when": "running", "app": "secret-app"}
        self.make(items=[packs.Item("theme", "A", doc)])
        self.assertNotIn(b"secret-app", (self.root / "a.scrypack").read_bytes())


class Storing(Base):
    def test_install_and_remove(self):
        mine = library.save_copy("Night", self.doc)
        widgetfile.keep({**self.gauge, "name": "Gauge"})
        before = self.everything()
        record = packs.install(self.make())
        self.assertEqual(sorted(p.name for p in library.directory().glob("*.yaml")), ["Night 2.yaml", "Night.yaml", "Plain.yaml"])
        self.assertEqual(sorted(widgetfile.presets()), ["Gauge", "Gauge 2"])
        wall, _ = media.load_binding(library.directory() / "Night 2.yaml")
        self.assertTrue(Path(wall).is_file())
        self.assertEqual(record["media"], [wall])
        self.assertEqual(theme.read(library.directory() / "Plain.yaml"), self.doc)
        self.assertEqual(packs.remove("night-set"), [])
        self.assertEqual(self.everything(), before)
        self.assertTrue(mine.exists())
        with self.assertRaises(ValueError):
            packs.remove("night-set")

    def test_what_is_in_use_or_changed_stays(self):
        packs.install(self.make())
        wall, crop = media.load_binding(library.directory() / "Night.yaml")
        # A dashboard made with the theme, and a theme the user has changed.
        dashboard = self.home / "CONFIG/scry88/mine.yaml"
        clips.save_all(dashboard, self.doc, {}, wall, crop)
        theme.write(library.directory() / "Plain.yaml", {**self.doc, "background": "#111111"})
        self.assertEqual(packs.remove("night-set"), ["Plain"])
        self.assertTrue(Path(wall).is_file())
        self.assertFalse((library.directory() / "Night.yaml").exists())
        self.assertEqual(packs.installed(), {})

    def test_update(self):
        packs.install(self.make())
        old = {n: p.read_bytes() for n, p in widgetfile.presets().items()}
        Image.new("RGB", (64, 40), "#ff4060").save(self.root / "wall.png")
        newer = self.make("n.scrypack", [packs.Item("theme", "Night", {**self.doc, "background": "#222222"}, str(self.root / "wall.png"))], release="1.1")
        packs.install(newer)
        self.assertEqual([p.name for p in library.directory().glob("*.yaml")], ["Night.yaml"])
        self.assertEqual(theme.read(library.directory() / "Night.yaml")["background"], "#222222")
        self.assertEqual(widgetfile.presets(), {})
        self.assertTrue(old)
        self.assertEqual(len(list((library.directory().parent / "assets").iterdir())), 1)
        packs.remove("night-set")
        self.assertEqual(list((library.directory().parent / "assets").iterdir()), [])

    def test_all_or_nothing(self):
        pack = self.make()
        with patch.object(store.os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            packs.install(pack)
        self.assertEqual({k for k in self.everything()}, set())
        with patch.object(packs.store, "commit", side_effect=OSError("disk full")), self.assertRaises(OSError):
            packs.install(pack)
        self.assertEqual({k for k in self.everything()}, set())

    def test_changed_between_looking_and_installing(self):
        pack = self.make()
        path = self.root / "a.scrypack"
        data = bytearray(path.read_bytes())
        spot = data.index(b"\x89PNG") + 60
        data[spot] ^= 1
        path.write_bytes(data)
        with self.assertRaises((ValueError, zipfile.BadZipFile)):
            packs.install(pack)
        self.assertEqual(self.everything(), {})

    def test_records_cannot_point_elsewhere(self):
        packs.install(self.make())
        outside = self.root / "precious.txt"
        outside.write_text("keep")
        file = packs.records() / "night-set.json"
        row = json.loads(file.read_text())
        row["files"][str(outside)] = store.fingerprint(outside)
        row["media"].append(str(outside))
        file.write_text(json.dumps(row))
        packs.remove("night-set")
        self.assertTrue(outside.exists())


class Catalog(Base):
    def row(self, pack, status, verified=False, **more):
        return dict(id=pack.id, release=pack.release, sha256=pack.digest, size=1, author=dict(name=pack.author, verified=verified), license=pack.license,
                    screens=list(pack.screens), sensors=sorted(pack.sources), private=[], providers=[], media=1, review=dict(status=status, date="2026-12-26", note="")) | more

    def known(self, *rows):
        return packs.read_catalog(json.dumps(dict(format="scry88-catalog", version=1, packs=rows)))

    def test_review_and_publisher_are_separate(self):
        pack = self.make()
        self.assertEqual(packs.opinion(pack.digest)[0], "")
        for status, verified, expect in (("reviewed", False, "Reviewed on 2026-12-26. The publisher's name is not confirmed."), ("submitted", True, "Waiting for a review. Ann Example is a confirmed publisher.")):
            self.assertEqual(packs.opinion(pack.digest, self.known(self.row(pack, status, verified))), (status, expect))
        other = self.make("o.scrypack", release="1.0.1")
        self.assertEqual(packs.opinion(other.digest, self.known(self.row(pack, "reviewed")))[0], "", "A review counts for one exact file")

    def test_withdrawn(self):
        pack = self.make()
        for status in ("withdrawn", "rejected"):
            with self.assertRaises(ValueError):
                packs.install(pack, self.known(self.row(pack, status)))
        self.assertEqual(self.everything(), {})

    def test_bad_or_missing(self):
        pack = self.make()
        good = self.row(pack, "reviewed")
        for bad in ([good, good], [good | {"sha256": "x"}], [good | {"extra": 1}], [good | {"review": {"status": "perfect", "date": "2026-12-26", "note": ""}}], "x", [5]):
            with self.assertRaises(ValueError):
                packs.read_catalog(json.dumps(dict(format="scry88-catalog", version=1, packs=bad)))
        self.assertEqual(packs.catalog(self.root / "missing.json"), {})
        (self.root / "bad.json").write_text("[" * 99999)
        self.assertEqual(packs.catalog(self.root / "bad.json"), {})

    def test_the_documented_example(self):
        text = Path("docs/gallery/catalog-example.json").read_text()
        self.assertEqual(len(packs.read_catalog(text)), 1)
        hardware = json.loads(Path("docs/gallery/hardware.json").read_text())
        self.assertEqual({row["status"] for row in hardware["displays"]}, {"tested"})

    def test_starting_does_not_look_at_packs(self):
        code = "import sys; import scry88.application, scry88.runtime; print('scry88.packs' in sys.modules)"
        found = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(found.stdout.strip(), "False", found.stderr[-300:])


class Screens(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def test_summary_and_windows(self):
        doc = deepcopy(self.doc)
        doc["widgets"] = [dict(source=s, label="", accent="#ffffff", x=0, y=0, width=200, height=200, opacity=1, background_opacity=1, style={"kind": s}) for s in ("terminal", "top")]
        path = self.root / "a.scrypack"
        self.make(items=[*self.items, packs.Item("theme", "Private one", doc)])
        rows = dict(packs.summary(packs.read(path), {"cpu": "Processor"}))
        self.assertIn("your terminal, once you share it, the names of running programs", rows["Private"])
        self.assertIn("1 wallpaper", rows["Pictures and video"])
        self.assertIn("graphics temperature", rows["Not on this computer"])
        self.assertIn("Nobody has reviewed", rows["Review"])
        for answer in (False, True):
            C.QTimer.singleShot(0, lambda: (self.app.activeModalWidget().grab(), self.app.activeModalWidget().done(answer)))
            self.assertEqual(packbox.offer(None, path, {}, {}), answer)
            self.assertEqual(bool(packs.installed()), answer)
        with patch.object(W.QMessageBox, "information") as told:
            self.assertFalse(packbox.offer(None, path, {}, {}))
        told.assert_called_once()
        box = packbox.Installed(None)
        self.addCleanup(box.deleteLater)
        with patch.object(W.QMessageBox, "question", return_value=W.QMessageBox.StandardButton.Yes):
            box.remove()
        self.assertEqual((box.list.count(), box.drop.isEnabled(), box.changed), (0, False, True))

    def test_the_tool(self):
        folder = self.root / "mine"
        folder.mkdir()
        (folder / "pack.yaml").write_text('id: my-pack\nname: Mine\nrelease: "1.0"\nauthor: Me\nlicense: CC0-1.0\nabout: ""\n')
        theme.write(folder / "One.yaml", self.doc)
        (folder / "One.png").write_bytes((self.root / "wall.png").read_bytes())
        (folder / "Gauge.scrywidget").write_text(widgetfile.dump(self.gauge))
        out = self.root / "mine.scrypack"
        for args in ([folder, out], ["--check", out]):
            found = subprocess.run([sys.executable, "tools/make_pack.py", *map(str, args)], capture_output=True, text=True, timeout=60)
            self.assertEqual(found.returncode, 0, found.stderr)
        self.assertIn("1 theme: One; 1 widget: Gauge", found.stdout)


if __name__ == "__main__":
    unittest.main()
