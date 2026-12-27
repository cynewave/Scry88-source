#!/bin/sh
# Apply the USB rule to a panel that is already connected. Nothing else is started.
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload || true
    udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=1cbe --attr-match=idProduct=a088 || true
fi
