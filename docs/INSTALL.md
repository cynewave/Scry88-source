# Install and use Scry88 1.0.2

Scry88 runs on Linux and drives the Lian Li Universal Screen 8.8" over USB. You can design a dashboard and try it in the simulator before connecting a screen.

## Pick your distribution

Use a native package for desktop integration, the USB access rule and the optional login service. The targets are Ubuntu 24.04 or newer, Debian 13 or newer, Fedora and Arch Linux. Use Linux 6.2 or newer. Hardware testing has focused on x86-64 and USB ID `1cbe:a088`. See [tested configurations](VALIDATION.md) for the difference between installation tests and physical panel tests.

If you already have a trusted 1.0.2 package, open a terminal in its folder and run just the **last command** for your distribution. For a published build, [check its origin](RELEASE.md#checking-a-download) first. A checksum alone only checks the file contents.

To build from source, download the repository ZIP, extract it and open a terminal in the folder containing `pyproject.toml`. Run the block for your distribution as your regular user. Only package installation needs administrator access. Use an empty output folder so an old package can't be installed by mistake.

### Ubuntu and Debian

```bash
sudo apt update
sudo apt install python3 dpkg
python3 packaging/build.py deb --out build-101
cd build-101
sudo apt install ./scry88_1.0.2-1_all.deb
```

The package accepts PyQt6 on systems without PySide6. For video, widget sound and desktop lock detection, install `ffmpeg pulseaudio-utils python3-dbus python3-gi` with apt.

### Fedora

```bash
sudo dnf install python3 rpm-build tar
python3 packaging/build.py rpm --out build-101
cd build-101
sudo dnf install ./scry88-1.0.2-1.noarch.rpm
```

For video, widget sound and desktop integration, the recommended packages are `ffmpeg-free pulseaudio-utils python3-dbus python3-gobject-base`. Available video codecs depend on your FFmpeg build.

### Arch Linux

```bash
sudo pacman -Syu --needed base-devel python libarchive zstd tar
python3 packaging/build.py arch --out build-101
cd build-101
sudo pacman -U ./scry88-1.0.2-1-any.pkg.tar.zst
```

Run the build as your normal user. Arch's makepkg refuses to build as root. Optional packages include `ffmpeg libpulse python-dbus python-gobject`.

## Verify the install

```bash
scry88 --version
scry88 check-profile /usr/share/scry88/examples/evening.scryprofile
scry88 run /usr/share/scry88/examples/day.scryprofile --frames 1 --output /tmp/scry88-preview.png
```

Expect version 1.0.2 and a preview image. These checks don't send anything to USB. If the version is wrong, run `type -a scry88` to check for an older launcher earlier in your path.

## Put your first dashboard on the screen

1. Connect the panel with a USB data cable. Open **Scry88** from your applications menu or run `scry88`. Keep the application under your own account.
2. In **Setup**, select the panel. Choose **Allow access** if prompted. Reconnect the cable and choose **Check again** if access is still pending.
3. Choose **Portrait** for a tall panel or **Landscape** for a wide one. Pick a starting theme and your preferred units. **Breakwater**, **Stillwater** and **Meridian** each include two matching wallpapers.
4. Choose whether the display should start at login. Click **Finish**. Without a panel, use the simulator to preview your design. Without a systemd user session, use **Start** on the Panel page.
5. On an existing installation, open **Design** and set the orientation. Open **Themes**, search for a theme name and click **Use this theme**. Use **File → Save as…** to keep your existing dashboard. **Try** previews a design temporarily. **Send to panel** saves it and makes it active.

## Make it yours

- **Readings.** Select a widget and open **Data → Shows**. Search for a reading available on your system. Use **All options** to change fonts, colors and backgrounds. Ctrl+F finds settings in Widget options and Panel.
- **Layout.** Ctrl-click to select several widgets. Use **Arrange** to align them, distribute gaps or save a style. Ctrl+D duplicates. Ctrl+C and Ctrl+V copy and paste within the designer. Ctrl+Z undoes changes.
- **Wallpaper.** Use **Wallpaper → Move and zoom** for the whole panel. Individual widgets accept still pictures. Animated panel wallpaper is silent. Video widgets can play sound. Moving media uses more CPU and memory than still pictures.
- **Privacy.** Under **Panel → Privacy**, choose **Follow widget settings** to respect individual lock rules. Public images and videos can remain visible. Leave terminal permission off. **Preview privacy…** compares the two views. To show a dedicated clock, choose **Show only the date and time** and **Customize clock…**. Manual hiding is a separate choice.
- **Schedule.** Add your open dashboard, set times and brightness, then save. Enable background display on the Panel page if you want it to keep running after closing the window.

## When something goes wrong

| Symptom | First check |
| --- | --- |
| No screen detected | Try a data-capable cable and a direct USB port. Close any other program driving the screen. |
| Permission denied | Reopen **Panel → Setup…** and check USB access. Avoid running the designer as root. |
| Wallpaper missing | Check the file and the media support reported by Setup. Reapply a built-in theme if an old local installation was moved. |
| Unexpected clock on lock | Check manual privacy and lock detection in **Panel → Privacy**. With widget rules selected, an uncertain lock state falls back to the clock. |
| Old dashboard is showing | Select **Send to panel** and check the current schedule. |
| Background display stopped | Run `journalctl --user -u scry88 -n 50` or choose **Panel → Create report…**. Review the report before sharing it. |

## Upgrade or remove

Save your work and back up your dashboards. Install the newer package using the same package manager. Reopen the designer after upgrading. For removal, disable tray login in Panel, run `scry88 setup --off`, quit Scry88 and use the appropriate command.

| Distribution | Remove the package |
| --- | --- |
| Ubuntu or Debian | `sudo apt remove scry88` |
| Fedora | `sudo dnf remove scry88` |
| Arch | `sudo pacman -R scry88` |

Your personal layouts and preferences stay on disk. The [full user guide](guide.md) covers backup, recovery, multiple displays, schedules and advanced widgets.
