#!/bin/bash
# upgrade-test.sh OLD NEW: a saved dashboard must survive upgrade, downgrade,
# removal and reinstallation. Packages enter by stdin. No host folder is mounted.
set -euo pipefail
old=$(realpath "$1") new=$(realpath "$2")
case "$new" in
  *.deb) image=${IMAGE:-ubuntu:26.04}; kind=deb;;
  *.rpm) image=fedora:latest; kind=rpm;;
  *.pkg.tar.zst) image=archlinux:base; kind=pkg.tar.zst;;
  *) echo 'Unsupported package' >&2; exit 2;;
esac
{ tar c -C "$(dirname "$old")" --transform "s|.*|old.$kind|" "$(basename "$old")"
  tar c -C "$(dirname "$new")" --transform "s|.*|new.$kind|" "$(basename "$new")"; } |
docker run --rm -i --memory=1500m --pids-limit=256 -e KIND="$kind" "$image" /bin/bash -euc '
cd /tmp; tar x --ignore-zeros
case "$KIND" in
 deb) export DEBIAN_FRONTEND=noninteractive; apt-get -qq update
  put() { apt-get install -y --allow-downgrades --no-install-recommends "/tmp/$1.deb"; }
  drop() { apt-get remove -y scry88; };;
 rpm)
  put() {
    how=install
    if [ "$1" = old ] && rpm -q scry88 >/dev/null; then how=downgrade; fi
    dnf -y --setopt=install_weak_deps=False $how "/tmp/$1.rpm"
  }
  drop() { rpm -e scry88; };;
 *) pacman -Syu --noconfirm
  put() { pacman -U --noconfirm "/tmp/$1.$KIND"; }
  drop() { pacman -R --noconfirm scry88; };;
esac
sums() { (cd ~/.config && find scry88 -type f -exec sha256sum {} + | sort); }
check() {
    test "$(sums)" = "$saved"
    scry88 check-profile ~/.config/scry88/dashboard.scryprofile
    rm -f /tmp/frame.png
    scry88 run ~/.config/scry88/dashboard.scryprofile --frames 1 --output /tmp/frame.png
    test -s /tmp/frame.png
    test -s /usr/share/icons/hicolor/256x256/apps/scry88.png
    test -s /usr/lib/udev/rules.d/70-scry88.rules
    echo "== $1: $(scry88 --version)"
}
put old
first=$(scry88 --version)
python3 -IBc "import sys; sys.path.insert(0,\"/usr/lib/scry88\"); from scry88 import onboard; onboard.create(\"simple\",90)"
saved=$(sums); test -n "$saved"
check old
put new; check upgraded; test "$(scry88 --version)" != "$first"
put old; check downgraded; test "$(scry88 --version)" = "$first"
drop; test ! -e /usr/bin/scry88; test "$(sums)" = "$saved"
put new; check reinstalled
echo "PASS $KIND upgrade, downgrade, removal and reinstallation"
'
