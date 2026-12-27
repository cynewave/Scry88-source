"""The panel answers in order, so a reply nobody read would shift every later one."""

import contextlib
import ctypes as c
import io
import unittest
from unittest.mock import patch

from scry88 import lianli


class Link:
    """Stands in for libusb. Each command queues one reply that names it."""

    def __init__(self, waiting=(), endless=False):
        self.queue, self.endless, self.log = list(waiting), endless, []

    def libusb_error_name(self, rc):
        return b"LIBUSB_ERROR_NO_DEVICE"

    def libusb_bulk_transfer(self, handle, ep, data, size, count, wait):
        n = c.cast(count, c.POINTER(c.c_int))
        if ep == 1:
            cmd = self.next
            text = b"model_1" if cmd == 10 else b""
            self.queue.append(bytes([cmd]) + bytes(7) + text.ljust(504, b"\0"))
            n[0] = size
            return 0
        if self.endless:
            n[0] = 512
            return 0
        if not self.queue:
            return self.empty
        reply = self.queue.pop(0)
        c.memmove(data, reply, len(reply))
        n[0] = len(reply)
        return 0

    empty = lianli.TIMEOUT


class Replies(unittest.TestCase):
    def start(self, link):
        panel = object.__new__(lianli.Panel)
        panel.lib, panel.handle, panel.tick = link, None, 0

        def header(cmd, tick, args):
            link.next = cmd
            return bytes(512)

        out = io.StringIO()
        with (
            patch.object(lianli, "header", header),
            patch.object(lianli.time, "sleep"),
            contextlib.redirect_stdout(out),
        ):
            panel.start()
            last = panel.send(122)[0]
        return out.getvalue().strip(), last

    def test_old_replies_are_discarded(self):
        old = bytes([101]) + bytes(511)
        for waiting in ([], [old], [b"", old, old]):
            self.assertEqual(self.start(Link(waiting)), ("Firmware: model_1", 122))

    def test_other_errors_and_endless_replies_stop(self):
        link = Link()
        link.empty = -4
        with self.assertRaisesRegex(RuntimeError, "NO_DEVICE"):
            self.start(link)
        with self.assertRaisesRegex(RuntimeError, "unexpected replies"):
            self.start(Link(endless=True))


if __name__ == "__main__":
    unittest.main()
