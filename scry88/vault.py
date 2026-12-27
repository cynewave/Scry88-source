"""Keys for online sources, kept by the desktop's password store (Secret Service).

They are never written to a Scry88 file. A key belongs to one source and one address:
after the address changes, it is not found any more."""

import os
import time

NAME = "org.freedesktop.secrets"
ROOT = "/org/freedesktop/secrets"
WORDS = "org.freedesktop.Secret."
APART = {"application": "scry88"}
PATIENCE = 60


class Unavailable(ValueError):
    pass


class Vault:
    def __init__(self, wait=None):
        """wait(seconds) is called while the desktop asks for its password. None: never ask."""
        self.wait = wait
        try:
            import dbus
            import dbus.bus
        except ImportError as exc:
            raise Unavailable("Keys need a missing part. Panel, Setup shows how to add it.") from exc
        self.dbus = dbus
        try:
            # libdbus remembers the first session address it saw. Use the current one.
            place = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            self.bus = dbus.bus.BusConnection(place) if place else dbus.SessionBus(private=True)
        except dbus.DBusException as exc:
            raise Unavailable("The desktop's password store is not available.") from exc
        try:
            self.service = self.face(ROOT, "Service")
            self.session = self.service.OpenSession("plain", dbus.String("", variant_level=1), timeout=10)[1]
        except dbus.DBusException as exc:
            self.close()
            raise Unavailable("The desktop's password store is not available.") from exc

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.bus.close()

    def face(self, path, name):
        return self.dbus.Interface(self.bus.get_object(NAME, path, introspect=False), WORDS + name)

    def look(self, path, name, key):
        face = self.dbus.Interface(self.bus.get_object(NAME, path, introspect=False), "org.freedesktop.DBus.Properties")
        return face.Get(WORDS + name, key, timeout=10)

    def tags(self, source, address):
        return self.dbus.Dictionary({**APART, "source": source, "address": address}, signature="ss")

    def ask(self, prompt, ready):
        """Let the desktop show its own window. Scry88 never sees that password."""
        if prompt == "/":
            return
        if self.wait is None:
            raise Unavailable("The desktop's password store is locked.")
        self.face(prompt, "Prompt").Prompt("", timeout=10)
        end = time.monotonic() + PATIENCE
        while not ready():
            if time.monotonic() > end:
                raise Unavailable("The desktop's password store stayed locked.")
            self.wait(0.2)

    def items(self, tags):
        opened, locked = self.service.SearchItems(tags, timeout=10)
        if locked:
            prompt = self.service.Unlock(locked, timeout=10)[1]
            self.ask(prompt, lambda: not self.look(locked[0], "Item", "Locked"))
            opened, locked = self.service.SearchItems(tags, timeout=10)
        return opened

    def attempt(self, fn):
        try:
            return fn()
        except self.dbus.DBusException as exc:
            raise Unavailable("The desktop's password store did not answer.") from exc

    def get(self, source, address):
        def read():
            for path in self.items(self.tags(source, address)):
                secret = self.face(path, "Item").GetSecret(self.session, timeout=10)
                return bytes(secret[2]).decode("utf-8", "replace")
            return ""

        return self.attempt(read)

    def put(self, source, address, key):
        dbus = self.dbus

        def write():
            home = self.service.ReadAlias("default", timeout=10)
            if home == "/":
                raise Unavailable("Set up your desktop's password store first, then try again.")
            if self.look(home, "Collection", "Locked"):
                prompt = self.service.Unlock([home], timeout=10)[1]
                self.ask(prompt, lambda: not self.look(home, "Collection", "Locked"))
            details = dbus.Dictionary(
                {
                    WORDS + "Item.Label": f"Scry88 · {source}",
                    WORDS + "Item.Attributes": self.tags(source, address),
                },
                signature="sv",
            )
            secret = dbus.Struct((self.session, dbus.ByteArray(b""), dbus.ByteArray(key.encode()), "text/plain"), signature="oayays")
            made, prompt = self.face(home, "Collection").CreateItem(details, secret, True, timeout=10)
            if made == "/":
                self.ask(prompt, lambda: bool(self.items(self.tags(source, address))))

        self.attempt(write)

    def drop(self, source):
        """Remove every key of a source, whatever its address was."""
        def remove():
            tags = self.dbus.Dictionary({**APART, "source": source}, signature="ss")
            opened, locked = self.service.SearchItems(tags, timeout=10)
            for path in (*opened, *locked):
                self.face(path, "Item").Delete(timeout=10)

        self.attempt(remove)
