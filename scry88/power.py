"""Follow Linux display blanking and logind sleep without setting desktop policy."""

import os
import sys
import time
from pathlib import Path


def displays(root=Path("/sys/class/drm")):
    """Return True if any real connector is on, None when state is unavailable."""
    observed = False
    for path in root.glob("card*-*"):
        if "-Writeback-" in path.name or "-Virtual-" in path.name:
            continue
        try:
            enabled = (path / "enabled").read_text().strip()
            mode = (path / "dpms").read_text().strip()
        except OSError:
            continue
        if enabled == "enabled" and mode == "On":
            return True
        if enabled in ("disabled", "enabled") and mode in (
            "On",
            "Off",
            "Standby",
            "Suspend",
        ):
            observed = True
    return False if observed else None


class SystemPower:
    def __init__(self):
        self.sleeping = False
        self.resumed = False
        self.screen_off = False
        self.seen_display = False
        self.next_check = 0
        self.delay_fd = None
        self.bus = self.context = self.manager = None
        self.clock = self.sleep_time()
        try:
            import dbus
            from dbus.mainloop.glib import DBusGMainLoop
            from gi.repository import GLib

            self.context = GLib.MainContext.default()
            self.bus = dbus.SystemBus(private=True, mainloop=DBusGMainLoop())
            proxy = self.bus.get_object(
                "org.freedesktop.login1", "/org/freedesktop/login1", introspect=False
            )
            self.manager = dbus.Interface(proxy, "org.freedesktop.login1.Manager")
            self.subscription = self.manager.connect_to_signal(
                "PrepareForSleep", self.prepare
            )
            self.inhibit()
        except (ImportError, RuntimeError, OSError) as exc:
            self.warn(exc)
        except Exception as exc:
            # dbus-python exceptions are optional on minimal installations.
            self.warn(exc)

    @staticmethod
    def sleep_time():
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()

    @staticmethod
    def warn(exc):
        print(f"Scry88 power event unavailable: {exc}", file=sys.stderr, flush=True)

    def inhibit(self):
        if self.manager is not None and self.delay_fd is None:
            try:
                self.delay_fd = self.manager.Inhibit(
                    "sleep",
                    "Scry88",
                    "Blank USB dashboard",
                    "delay",
                    signature="ssss",
                    timeout=2,
                ).take()
                os.set_inheritable(self.delay_fd, False)
            except Exception as exc:
                self.warn(exc)

    def ready(self):
        if self.delay_fd is not None:
            os.close(self.delay_fd)
            self.delay_fd = None

    def prepare(self, sleeping):
        self.sleeping = bool(sleeping)
        if not sleeping:
            self.resumed = True
            self.next_check = 0

    def poll(self):
        if self.context:
            for _ in range(16):
                if not self.context.iteration(False):
                    break
        clock = self.sleep_time()
        if clock - self.clock > 0.5:
            self.prepare(False)
        self.clock = clock
        if self.resumed:
            self.inhibit()
        now = time.monotonic()
        if now >= self.next_check:
            active = displays()
            self.seen_display |= active is True
            self.screen_off = self.seen_display and active is False
            self.next_check = now + 1
        return self.sleeping or self.screen_off

    def close(self):
        self.ready()
        if self.bus is not None:
            self.bus.close()
