"""Ask the desktop whether the screen is locked. Read only, no listener.

Three answers matter: locked, unlocked and unknown. Only a clear "unlocked" from
every service that has ever answered counts as unlocked. The session service says
"unlocked" also on desktops that never tell it about their lock, so its word alone
counts only once it has reported a lock."""

import threading
import time

from .terminal import suspend_time

SAVERS = (
    ("org.freedesktop.ScreenSaver", "/ScreenSaver"),
    ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"),
    ("org.cinnamon.ScreenSaver", "/org/cinnamon/ScreenSaver"),
    ("org.mate.ScreenSaver", "/org/mate/ScreenSaver"),
    ("org.xfce.ScreenSaver", "/org/xfce/ScreenSaver"),
)
EVERY = 1
SLOWEST = 10
FRESH = 5


def connect(system):
    import dbus

    bus = (dbus.SystemBus if system else dbus.SessionBus)(private=True)
    # Otherwise libdbus ends the whole program when the bus restarts.
    bus.set_exit_on_disconnect(False)
    return bus


def login():
    """The session's own lock state from systemd."""
    bus = connect(True)
    session = bus.get_object(
        "org.freedesktop.login1",
        "/org/freedesktop/login1/session/auto",
        introspect=False,
    )
    return bus.close, lambda: session.Get(
        "org.freedesktop.login1.Session",
        "LockedHint",
        dbus_interface="org.freedesktop.DBus.Properties",
        timeout=1,
    )


def saver(name, path):
    def start():
        bus = connect(False)
        if not bus.name_has_owner(name):
            bus.close()
            raise LookupError(name)
        lock = bus.get_object(name, path, introspect=False)
        return bus.close, lambda: lock.GetActive(dbus_interface=name, timeout=1)

    return start


class Source:
    def __init__(self, start):
        self.start = start
        self.proven = start is not login
        self.close = self.check = None
        self.known = False
        self.next = 0
        self.delay = 1

    def ask(self, now):
        """True, False, or None when there is no answer right now."""
        if self.check is None and now < self.next:
            return None
        try:
            if self.check is None:
                self.close, self.check = self.start()
            answer = bool(self.check())
        except Exception:
            # dbus-python is optional, and any of these services may be absent.
            self.drop()
            self.next = now + self.delay
            self.delay = min(SLOWEST, self.delay * 2)
            return None
        self.known = True
        self.proven = self.proven or answer
        self.delay = 1
        return answer

    def drop(self):
        try:
            if self.close:
                self.close()
        except Exception:
            pass
        self.close = self.check = None


class Lock:
    """Asks in its own thread, so a slow desktop service never blocks the window."""

    def __init__(self, starts=None):
        if starts is None:
            starts = [login, *(saver(*row) for row in SAVERS)]
        self.sources = [Source(start) for start in starts]
        self.answer = None
        self.asked = None
        self.known = False
        self.ended = threading.Event()

    def begin(self):
        threading.Thread(target=self.loop, daemon=True).start()
        return self

    def loop(self):
        while not self.ended.is_set():
            self.poll(time.monotonic())
            self.ended.wait(EVERY)
        for source in self.sources:
            source.drop()

    def end(self):
        self.ended.set()

    def poll(self, now):
        slept = suspend_time()
        found = [(source, source.ask(now)) for source in self.sources]
        if any(answer for _, answer in found):
            result = True
        elif any(source.known and answer is None for source, answer in found):
            result = None
        else:
            result = False if any(answer is False and source.proven for source, answer in found) else None
        self.known = any(source.known and source.proven for source in self.sources)
        self.answer = result
        self.slept = slept
        self.asked = time.monotonic()

    @property
    def ready(self):
        """True once every service has been asked at least once."""
        return self.asked is not None

    @property
    def fresh(self):
        return (
            self.ready
            and time.monotonic() - self.asked <= FRESH
            and abs(suspend_time() - self.slept) < 0.05
        )

    def state(self):
        """True for locked, False for unlocked, None when that is not certain."""
        if not self.fresh:
            return None if self.answer is not True else True
        return self.answer
