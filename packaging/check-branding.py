"""Check locally built release archives before uploading them."""
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def check(package):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if package.suffix == ".whl":
            with ZipFile(package) as wheel:
                wheel.extractall(folder)
            share = next(folder.glob("*.data/data/share"))
            icons = folder / "scry88/icons"
        else:
            if package.suffix == ".deb":
                subprocess.run(["dpkg-deb", "-x", package, folder], check=True)
            else:
                subprocess.run(["bsdtar", "-xf", package, "-C", folder], check=True)
            share = folder / "usr/share"
            icons = folder / "usr/lib/scry88/scry88/icons"

        def match(path, source):
            if path.read_bytes() != (ROOT / source).read_bytes():
                raise ValueError(f"Unexpected branding in {package}: {path}")

        match(share / "applications/scry88.desktop", "packaging/desktop/scry88.desktop")
        if "Icon=scry88" not in (share / "applications/scry88.desktop").read_text().splitlines():
            raise ValueError("Desktop entry must use the portable icon name")
        for name in ("wordmark.png", "wordmark.svg", "scry88.png", "scry88.svg"):
            match(icons / name, "scry88/icons/" + name)
        match(share / "pixmaps/scry88.png", "scry88/icons/scry88.png")
        theme = share / "icons/hicolor"
        match(theme / "scalable/apps/scry88.svg", "scry88/icons/scry88.svg")
        for size in (16, 22, 24, 32, 48, 64, 96, 128, 192, 256, 512):
            path = theme / f"{size}x{size}/apps/scry88.png"
            source = "scry88/icons/scry88.png" if size == 512 else f"packaging/desktop/png/{size}/scry88.png"
            match(path, source)
            with Image.open(path) as image:
                image.load()
                if image.size != (size, size) or not image.getbbox():
                    raise ValueError(f"Invalid icon in {package}: {path}")
        print("PASS", package.name)


if __name__ == "__main__":
    for item in sys.argv[1:]:
        check(Path(item).resolve())
