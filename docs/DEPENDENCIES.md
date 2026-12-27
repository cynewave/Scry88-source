# Dependencies and licenses

<!-- Written by tools/dependencies.py from packaging/dependencies.json. Edit that file. -->

Scry88 packages contain only Scry88's own files. Your system installs everything below from its own packages, with its own security updates. Licenses are those of the original projects. Your system's packages may include more files under other licenses.

## Always needed

Also used by the background display.

| Software | Used for | Oldest version | License | Debian, Ubuntu | Fedora | Arch |
|---|---|---|---|---|---|---|
| [Python](https://www.python.org/) | Runs Scry88 | 3.10 | PSF-2.0 | `python3` | `python3` | `python` |
| [PyYAML](https://github.com/yaml/pyyaml) | Reads dashboards and schedules | 6 | MIT | `python3-yaml` | `python3-pyyaml` | `python-yaml` |
| [Pillow](https://github.com/python-pillow/Pillow) | Draws pictures | 10 | MIT-CMU | `python3-pil` | `python3-pillow` | `python-pillow` |
| [cryptography](https://github.com/pyca/cryptography) | Builds the command headers the panel expects | 41 | Apache-2.0 OR BSD-3-Clause | `python3-cryptography` | `python3-cryptography` | `python-cryptography` |
| [libusb](https://github.com/libusb/libusb) | Talks to the panel | Any | LGPL-2.1-or-later | `libusb-1.0-0` | `libusb1` | `libusb` |
| [libseccomp](https://github.com/seccomp/libseccomp) | Isolates the programs that open media | Any | LGPL-2.1-only | `libseccomp2` | `libseccomp` | `libseccomp` |
| [Fontconfig](https://www.fontconfig.org/) | Finds installed fonts and styles | Any | Fontconfig | `fontconfig` | `fontconfig` | `fontconfig` |
| [DejaVu fonts](https://dejavu-fonts.github.io/) | Text on dashboards | Any | Bitstream-Vera and public domain | `fonts-dejavu-core` | `dejavu-sans-fonts`, `dejavu-sans-mono-fonts`, `dejavu-serif-fonts` | `ttf-dejavu` |

## Needed for the desktop app

The background display works without these.

| Software | Used for | Oldest version | License | Debian, Ubuntu | Fedora | Arch |
|---|---|---|---|---|---|---|
| [PySide6 with Qt 6](https://download.qt.io/official_releases/QtForPython/) | The desktop app | 6.5 | LGPL-3.0-only OR GPL-3.0-only | `python3-pyside6.qtwidgets` | `python3-pyside6` | `pyside6` |
| [PyQt6 with Qt 6](https://www.riverbankcomputing.com/software/pyqt/) | Replaces PySide6 where a system does not have it, such as Ubuntu 24.04 | Any | GPL-3.0-only | `python3-pyqt6` | Not used | Not used |
| [pyte](https://github.com/selectel/pyte) | The terminal widget. Uses wcwidth (MIT) | 0.8 | LGPL-3.0-only | `python3-pyte` | `python3-pyte` | `python-pyte` |
| [util-linux](https://github.com/util-linux/util-linux) | Starts the terminal's shell with setsid | Any | GPL-2.0-or-later (setsid) | `util-linux` | `util-linux` | `util-linux` |

## Optional

Setup shows how to add these. Everything else works without them.

| Software | Used for | Oldest version | License | Debian, Ubuntu | Fedora | Arch |
|---|---|---|---|---|---|---|
| [FFmpeg](https://ffmpeg.org/) | Videos and moving wallpapers | Any | LGPL-2.1-or-later. Many systems build it as GPL | `ffmpeg` | `ffmpeg-free` | `ffmpeg` |
| [dbus-python](https://dbus.freedesktop.org/releases/dbus-python/) | Notices sleep and a locked screen | Any | MIT | `python3-dbus` | `python3-dbus` | `python-dbus` |
| [PyGObject](https://gitlab.gnome.org/GNOME/pygobject) | Notices sleep and a locked screen | Any | LGPL-2.1-or-later | `python3-gi` | `python3-gobject-base` | `python-gobject` |
| [pacat or pw-cat](https://www.freedesktop.org/wiki/Software/PulseAudio/) | Sound of video widgets. Most desktops already have one | Any | LGPL-2.1-or-later (pacat), MIT (pw-cat) | `pulseaudio-utils` | `pulseaudio-utils` | `libpulse` |

NVIDIA readings use `nvidia-smi` if the NVIDIA driver installed it. Scry88 does not install or need it. The background display uses systemd, and Setup uses polkit to ask for your password.

## Code written with reference to other projects

The USB code was written with reference to LumaLi and lian-li-linux, both under the MIT license. See [NOTICE](../NOTICE) and the texts in `LICENSES`.

## Versions on your computer

From a source checkout, run `python3 tools/dependencies.py --installed`.
