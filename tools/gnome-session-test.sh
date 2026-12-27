#!/bin/bash
# Run with dbus-run-session as a disposable non-root user with the .deb installed.
set -euo pipefail
test "$(id -u)" != 0
export XDG_CURRENT_DESKTOP=GNOME XDG_SESSION_TYPE=wayland GSETTINGS_BACKEND=memory
export LIBGL_ALWAYS_SOFTWARE=1 QT_QPA_PLATFORM=wayland
XDG_RUNTIME_DIR=$(mktemp -d)
export XDG_RUNTIME_DIR
gnome-shell --version
gnome-shell --headless --no-x11 --virtual-monitor 1920x1080 --wayland-display scry-wayland &
shellpid=$!
trap 'kill "$shellpid" 2>/dev/null || true' EXIT
export WAYLAND_DISPLAY=scry-wayland
gdbus wait --session --timeout 20 org.gnome.Shell
sleep 2
kill -0 "$shellpid"
timeout 45 python3 -I -u "$(dirname "$0")/gnome_smoke.py"
for app in scry88; do
  WAYLAND_DEBUG=client gio launch "/usr/share/applications/$app.desktop" 2> "$XDG_RUNTIME_DIR/$app.log"
  sleep 2
  grep -m1 "set_app_id(\"$app\")" "$XDG_RUNTIME_DIR/$app.log"
  grep -m1 'wl_surface.*attach(wl_buffer' "$XDG_RUNTIME_DIR/$app.log"
  echo "PASS $app launcher"
done
timeout 5 scry88 playback
timeout 5 scry88 manager
echo "PASS second manager invocation exited"
kill -0 "$shellpid"
