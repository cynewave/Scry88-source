#!/bin/bash
# Accept the package only via stdin. No device or host directory is mounted.
set -euo pipefail
pkg=$(realpath "$1")
case "$pkg" in
  *.deb) image=${IMAGE:-ubuntu:26.04}; kind=deb;;
  *.rpm) image=fedora:latest; kind=rpm;;
  *.pkg.tar.zst) image=archlinux:base; kind=pkg.tar.zst;;
  *) echo 'Unsupported package' >&2; exit 2;;
esac
docker run --rm -i --memory=1500m --pids-limit=256 -e KIND="$kind" "$image" /bin/bash -euc '
set -o pipefail
pkg=/tmp/scry88.$KIND
cat > "$pkg"
case "$KIND" in
 deb) export DEBIAN_FRONTEND=noninteractive; apt-get -qq update; apt-get install -y --no-install-recommends "$pkg";;
 rpm) dnf -y --setopt=install_weak_deps=False install "$pkg";;
 *) pacman -Syu --noconfirm; pacman -U --noconfirm "$pkg";;
esac
set -x
export QT_QPA_PLATFORM=offscreen
doc=/usr/share/scry88
test -s "$doc/LICENSE"
grep -qx "Icon=scry88" /usr/share/applications/scry88.desktop
test -s /usr/share/icons/hicolor/scalable/apps/scry88.svg
test -s /usr/share/pixmaps/scry88.png
for size in 16 22 24 32 48 64 96 128 192 256 512; do
    test -s "/usr/share/icons/hicolor/${size}x${size}/apps/scry88.png"
done
for asset in scry88.png scry88.svg wordmark.png wordmark.svg; do
    test -s "/usr/lib/scry88/scry88/icons/$asset"
done
scry88 --version | grep -q "^Scry88 [0-9]"
test ! -e /etc/xdg/autostart/scry88.desktop
test -s /usr/lib/udev/rules.d/70-scry88.rules
grep -q "^ExecStart=/usr/bin/scry88 run" /usr/lib/systemd/user/scry88.service
scry88 check-profile "$doc/examples/evening.scryprofile"
scry88 run "$doc/examples/day.scryprofile" --frames 1 --output /tmp/frame.png
test -s /tmp/frame.png
python3 -IB -c "import sys; sys.path.insert(0,\"/usr/lib/scry88\"); from scry88.application import Workspace,W; app=W.QApplication([]); e=Workspace(); e.reveal(\"design\",\"$doc/examples/landscape.yaml\"); app.processEvents(); e.reveal(\"themes\"); [e.themes.load_picture() for p in list(e.themes.paths)]; from scry88 import ui; ui.apply(app); from scry88.welcome import Setup; s=Setup(e); s.finish(); assert s.result() or s.message.text(); e.quit()"
XDG_RUNTIME_DIR=$(mktemp -d) python3 -IB -c "import sys,time; sys.path.insert(0,\"/usr/lib/scry88\"); from scry88 import console,terminal; s=console.Session(80,24,[\"/bin/sh\"]); s.send(b\"echo ok-\$((40+2))\\n\"); e=time.time()+3
while time.time()<e: s.receive(); time.sleep(.01)
s.publish(s.screen()); assert terminal.Feed().read() is None; s.sharing=True; s.publish(s.screen()); assert \"ok-42\" in str(terminal.Feed().read()); s.close()"
case "$KIND" in
 deb) apt-get remove -y scry88;;
 rpm) rpm -e scry88;;
 *) pacman -R --noconfirm scry88;;
esac
test ! -e /usr/bin/scry88
test ! -e /usr/share/applications/scry88.desktop
test ! -e /usr/share/pixmaps/scry88.png
! compgen -G "/usr/share/icons/hicolor/*/apps/scry88.*" >/dev/null || exit 1
test ! -e /usr/lib/udev/rules.d/70-scry88.rules
test ! -e /usr/lib/scry88/scry88
echo "PASS $KIND installation, offscreen designer, runtime and removal"
' < "$pkg"
