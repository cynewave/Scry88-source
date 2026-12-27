import errno
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import backup, clips, media, onboard, profile, store, theme

HALFWAY = """
import os, sys
from scry88 import backup, store
root = sys.argv[1]
version = backup.versions(root)[0][-1]
real, count = os.replace, 0
def replace(a, b):
    global count
    if store.PREFIX in os.path.basename(a):
        count += 1
        if count == 2:
            os._exit(9)
    real(a, b)
backup.keep = lambda *a, **k: None
store.os.replace = replace
backup.restore(root, version, list(version.files))
"""


class Folders(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.computer("one")
        self.path = onboard.create("simple", 0)
        self.layout = self.path.parent / profile.layouts(profile.read(self.path))[0]

    def computer(self, name):
        self.enterContext(
            patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root / name / k) for k in ("CONFIG", "STATE", "DATA")})
        )

    def edit(self, **changes):
        doc = theme.read(self.layout)
        doc["widgets"][1].update(changes)
        theme.write(self.layout, doc)
        return doc

    def image(self, name="secret-holiday.png", color="red"):
        path = self.root / name
        Image.new("RGB", (64, 64), color).save(path)
        return path

    def with_media(self):
        """A wallpaper and a photo widget."""
        wall, photo = self.image(), self.image("secret-family.png", "blue")
        doc = theme.read(self.layout)
        doc["widgets"].append(
            dict(source="photo", label="", accent="#ffffff", x=20, y=20, width=100, height=100, opacity=1,
                 background_opacity=0, clip="a" * 32, style={"kind": "photo"})
        )
        theme.write(self.layout, doc)
        clips.save_all(self.layout, doc, {"a" * 32: clips.Reel((str(photo),), kind="photo")}, wall, media.Crop())
        return wall, photo


class Versions(Folders):
    def test_keeps_exact_text_and_nothing_twice(self):
        first = backup.keep(self.path, "save")
        self.assertEqual(first.files[self.layout.name], self.layout.read_text())
        self.assertEqual(backup.keep(self.path, "save").path, first.path)
        self.assertEqual(first.path.stat().st_mode & 0o777, 0o600)
        self.edit(label="Other")
        backup.keep(self.path, "save")
        self.assertEqual(len(backup.versions(self.path)[0]), 2)

    def test_only_the_schedule_and_its_links(self):
        self.with_media()
        v = backup.keep(self.path, "save")
        self.assertEqual(set(v.files), {self.path.name, self.layout.name})
        self.assertEqual(set(v.links), {self.layout.name})
        (self.path.parent / "privacy.json").write_text("{}")
        self.assertEqual(set(backup.current(self.path).files), set(v.files))

    def test_root(self):
        self.assertEqual(backup.root_for(self.layout), self.path.resolve())
        alone = self.root / "alone.yaml"
        alone.write_text(self.layout.read_text())
        self.assertEqual(backup.root_for(alone), alone)

    def test_thinning(self):
        now = int(time.time())
        base = backup.current(self.path)
        with patch.object(backup, "thin"):
            for i in range(40):
                # Two a day.
                v = backup.Version(0, "", "", base.root, {**base.files, self.layout.name: f"{i}"}, {})
                with patch.object(backup.time, "time", return_value=now - (40 - i) * 43200):
                    backup.keep(self.path, "save", version=v)
            with patch.object(backup.time, "time", return_value=now - 90 * 86400):
                named = backup.keep(self.path, "name", "Mine", base)
        backup.thin(self.path)
        found, _ = backup.versions(self.path)
        automatic = [v for v in found if v.why == "save"]
        self.assertIn(named.path, [v.path for v in found])
        self.assertLessEqual(len(automatic), backup.RECENT + backup.DAYS)
        self.assertEqual([v.files[self.layout.name] for v in automatic[:10]], [str(i) for i in range(39, 29, -1)])
        self.assertEqual(len({v.when // 43200 for v in automatic[10:]}), len(automatic) - 10)

    def test_total_size(self):
        backup.keep(self.path, "name", "Mine")
        for i in range(4):
            self.edit(label=f"n{i}")
            backup.keep(self.path, "save")
        with patch.object(backup, "TOTAL", 1):
            backup.thin(self.path)
        found, _ = backup.versions(self.path)
        self.assertEqual([v.why for v in found], ["save", "name"])

    def test_names(self):
        with patch.object(backup, "NAMED", 2):
            for name in "ab":
                backup.keep(self.path, "name", name)
            with self.assertRaisesRegex(ValueError, "Delete one"):
                backup.keep(self.path, "name", "c")
        self.assertEqual(backup.keep(self.path, "name", " x\n\0 y ").name, "x y")

    def test_damaged_versions_are_left_out(self):
        good = backup.keep(self.path, "save")
        folder = good.path.parent
        text = good.path.read_text()
        for i, bad in enumerate(("", "{", "[]", "[" * 9000, text.replace("PROCESSOR", "PROCESSOX"), text[:-9])):
            (folder / f"9{i}.json").write_text(bad)
        body = json.loads(json.loads(text)["body"])
        body["files"]["../../evil.yaml"] = "x"
        body = json.dumps(body)
        (folder / "98.json").write_text(json.dumps(dict(version=1, sum=store.digest(body.encode()), body=body)))
        found, damaged = backup.versions(self.path)
        self.assertEqual(([v.path for v in found], damaged), ([good.path], 7))

    def test_a_broken_schedule_is_still_kept(self):
        self.path.write_text("pages: [")
        self.assertEqual(backup.keep(self.path, "save").files, {self.path.name: "pages: ["})

    def test_a_save_goes_on_without_a_backup(self):
        with patch.object(backup.devices, "save", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.assertIn("No backup was made", backup.before_saving(self.layout))
        os.unlink(self.layout)
        os.mkfifo(self.layout)
        self.assertIn("not a regular file", backup.before_saving(self.layout))


class Restore(Folders):
    def test_there_and_back(self):
        self.with_media()
        old = backup.keep(self.path, "name", "Good")
        before = {p.name: p.read_bytes() for p in self.path.parent.iterdir() if p.is_file()}
        self.edit(label="Other")
        clips.binding(self.layout).unlink()
        media.binding(self.layout).unlink()
        changed = self.layout.read_bytes()
        kept = backup.restore(self.path, old, old.files)
        self.assertEqual({p.name: p.read_bytes() for p in self.path.parent.iterdir() if p.is_file()}, before)
        self.assertTrue(backup.same(backup.current(self.path), old))
        self.assertEqual(kept.why, "restore")
        backup.restore(self.path, kept, kept.files)
        self.assertEqual(self.layout.read_bytes(), changed)
        self.assertFalse(clips.binding(self.layout).exists())

    def test_only_what_was_chosen(self):
        old = backup.keep(self.path, "save")
        self.edit(label="Other")
        plan = profile.read(self.path)
        plan["brightness"] = 11
        theme.write_yaml(self.path, plan)
        backup.restore(self.path, old, [self.path.name])
        self.assertEqual(self.path.read_text(), old.files[self.path.name])
        self.assertEqual(theme.read(self.layout)["widgets"][1]["label"], "Other")

    def test_schedule_needs_its_dashboards(self):
        old = backup.keep(self.path, "save")
        plan = profile.read(self.path)
        other = self.layout.with_name("other.yaml")
        self.layout.rename(other)
        plan["pages"][0]["layout"] = other.name
        theme.write_yaml(self.path, plan)
        text = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "also needs"):
            backup.restore(self.path, old, [self.path.name])
        self.assertEqual(self.path.read_bytes(), text)
        backup.restore(self.path, old, old.files)
        self.assertTrue(self.layout.exists() and other.exists())

    def test_no_checkpoint_no_restore(self):
        old = backup.keep(self.path, "save")
        self.edit(label="Other")
        text = self.layout.read_bytes()
        with (
            patch.object(backup.devices, "save", side_effect=OSError(errno.ENOSPC, "full")),
            self.assertRaises(OSError),
        ):
            backup.restore(self.path, old, old.files)
        self.assertEqual(self.layout.read_bytes(), text)

    def test_full_disk(self):
        old = backup.keep(self.path, "save")
        self.edit(label="Other")
        plan = profile.read(self.path)
        plan["brightness"] = 11
        theme.write_yaml(self.path, plan)
        before = backup.current(self.path)
        real, seen = store.beside, []

        def beside(path, data):
            seen.append(path)
            if len(seen) > 2:
                raise OSError(errno.ENOSPC, "full")
            return real(path, data)

        with patch.object(store, "beside", beside), self.assertRaises(OSError):
            backup.restore(self.path, old, old.files)
        self.assertTrue(backup.same(backup.current(self.path), before))
        self.assertFalse([p for p in self.path.parent.iterdir() if p.name.startswith(store.PREFIX)])

    def test_stopped_halfway(self):
        old = backup.keep(self.path, "save")
        self.edit(label="Other")
        plan = profile.read(self.path)
        plan["brightness"] = 11
        theme.write_yaml(self.path, plan)
        before = backup.current(self.path)
        done = subprocess.run([sys.executable, "-B", "-c", HALFWAY, str(self.path)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 9, done.stderr)
        self.assertFalse(backup.same(backup.current(self.path), before))
        store.recover()
        self.assertTrue(backup.same(backup.current(self.path), before))
        self.assertFalse(backup.same(before, old))

    def test_links_are_not_followed(self):
        old = backup.keep(self.path, "save")
        real = self.root / "real.yaml"
        self.layout.rename(real)
        self.layout.symlink_to(real)
        text = real.read_text()
        real.write_text(text + "\n")
        with self.assertRaisesRegex(ValueError, "link"):
            backup.restore(self.path, old, old.files)
        self.assertEqual(real.read_text(), text + "\n")


class Compare(Folders):
    def test_words(self):
        old = backup.keep(self.path, "save")
        doc = theme.read(self.layout)
        doc["widgets"][1]["x"] += 5
        doc["widgets"][1]["accent"] = "#010203"
        gone = doc["widgets"].pop(0)
        doc["background"] = "#010101"
        theme.write(self.layout, doc)
        rows = {d.name: d for d in backup.compare(backup.current(self.path), old)}
        self.assertEqual(rows[self.path.name].state, "same")
        said = rows[self.layout.name].changes
        self.assertIn("Background color", said)
        self.assertIn(f"Adds {backup.label(gone)}", said)
        self.assertTrue(any("moved" in s and "color" in s for s in said), said)

    def test_missing_and_damaged(self):
        v = backup.current(self.path)
        self.layout.unlink()
        states = {d.name: d.state for d in backup.compare(backup.current(self.path), v)}
        self.assertEqual(states[self.layout.name], "missing")
        bad = backup.Version(1, "save", "", v.root, {**v.files, self.layout.name: "a: ["}, {})
        self.assertEqual({d.name: d.state for d in backup.compare(v, bad)}[self.layout.name], "damaged")


class Archives(Folders):
    def setUp(self):
        super().setUp()
        self.file = self.root / "mine.scrybackup"
        self.assets = self.root / "assets"

    def rewrite(self, change):
        """The same archive after change(manifest, entries)."""
        with zipfile.ZipFile(self.file) as z:
            entries = {i.filename: z.read(i) for i in z.infolist()}
        manifest = json.loads(entries.pop("manifest.json"))
        change(manifest, entries)
        out = self.root / "changed.scrybackup"
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", json.dumps(manifest))
            for name, data in entries.items():
                z.writestr(name, data)
        return out

    def test_to_another_computer(self):
        wall, photo = self.with_media()
        v = backup.keep(self.path, "name", "Good")
        chosen = backup.assets(v)
        self.assertEqual({a.size for a in chosen}, {wall.stat().st_size, photo.stat().st_size})
        backup.export(self.file, v, chosen)
        self.assertNotIn(str(self.root).encode(), self.file.read_bytes())
        self.assertNotIn(b"secret", self.file.read_bytes())
        self.computer("two")
        wall_bytes = wall.read_bytes()
        wall.unlink()
        photo.unlink()
        path = onboard.create("neon", 90)
        asked = []
        got = backup.read_archive(self.file, self.assets, lambda *a: asked.append(a) or True)
        self.assertEqual(asked[0][0], 2)
        got = backup.adopt(path, got)
        self.assertEqual((got.why, got.name), ("import", "Good"))
        backup.restore(path, got, got.files)
        layout = path.parent / self.layout.name
        doc = theme.read(layout)
        self.assertEqual(Path(media.load_binding(layout)[0]).read_bytes(), wall_bytes)
        self.assertTrue(Path(clips.load(layout, doc)["a" * 32].files[0]).is_relative_to(self.assets))
        profile.Playlist(path)

    def test_without_media(self):
        self.with_media()
        backup.export(self.file, backup.current(self.path))
        got = backup.read_archive(self.file, self.assets, lambda *a: self.fail("asked"))
        self.assertEqual(got.links, {})
        self.assertFalse(self.assets.exists())

    def test_declined_media_is_not_stored(self):
        self.with_media()
        v = backup.current(self.path)
        backup.export(self.file, v, backup.assets(v))
        self.assertIsNone(backup.read_archive(self.file, self.assets, lambda *a: False))
        self.assertFalse(self.assets.exists())

    def test_without_personal_details(self):
        self.with_media()
        doc = theme.read(self.layout)
        above = {"when": "above", "at": 5, "clear": 4}
        doc["widgets"][1].update(label="secret label", visible={**above, "source": "disk.secret_home"})
        doc["widgets"][0]["visible"] = {"when": "running", "app": "secretapp"}
        doc["widgets"].append({**doc["widgets"][0], "source": "text", "label": "secret words", "style": {"kind": "text"}})
        doc["widgets"].append({**doc["widgets"][1], "source": "net.secret0.rx", "label": ""})
        doc["widgets"].append({**doc["widgets"][0], "source": "playing", "label": "secret", "player": "secretplayer", "style": {"kind": "playing"}})
        # Shared parts would be written as references, which dashboards refuse.
        doc = json.loads(json.dumps(doc))
        theme.write(self.layout, doc)
        plan = profile.read(self.path)
        plan["remap"] = {"disk.secret_media": "cpu"}
        rule = {"level": "info", "after": 5, "show": 5, "pause": 0, "hold": False}
        plan["alerts"] = [
            {**rule, **above, "name": "secret alert", "source": "disk.secret_home"},
            {**rule, "when": "closed", "name": "secret 2", "app": "secretapp"},
        ]
        plan["switch"] = [
            {"layout": "secret-gone.yaml", "while": {"when": "running", "app": "secretapp"}, "stay": 5},
            {"layout": "secret-gone.yaml", "while": {**above, "source": "net.secret0.rx"}, "stay": 5},
        ]
        theme.write_yaml(self.path, json.loads(json.dumps(plan)))
        chosen = backup.assets(backup.current(self.path))
        self.assertEqual(len(chosen), 2)
        named = self.layout.with_name("secret-page.yaml")
        self.layout.rename(named)
        self.path.write_text(self.path.read_text().replace(self.layout.name, named.name))
        v = backup.keep(self.path, "name", "secret version")
        backup.export(self.file, v, redact=True)
        self.assertNotIn(b"secret", self.file.read_bytes())
        got = backup.read_archive(self.file, self.assets)
        self.assertEqual(len(got.files), 2)
        plan = theme.yaml.safe_load(got.files[got.root])
        self.assertEqual((len(plan["alerts"]), len(plan["switch"])), (1, 1))
        with self.assertRaises(ValueError):
            backup.export(self.file, v, chosen, redact=True)

    def test_damaged_archives(self):
        self.with_media()
        v = backup.current(self.path)
        backup.export(self.file, v, backup.assets(v))
        whole = self.file.read_bytes()
        bad = self.root / "bad.scrybackup"

        def refused():
            with self.assertRaises((ValueError, OSError)):
                backup.read_archive(bad, self.assets)
            left = list(self.assets.iterdir()) if self.assets.exists() else []
            self.assertEqual(left, [])

        for size in (0, 10, len(whole) // 2, len(whole) - 1):
            bad.write_bytes(whole[:size])
            refused()
        for at in range(30, len(whole), max(1, len(whole) // 60)):
            data = bytearray(whole)
            data[at] ^= 0xFF
            bad.write_bytes(data)
            # A flipped bit may land where it does no harm, but never crashes.
            try:
                backup.read_archive(bad, self.assets)
            except (ValueError, OSError):
                self.assertFalse(self.assets.exists() and list(self.assets.iterdir()))
            else:
                backup.clear(list(self.assets.iterdir()))

    def test_hostile_archives(self):
        self.with_media()
        v = backup.current(self.path)
        backup.export(self.file, v, backup.assets(v))
        name = self.layout.name

        def both(m, old, new):
            m["files"] = [new if n == old else n for n in m["files"]]

        cases = {
            "path": lambda m, e: both(m, name, "../x.yaml"),
            "absolute": lambda m, e: both(m, name, "/tmp/x.yaml"),
            "root": lambda m, e: m.update(root="x.yaml"),
            "newer": lambda m, e: m.update(version=2),
            "extra entry": lambda m, e: e.update({"../evil": b"x"}),
            "extra media": lambda m, e: e.update({"media/9.png": b"x"}),
            "program": lambda m, e: (e.update({"media/3.sh": e.pop("media/1.png")}), m["links"][name]["wallpaper"].update(file="media/3.sh")),
            "not a picture": lambda m, e: e.update({"media/1.png": b"#!/bin/sh"}),
            "unknown widget": lambda m, e: m["links"][name]["clips"].update({"b" * 32: m["links"][name]["clips"]["a" * 32]}),
            "zoom": lambda m, e: m["links"][name]["wallpaper"].update(crop=["1", 0, 0]),
            "links": lambda m, e: m.update(links=[]),
            "broken dashboard": lambda m, e: e.update({"files/1": b"a: ["}),
        }
        for title, change in cases.items():
            with self.subTest(title), self.assertRaises((ValueError, OSError)):
                backup.read_archive(self.rewrite(change), self.assets)
            self.assertFalse(self.assets.exists() and list(self.assets.iterdir()), title)
        # The unchanged copy is fine, so each case fails for its own reason.
        self.assertTrue(backup.read_archive(self.rewrite(lambda m, e: None), self.assets))

    def test_full_disk(self):
        self.with_media()
        v = backup.current(self.path)
        chosen = backup.assets(v)
        full = type("Usage", (), {"free": 1000})
        with patch.object(backup.shutil, "disk_usage", return_value=full), self.assertRaisesRegex(ValueError, "space"):
            backup.export(self.file, v, chosen)
        self.file.write_bytes(b"older")
        with patch.object(backup.portable, "transfer", side_effect=OSError(errno.ENOSPC, "full")), self.assertRaises(OSError):
            backup.export(self.file, v, chosen)
        self.assertEqual(self.file.read_bytes(), b"older")
        self.assertFalse(list(self.root.glob(store.PREFIX + "*")))
        backup.export(self.file, v, chosen)
        with patch.object(backup.shutil, "disk_usage", return_value=full), self.assertRaisesRegex(ValueError, "space"):
            backup.read_archive(self.file, self.assets)
        self.assertEqual(list(self.assets.iterdir()), [])

    def test_cancel(self):
        self.with_media()
        v = backup.current(self.path)
        with self.assertRaises(backup.Stopped):
            backup.export(self.file, v, backup.assets(v), stop=lambda: True)
        self.assertFalse(self.file.exists())
        backup.export(self.file, v, backup.assets(v))
        with self.assertRaises(backup.Stopped):
            backup.read_archive(self.file, self.assets, stop=lambda: True)
        self.assertEqual(list(self.assets.iterdir()), [])

    def test_kinds_do_not_mix(self):
        backup.export(self.file, backup.current(self.layout))
        with self.assertRaisesRegex(ValueError, "single dashboard"):
            backup.adopt(self.path, backup.read_archive(self.file, self.assets))


if __name__ == "__main__":
    unittest.main()
