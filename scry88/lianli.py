#!/usr/bin/env python3
"""Ubuntu userspace driver for the LIANLI 1cbe:a088 in LCD mode."""

import ctypes as c
import io
import os
import struct
import time
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, modes

try:
    from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES
except ImportError:
    from cryptography.hazmat.primitives.ciphers.algorithms import TripleDES
from PIL import Image, ImageOps

SIZE = (480, 1920)
KEY = b"slv3tuzx"


def header(cmd, tick, args=b""):
    if len(args) > 492:
        raise ValueError("oversized command")
    raw = struct.pack("<B3xI", cmd, tick & 0xFFFFFFFF)
    raw = raw[:2] + b"\x1a\x6d" + raw[4:] + args
    enc = Cipher(TripleDES(KEY * 3), modes.CBC(KEY)).encryptor()
    return (
        enc.update(raw.ljust(500, b"\0") + bytes([4]) * 4)
        + enc.finalize()
        + bytes(6)
        + b"\xa1\x1a"
    )


def find(port):
    matches = []
    for p in Path("/sys/bus/usb/devices").glob("*"):
        if port and p.name != port:
            continue
        try:

            def read(k):
                return (p / k).read_text().strip()

            if (read("idVendor"), read("idProduct")) != ("1cbe", "a088"):
                continue
            iface = Path(str(p) + ":1.0")
            if (iface / "driver").exists():
                raise RuntimeError(
                    "Interface has another driver. Refusing to detach it."
                )
            for addr in ["01", "81"]:
                ep = iface / ("ep_" + addr)
                if (ep / "type").read_text().strip() != "Bulk" or int(
                    (ep / "wMaxPacketSize").read_text(), 16
                ) != 512:
                    raise RuntimeError("Unexpected USB endpoint descriptors")
            node = "/dev/bus/usb/%03d/%03d" % (int(read("busnum")), int(read("devnum")))
            matches.append((p.name, node))
        except FileNotFoundError:
            continue
    if len(matches) != 1:
        if matches:
            ports = ", ".join(sorted(name for name, _ in matches))
            raise RuntimeError(f"Several panels found. Choose one with --port: {ports}")
        raise RuntimeError(
            "No panel found"
            + (f" on USB port {port}" if port else "")
            + ". Check its cable and that it is in LCD mode"
        )
    return matches[0]


TIMEOUT = -7  # LIBUSB_ERROR_TIMEOUT


class Panel:
    def __init__(self, port=None):
        self.port, self.node = find(port)
        try:
            raw = (Path("/sys/bus/usb/devices") / self.port / "serial").read_text().strip()
            self.serial = raw if raw and raw.strip("0") else None
        except (OSError, UnicodeError):
            self.serial = None
        self.tick = 0
        self.lib = c.CDLL("libusb-1.0.so.0")
        self.lib.libusb_error_name.restype = c.c_char_p
        self.handle = c.c_void_p()
        self.ctx = c.c_void_p()

    def check(self, rc):
        if rc < 0:
            raise RuntimeError(self.lib.libusb_error_name(rc).decode())

    def __enter__(self):
        try:
            self.fd = os.open(self.node, os.O_RDWR)
        except PermissionError as exc:
            raise RuntimeError(
                "No permission to use the panel. Run: scry88 setup"
            ) from exc
        try:
            # Confirm identity again on the opened descriptor before claiming it.
            desc = os.read(self.fd, 18)
            if len(desc) != 18:
                raise RuntimeError("Incomplete USB device descriptor")
            if struct.unpack_from("<HH", desc, 8) != (0x1CBE, 0xA088):
                raise RuntimeError("Device changed")
            # The device is already open. Skip libusb's own scan and hotplug thread.
            self.lib.libusb_set_option(None, c.c_int(2))
            self.check(self.lib.libusb_init(c.byref(self.ctx)))
            self.check(
                self.lib.libusb_wrap_sys_device(
                    self.ctx, c.c_ssize_t(self.fd), c.byref(self.handle)
                )
            )
            self.check(self.lib.libusb_claim_interface(self.handle, 0))
        except BaseException:
            self.close()
            raise
        return self

    def close(self):
        if self.handle:
            self.lib.libusb_close(self.handle)
        if self.ctx:
            self.lib.libusb_exit(self.ctx)
        os.close(self.fd)

    def __exit__(self, *exc):
        self.lib.libusb_release_interface(self.handle, 0)
        self.close()

    def transfer(self, ep, data):
        n = c.c_int()
        self.check(
            self.lib.libusb_bulk_transfer(
                self.handle, ep, data, len(data), c.byref(n), 2500
            )
        )
        return n.value

    def send(self, cmd, args=b"", payload=b""):
        self.tick = max(self.tick + 1, time.monotonic_ns() // 1000000)
        if payload:
            args = struct.pack(">I", len(payload))
        packet = header(cmd, self.tick, args) + payload
        try:
            if self.transfer(1, packet) != len(packet):
                raise RuntimeError("short write")
            buf = c.create_string_buffer(512)
            for _ in range(4):
                n = self.transfer(129, buf)
                if n:
                    if n < 9:
                        raise RuntimeError("short reply")
                    return buf.raw[:n]
            raise RuntimeError("only zero-length replies")
        except RuntimeError as e:
            raise RuntimeError(f"command {cmd:#04x}: {e}") from e

    def version(self):
        r = self.send(10)
        return r[8:72].split(b"\0")[0].decode("ascii", "replace").strip()

    def drain(self):
        """Discard replies meant for an earlier program that stopped before reading them.

        Otherwise each later reply is read one command late, including the queue status."""
        buf = c.create_string_buffer(512)
        n = c.c_int()
        for _ in range(8):
            rc = self.lib.libusb_bulk_transfer(self.handle, 129, buf, 512, c.byref(n), 250)
            if rc == TIMEOUT:
                return
            self.check(rc)
        raise RuntimeError("panel keeps sending unexpected replies")

    def start(self):
        self.drain()
        self.send(123)
        time.sleep(0.15)
        print("Firmware:", self.version(), flush=True)
        self.send(15, bytes([120]))
        self.send(17)
        self.send(52)
        blank = io.BytesIO()
        Image.new("RGBA", SIZE).save(blank, "PNG")
        self.send(102, payload=blank.getvalue())

    def brightness(self, level):
        if type(level) is not int or not 1 <= level <= 100:
            raise ValueError("Brightness must be 1–100")
        self.send(14, bytes([level]))

    def frame(self, jpg):
        if not 0 < len(jpg) <= 512000:
            raise ValueError("JPEG length")
        r = self.send(101, payload=jpg)
        if r[8] > 3:
            for _ in range(60):
                time.sleep(0.05)
                if self.send(122)[8] <= 2:
                    break
            else:
                raise RuntimeError("panel queue stalled")
        return r[:12].hex(" ")


def jpeg(im, angle):
    if angle:
        im = im.transpose(
            {
                90: Image.Transpose.ROTATE_270,
                180: Image.Transpose.ROTATE_180,
                270: Image.Transpose.ROTATE_90,
            }[angle]
        )
    # Both calls copy the picture, so skip them when it already fits.
    if im.mode != "RGB":
        im = im.convert("RGB")
    if im.size != SIZE:
        im = ImageOps.pad(im, SIZE, color="black")
    for q in (92, 84, 74, 60, 45, 30):
        stream = io.BytesIO()
        im.save(stream, "JPEG", quality=q, subsampling=2)
        if stream.tell() <= 512000:
            return stream.getvalue()
    raise ValueError("Could not fit frame")
