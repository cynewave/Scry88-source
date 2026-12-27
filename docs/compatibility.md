# Compatibility

This promise starts with version 1.0. Until then, files may still change, though every file made so far opens.

## Contracts

Each has its own version number. One can change without the others.

| Contract | Version | Where it is defined |
|---|---|---|
| Dashboard (`.yaml`) | 1 | `schemas/layout-v1.json`, `scry88/theme.py` |
| Schedule (`.scryprofile`) | 1 | `scry88/profile.py` |
| Theme with wallpaper (`.scrytheme`) | 1 | `scry88/portable.py` |
| Widget (`.scrywidget`) | 1 | `scry88/widgetfile.py` |
| Pack (`.scrypack`) and catalog | 1 | `scry88/packs.py`, [Shared packs](gallery/README.md) |
| Data from other programs | 1 | [Data interface](data-interface.md) |
| Display models | 1 | [Display models](adapters.md). Internal, no outside code is loaded |

## The promise

1. Every 1.x version opens the files of all earlier 1.x versions. They look the same, and opening and saving loses nothing.
2. A 1.x version may add optional entries. A file that uses them needs that version or a later one. An older version refuses the file and says why. It never shows it half understood.
3. If the meaning of an existing entry has to change, the contract gets a new number. Scry88 then reads both numbers for at least 12 months and two feature releases, and converts a file only when you save it. The old file is kept in **Backups**.
4. Something that will be removed is named under **Deprecated** in the changelog, and shown by **Check dashboards**, for the same time.
5. Support for a display model, desktop or distribution is not dropped in a 1.x version, unless its maker or project has ended it.

## How it is checked

`tests/fixtures/v1` holds files of the first versions and one of every kind of file with all its parts. They are frozen by their hashes. `tests/test_compatibility.py` opens, draws, saves and installs them in every test run. A new optional entry gets a new file beside them.

`packaging/upgrade-test.sh` upgrades, downgrades, removes and reinstalls the packages and checks that a saved dashboard stays.

## Going back

Install the older package. Your files are not touched by that. If the older version refuses a dashboard saved by the newer one, open **Backups** and restore the copy from before. The background display shows the last dashboard that worked, or its safe screen, in the meantime.

Before going back to a version without several displays or online sources, turn those off. Older versions do not know their services.

## Before a contract may be dropped

Repeat all of these, and record the results in `docs/VALIDATION.md`: install, upgrade and removal on each supported distribution, private mode with a real lock, keyboard and screen reader use, the performance table, and two displays with unplugging and sleep.
