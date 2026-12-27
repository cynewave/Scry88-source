"""A stand-in for the desktop's password store, for tests on a private message bus."""

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

W = "org.freedesktop.Secret."
HOME = "/org/freedesktop/secrets/collection/login"
PROPS = "org.freedesktop.DBus.Properties"


class Item(dbus.service.Object):
    def __init__(self, bus, path, tags, secret):
        super().__init__(bus, path)
        self.path, self.tags, self.secret = path, tags, secret

    @dbus.service.method(W + "Item", in_signature="o", out_signature="(oayays)")
    def GetSecret(self, session):
        return dbus.Struct((session, dbus.ByteArray(b""), dbus.ByteArray(self.secret), "text/plain"), signature="oayays")

    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, face, key):
        return state["locked"]

    @dbus.service.method(W + "Item", out_signature="o")
    def Delete(self):
        del items[self.path]
        self.remove_from_connection()
        return "/"


class Collection(dbus.service.Object):
    @dbus.service.method(W + "Collection", in_signature="a{sv}(oayays)b", out_signature="oo", byte_arrays=True)
    def CreateItem(self, details, secret, replace):
        tags = dict(details[W + "Item.Attributes"])
        for item in list(items.values()):
            if item.tags == tags:
                item.Delete()
        counter[0] += 1
        path = f"{HOME}/{counter[0]}"
        items[path] = Item(self.connection, path, tags, bytes(secret[2]))
        return path, "/"

    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, face, key):
        return state["locked"]


class Prompt(dbus.service.Object):
    @dbus.service.method(W + "Prompt", in_signature="s")
    def Prompt(self, window):
        GLib.timeout_add(150, lambda: state.update(locked=False))


class Service(dbus.service.Object):
    @dbus.service.method(W + "Service", in_signature="sv", out_signature="vo")
    def OpenSession(self, algorithm, data):
        return "", "/org/freedesktop/secrets/session/1"

    @dbus.service.method(W + "Service", in_signature="a{ss}", out_signature="aoao")
    def SearchItems(self, tags):
        found = dbus.Array([p for p, i in items.items() if all(i.tags.get(k) == v for k, v in tags.items())], signature="o")
        none = dbus.Array([], signature="o")
        return (none, found) if state["locked"] else (found, none)

    @dbus.service.method(W + "Service", in_signature="ao", out_signature="aoo")
    def Unlock(self, paths):
        return dbus.Array([], signature="o"), "/prompt"

    @dbus.service.method(W + "Service", in_signature="s", out_signature="o")
    def ReadAlias(self, name):
        return HOME

    @dbus.service.method("test.Control")
    def Lock(self):
        state["locked"] = True


items, counter, state = {}, [0], {"locked": False}
dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
name = dbus.service.BusName("org.freedesktop.secrets", bus)
keep = Service(bus, "/org/freedesktop/secrets"), Collection(bus, HOME), Prompt(bus, "/prompt")
print("ready", flush=True)
GLib.MainLoop().run()
