# Shared packs

A plan for a reviewed gallery, and what the app already does. No gallery is online yet, and the app never contacts one.

## A pack

A `.scrypack` holds up to 24 themes and widgets with their wallpapers. It is a ZIP file without compression:

| Entry | Content |
|---|---|
| `pack.json` | Format version, id, name, release, author, license, description, the oldest Scry88 it works with, screen sizes, the list of items, and the size and SHA-256 of every other entry |
| `items/N` | A dashboard file or a widget file |
| `media/N.ext` | A wallpaper, without location, camera details or audio |

Make one from a folder with `python3 tools/make_pack.py my-pack my-pack.scrypack`. The tool explains the folder.

**Themes → Import → Pack…** shows a preview, the sensors it reads, its private places, its media, the license and whether it was reviewed. Installing adds themes and presets only. It never changes a dashboard, a schedule, the panel or a privacy setting, and cannot share a terminal or turn on a data source. **Installed packs…** removes it again. Themes you changed and wallpapers a dashboard uses stay.

A file is refused if anything in it is unknown, does not match its hash, is a link, points outside the pack, is too large, or needs a newer version.

## The catalog

One JSON file lists the packs. [This example](catalog-example.json) shows every field. Entries are found by the SHA-256 of the exact file, so a changed file has no review. The app only believes a catalog it was installed with. A catalog inside or beside a pack is ignored, and without one every pack counts as not reviewed.

Two questions are answered separately:

- **Who published it?** `author.verified` means the maintainers confirmed that the account belongs to the named person or project. It says nothing about the content.
- **What is in it?** `review.status` is `submitted`, `reviewed`, `rejected` or `withdrawn`. The app does not install the last two.

## Submitting

Open an issue with the pack template. Include the file, its SHA-256, where each picture, video and font comes from, and which screens you tried it on. Submit only work you may share under one of these licenses: CC0-1.0, CC-BY-4.0, CC-BY-SA-4.0, MIT or GPL-3.0-or-later.

## Review

A reviewer who did not make the pack checks that:

1. `make_pack.py --check` accepts it and the SHA-256 matches
2. The license fits, and the origin of all media is stated and believable
3. Nothing imitates a real warning, brand or person, and nothing is hateful or sexual
4. Text is readable on the panel, in the stated sizes, and the dashboard check finds nothing serious
5. Private widgets make sense for the design and are named in the description
6. It works with sensors missing, and without flashing more than three times a second

## Reports and withdrawal

Anyone can report a pack with the same template. A maintainer answers within a week. A pack is withdrawn at once for a security problem, a justified copyright claim or personal data, and otherwise after the author had two weeks to answer. A withdrawn entry stays in the catalog with its date and reason, so the app can refuse the file. Installed copies are not deleted. **Installed packs…** shows that they were withdrawn after the next app update.

Report security problems as [SECURITY.md](../../SECURITY.md) explains, not in an issue.

## Hardware

[hardware.json](hardware.json) lists the displays that were tested, with firmware, who tested them and how. A display is only added with results from the real device.
