Name: scry88
Version: 1.0.3
Release: 1
Summary: Local mini-display designer and runtime
License: GPL-3.0-or-later AND CC0-1.0 AND CC-BY-4.0 AND MIT
BuildArch: noarch
Source0: payload.tar
AutoReqProv: no
Requires: python3 >= 3.10, python3-pillow, python3-pyyaml, python3-cryptography, python3-pyside6, python3-pyte, util-linux
Requires: fontconfig, dejavu-sans-fonts, dejavu-sans-mono-fonts, dejavu-serif-fonts, libusb1, libseccomp
Recommends: ffmpeg-free
Recommends: pulseaudio-utils
Recommends: python3-dbus, python3-gobject-base

%description
Scry88 provides a desktop designer and a standalone runtime for mini-displays.

%install
mkdir -p "%{buildroot}"
tar -xf "%{SOURCE0}" -C "%{buildroot}"

%post
# Apply the USB rule to a panel that is already connected. Nothing else is started.
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload || true
    udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=1cbe --attr-match=idProduct=a088 || true
fi

%files
/usr/bin/scry88
/usr/lib/scry88
/usr/lib/udev/rules.d/70-scry88.rules
/usr/lib/systemd/user/scry88.service
/usr/share/applications/scry88.desktop
/usr/share/icons/hicolor/scalable/apps/scry88.svg
/usr/share/icons/hicolor/*x*/apps/scry88.png
/usr/share/pixmaps/scry88.png
/usr/share/scry88

/usr/share/licenses/scry88
