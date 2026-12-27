# Scry88

Design dashboards for the **Lian Li Universal Screen 8.8"** on Linux, with live system readings, pictures and video. Everything runs on your own computer: no account, no telemetry, and no network use unless you add an online source.

![Dashboard designer](docs/images/designer.png)

> **Early development version.** Tested on Ubuntu 26.10 with KDE and one 480 × 1920 panel (USB ID 1cbe:a088). Not made or endorsed by Lian Li.

## Install

You need Linux 6.2 or newer. There are no published downloads yet, so build a package from this folder.

**Ubuntu 24.04 or newer, Debian 13 or newer**

    python3 packaging/build.py deb
    sudo apt install ./dist/scry88_*.deb

For Fedora and Arch, see [other packages](packaging/README.md).

## Set up

1. Connect the panel and open **Scry88** from your app menu.
2. Follow the setup window. It finds the panel, asks for USB access if needed, and lets you pick a dashboard, orientation, clock and temperature unit.
3. Choose **Finish**. The dashboard appears now and each time you log in.

![Setup window](docs/images/setup.png)

Without a desktop, run `scry88 setup` in a terminal.

## Use

- Choose **Landscape** or **Portrait** in **Design** to match how your panel is mounted. All ten built-in themes fit both.
- Pick a look in **Themes**, or build your own in **Design**: drag widgets onto the canvas, snap them to a grid, and restyle them with one click. **Send to panel** shows the result.
- Add widgets for CPU, memory, drives, network, temperatures, fans and NVIDIA, AMD or Intel graphics. Add text, clocks, video playlists, photo slideshows and a live terminal.
- Show jobs and readings from your other programs. Weather, Home Assistant, a 3D printer and a UPS are optional.
- Use several panels at once, each with its own dashboards.
- Rotate dashboards, set times, dim the panel or turn it off in **Schedule**.
- Share a dashboard with **Themes → More → Share theme**. Location, camera details and audio are removed from the wallpaper copy.

![Theme gallery](docs/images/themes.png)

The [guide](docs/guide.md) covers every feature.

## If something is wrong

| Problem | Try |
|---|---|
| "No panel found" | Check the USB cable, then choose **Check again** on the Panel page. |
| "Permission needed" | Open **Panel → Setup…** and choose **Allow access**. If it stays, unplug the panel and connect it again. |
| The panel shows an old dashboard | Choose **Send to panel** in Design. |
| Anything else | Choose **Panel → Create report…**, or read the log: `journalctl --user -u scry88 -n 50` |

To stop the display and remove it from login, run `scry88 setup --off`.

## More

[Security](SECURITY.md) · [Development](docs/development.md) · [Tested setups](docs/VALIDATION.md) · [Dependencies](docs/DEPENDENCIES.md) · [Roadmap](docs/ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

Code is GPL-3.0-or-later, examples and themes are CC0-1.0, and documentation is CC-BY-4.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
