"""Make a .scrypack from a folder, or check one.

    python3 tools/make_pack.py my-pack my-pack.scrypack
    python3 tools/make_pack.py --check my-pack.scrypack

The folder holds pack.yaml (id, name, release, author, license, about), dashboard files
(*.yaml) and widget files (*.scrywidget). A picture or video with the same name as a
dashboard becomes its wallpaper. Location, camera details and audio are removed from it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from scry88 import packs, portable, theme, widgetfile

ABOUT = {"id", "name", "release", "author", "license", "about"}


def collect(folder):
    folder = Path(folder)
    with (folder / "pack.yaml").open("rb") as f:
        about = yaml.load(f.read(packs.MANIFEST).decode(), Loader=theme.Loader)
    if not isinstance(about, dict) or not ABOUT <= set(about) <= ABOUT | {"needs", "screens"}:
        raise ValueError("pack.yaml needs id, name, release, author, license and about. Write release in quotes.")
    items = []
    for file in sorted(folder.iterdir()):
        if file.is_symlink():
            raise ValueError(f"{file.name} is a link. Use the file itself.")
        if file.suffix == ".yaml" and file.name != "pack.yaml":
            walls = [p for p in folder.glob("*") if p.stem == file.stem and p.suffix.lower() in portable.SUFFIXES]
            if len(walls) > 1:
                raise ValueError(f"{file.stem} has several wallpapers.")
            items.append(packs.Item("theme", file.stem, theme.read(file), str(walls[0]) if walls else ""))
        elif file.suffix == widgetfile.SUFFIX:
            items.append(packs.Item("widget", file.stem, widgetfile.read(file)))
    return about, items


def main(args):
    if len(args) != 2:
        print(__doc__)
        return 2
    try:
        pack = packs.read(args[1]) if args[0] == "--check" else packs.build(args[1], *collect(args[0]))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{pack.name} {pack.release} by {pack.author}, {pack.license}\nsha256 {pack.digest}")
    for head, text in packs.summary(pack, {}):
        if head != "Not on this computer":
            print(f"{head}: {text}")
    print("Sensors: " + (", ".join(sorted(pack.sources)) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
