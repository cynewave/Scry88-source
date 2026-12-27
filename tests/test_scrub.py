import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageOps, PngImagePlugin

from scry88 import media, portable, scrub, theme

SECRET = b"SECRET-PLACE"


class Scrub(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        noise = [Image.effect_noise((90, 60), n) for n in (40, 80, 120)]
        self.image = Image.merge("RGB", noise)

    def exif(self, turn):
        exif = Image.Exif()
        exif[0x112] = turn
        exif[0x10E] = SECRET.decode()
        exif.get_ifd(0x8825)[1] = "N"
        exif.get_ifd(0x8825)[2] = (47.0, 36.0, 0.0)
        return exif

    def cleaned(self, path):
        out = io.BytesIO()
        scrub.clean(path, out)
        return out.getvalue()

    def same(self, path, data):
        with Image.open(path) as a, Image.open(io.BytesIO(data)) as b:
            self.assertEqual(getattr(a, "n_frames", 1), getattr(b, "n_frames", 1))
            for i in range(getattr(a, "n_frames", 1)):
                a.seek(i)
                b.seek(i)
                x, y = (ImageOps.exif_transpose(im).convert("RGBA") for im in (a, b))
                self.assertEqual(x.size, y.size)
                self.assertIsNone(ImageChops.difference(x, y).getbbox())
                self.assertEqual(a.info.get("duration"), b.info.get("duration"))
            exif = b.getexif()
            self.assertFalse(set(exif) - {0x112})
            self.assertFalse(exif.get_ifd(0x8825))

    def test_photos(self):
        for turn in (1, 6):
            for ext, options in (
                (".jpg", dict(comment=SECRET)),
                (".jpg", dict(progressive=True)),
                (".jpg", dict(restart_marker_blocks=2)),
                (".png", {}),
                (".webp", dict(xmp=SECRET, lossless=True)),
                (".webp", {}),
            ):
                with self.subTest((turn, ext, options)):
                    path = self.root / ("photo" + ext)
                    if ext == ".png":
                        options = dict(pnginfo=PngImagePlugin.PngInfo())
                        options["pnginfo"].add_text("Comment", SECRET.decode())
                    self.image.save(path, exif=self.exif(turn), **options)
                    if ext == ".jpg":
                        path.write_bytes(path.read_bytes() + SECRET)
                    self.assertIn(SECRET, path.read_bytes())
                    data = self.cleaned(path)
                    self.assertNotIn(SECRET, data)
                    self.same(path, data)

    def test_animations(self):
        other = ImageOps.mirror(self.image)
        for ext in (".gif", ".webp", ".png"):
            with self.subTest(ext):
                path = self.root / ("loop" + ext)
                options = {"comment": SECRET} if ext == ".gif" else {}
                self.image.save(path, save_all=True, append_images=[other], duration=120, loop=0, **options)
                data = self.cleaned(path)
                self.assertNotIn(SECRET, data)
                self.same(path, data)

    def test_broken_files_are_refused(self):
        for ext in (".jpg", ".png", ".webp", ".gif"):
            path = self.root / ("x" + ext)
            self.image.save(path)
            good = path.read_bytes()
            for bad in (b"", b"text", good[: len(good) // 2], good[:20]):
                path.write_bytes(bad)
                with self.subTest((ext, len(bad))), self.assertRaises(ValueError):
                    self.cleaned(path)

    def test_video(self):
        for ext in (".mp4", ".mkv", ".avi"):
            with self.subTest(ext):
                path = self.root / ("clip" + ext)
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=12",
                     "-f", "lavfi", "-i", "sine", "-t", "0.5", "-c:v", "libx264", "-metadata", "title=" + SECRET.decode(),
                     "-metadata", "location=+47.6-122.3/", str(path)], check=True)  # fmt: skip
                self.assertIn(SECRET, path.read_bytes())
                dest = self.root / "share.scrytheme"
                portable.export(dest, theme.read("examples/portrait.yaml"), path)
                self.assertNotIn(SECRET, dest.read_bytes())
                self.assertNotIn(b"47.6", dest.read_bytes())
                _, copy, _ = portable.unpack(dest, self.root / "assets", lambda *_: True)
                streams = subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(copy)], text=True)  # fmt: skip
                self.assertEqual(streams.split(), ["video"])
                player = media.Background(copy)
                self.assertEqual(player.frame.size, (160, 120))
                player.close()
        # A phone held upright, and an older kind of video.
        turned, old = self.root / "turned.mp4", self.root / "old.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(self.root / "clip.mp4"), "-c", "copy", str(turned)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.root / "clip.mp4"), "-r", "25", "-c:v", "mpeg2video", str(old)], check=True)
        for path in (turned, old):
            portable.export(self.root / (path.stem + ".scrytheme"), theme.read("examples/portrait.yaml"), path)
