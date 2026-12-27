import contextlib
import http.server
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import connect, devices, diagnostics, feeds, onboard, online, ui, vault
from scry88.qt import C, W

ROOT = Path(__file__).parent.parent
KEY = "secret-key-5f1c"


def source(kind, address=online.WEATHER, items=(), interval=None, enabled=True, id=None):
    return dict(id=id or kind, kind=kind, address=address, interval=interval or online.KINDS[kind][2], items=list(items), enabled=enabled)


class Web(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_GET(self):
        self.server.seen.append((self.path, dict(self.headers)))
        answer = self.server.answers.get(self.path.partition("?")[0], 404)
        if callable(answer):
            return answer(self)
        status, body = (answer, b"{}") if isinstance(answer, int) else (200, answer if isinstance(answer, bytes) else json.dumps(answer).encode())
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "run").mkdir(mode=0o700)
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root) for k in ("CONFIG", "STATE", "DATA")} | {"XDG_RUNTIME_DIR": str(self.root / "run")}))

    def web(self, **answers):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
        server.daemon_threads = True
        server.answers, server.seen = {"/" + k.replace("__", "/"): v for k, v in answers.items()}, []
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_port}"

    def values(self, data):
        return {r["id"]: r.get("value", r.get("error")) for r in data["values"]}


class Settings(Base):
    def test_checked(self):
        good = [
            source("weather", items=[52.5, -13.4]), source("home", "http://homeassistant.local:8123", ["sensor.a_b"]), source("printer", "https://10.0.0.2/octoprint"),
            source("ups", "nut://127.0.0.1", ["ups"]), source("server", "https://example.org", id="server-2"),
        ]
        online.save(good)
        self.assertEqual(online.load(), good)
        self.assertEqual(online.path().stat().st_mode & 0o077, 0)
        for bad in (
            source("weather", items=[52.52, 13.4]), source("weather", items=[95, 0]), source("weather", "https://evil.example", [1, 2]), source("weather", items=[1, 2], interval=60),
            source("home", "http://h", []), source("home", "http://h", ["../../etc"]), source("home", "http://user:pw@h", ["a.b"]), source("home", "http://h?x=1", ["a.b"]), source("home", "file:///etc/passwd", ["a.b"]), source("home", "http://h\r\nX: y", ["a.b"]),
            source("ups", "nut://h", ["a b"]), source("ups", "http://h", ["ups"]), source("server", "ftp://h"), source("server", "http://h:99999"), source("server", "http://h", id="home"), source("server", "http://h") | {"token": "x"}, 5,
        ):
            with self.subTest(str(bad)), self.assertRaises(ValueError):
                online.check(bad)
        online.path().write_text(json.dumps({"version": 1, "sources": [good[0], {"id": 5}, good[4]]}))
        self.assertEqual([s["id"] for s in online.load()], ["weather", "server-2"])

    def test_says_what_goes_out(self):
        words = online.explain(source("weather", items=[52.5, 13.4]))
        self.assertEqual(words, "Contacts https://api.open-meteo.com every 30 minutes and sends the rough location 52.5, 13.4.")
        for kind, address, items in (("home", "http://h", ["a.b"]), ("printer", "http://h", []), ("ups", "nut://h", ["u"]), ("server", "http://h", [])):
            self.assertIn(address, online.explain(source(kind, address, items)))


class Asking(Base):
    def test_weather(self):
        web, base = self.web(v1__forecast={
            "current": {"temperature_2m": -3.6, "relative_humidity_2m": 81, "weather_code": 73, "wind_speed_10m": 11.2},
            "daily": {"temperature_2m_max": [1.2], "temperature_2m_min": [-6.4], "precipitation_probability_max": [None]},
        })
        with patch.object(online, "WEATHER", base):
            found = self.values(online.once(source("weather", base, [52.5, 13.4]), ""))
        self.assertEqual(found, {"temperature": -4, "sky": "Snow", "humidity": 81, "wind": 11, "high": 1, "low": -6})
        self.assertIn("latitude=52.5&longitude=13.4&", web.seen[0][0])
        self.assertEqual(web.seen[0][1]["User-Agent"], "Scry88")

    def test_home(self):
        web, base = self.web(
            api__states__sensor_kitchen={}, **{
                "api__states__sensor.kitchen": {"state": "21.4", "attributes": {"friendly_name": "Kitchen", "unit_of_measurement": "°C"}},
                "api__states__light.desk": {"state": "on", "attributes": {}}, "api__states__sensor.gone": {"state": "unavailable"},
            })
        data = online.once(source("home", base, ["sensor.kitchen", "light.desk", "sensor.gone", "sensor.none", "switch.kitchen"]), KEY)
        self.assertEqual(self.values(data), {"kitchen": 21.4, "desk": "on", "gone": "Unavailable", "none": "Not found", "kitchen-4": "Not found"})
        self.assertEqual(web.seen[0][1]["Authorization"], "Bearer " + KEY)

    def test_printer(self):
        web, base = self.web(api__job={"state": "Printing", "job": {"file": {"name": "boat.gcode"}}, "progress": {"completion": 41.7, "printTimeLeft": 600}})
        ask = lambda: online.once(source("printer", base), KEY)["jobs"]
        row = ask()[0]
        self.assertEqual((row["name"], row["state"], row["progress"]), ("boat.gcode", "running", 41.7))
        for said, state in (("Paused", "waiting"), ("Offline (Error: x)", "failed"), ("Cancelling", "cancelled")):
            web.answers["/api/job"] = {"state": said}
            self.assertEqual(ask()[0]["state"], state)
        web.answers["/api/job"] = {"state": "Operational", "progress": {"completion": 100}}
        self.assertEqual(ask()[0]["state"], "done")
        web.answers["/api/job"] = {"state": "Operational", "progress": None, "job": 5}
        self.assertEqual(ask(), [])

    def test_ups(self):
        known = {"ups.status": "OB DISCHRG", "battery.charge": "87", "battery.runtime": "1830"}

        class Nut(socketserver.StreamRequestHandler):
            def handle(self):
                while line := self.rfile.readline():
                    _, _, name, var = line.decode().split()
                    self.wfile.write((f'VAR {name} {var} "{known[var]}"\n' if var in known else "ERR VAR-NOT-SUPPORTED\n").encode() if name == "ups" else b"ERR UNKNOWN-UPS\n")

        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Nut)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"nut://127.0.0.1:{server.server_address[1]}"
        self.assertEqual(self.values(online.once(source("ups", base, ["ups"]), "")), {"status": "On battery", "charge": 87, "left": 30})
        with self.assertRaisesRegex(ValueError, "No UPS"):
            online.once(source("ups", base, ["other"]), "")

    def test_server(self):
        web, base = self.web(up=200, broken=500, moved=302)
        for path, words in (("/up", "Up"), ("/broken", "Error 500"), ("/moved", "Up")):
            self.assertEqual(self.values(online.once(source("server", base + path), ""))["status"], words)
        self.assertNotIn("/elsewhere", [p for p, _ in web.seen], "Redirects are not followed")
        web.shutdown()
        web.server_close()
        self.assertEqual(self.values(online.once(source("server", base), "")), {"status": "Down"})

    def test_bad_answers(self):
        def endless(h):
            h.send_response(200)
            h.end_headers()
            with contextlib.suppress(OSError):
                while True:
                    h.wfile.write(b" " * 65536)

        def slow(h):
            h.send_response(200)
            h.end_headers()
            with contextlib.suppress(OSError):
                for _ in range(100):
                    h.wfile.write(b" ")
                    h.wfile.flush()
                    time.sleep(0.1)

        web, base = self.web(api__job=endless)
        ask = lambda: online.once(source("printer", base), KEY)
        with self.assertRaisesRegex(ValueError, "too large"):
            ask()
        for bad in (b"", b"<html>", b"[1]", b"[" * 90000, b'{"state": 5, "progress": {"completion": NaN}, "job": {"file": {"name": ["x"]}}}', 302, 500):
            web.answers["/api/job"] = bad
            try:
                feeds.check(dict(format="scry88-data", version=1, producer="printer", sent=1, **ask()), "printer")
            except ValueError:
                pass
        web.answers["/api/job"] = slow
        start = time.monotonic()
        with patch.object(online, "PATIENCE", 0.6), self.assertRaises(TimeoutError):
            ask()
        self.assertLess(time.monotonic() - start, 3)
        for status in (401, 403):
            web.answers["/api/job"] = status
            with self.assertRaises(online.Refused):
                ask()
        for bad in ("", "a\r\nX: y", "ключ"):
            with self.assertRaises(online.Refused):
                online.once(source("printer", base), bad)

    def test_keys_stay_near_without_encryption(self):
        web, base = self.web(api__job={"state": "Printing"})
        with patch.object(online, "private", return_value=False), self.assertRaisesRegex(ValueError, "https"):
            online.once(source("printer", base), KEY)
        self.assertEqual(web.seen, [], "Nothing was sent")
        for ip, near in (("192.168.1.5", True), ("127.0.0.1", True), ("::1", True), ("fe80::1%eth0", True), ("::ffff:10.0.0.1", True), ("8.8.8.8", False), ("::ffff:8.8.8.8", False), ("2606:4700::1111", False)):
            self.assertEqual(online.private(ip), near, ip)

    def test_certificates_are_checked(self):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", self.root / "k", "-out", self.root / "c", "-days", "1", "-subj", "/CN=localhost"], check=True, capture_output=True)
        web, base = self.web(api__job={"state": "Printing"})
        context = online.ssl.SSLContext(online.ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.root / "c", self.root / "k")
        web.socket = context.wrap_socket(web.socket, server_side=True)
        with self.assertRaises(online.ssl.SSLCertVerificationError) as caught:
            online.once(source("printer", base.replace("http", "https").replace("127.0.0.1", "localhost")), KEY)
        self.assertEqual(online.problem(caught.exception), "Its certificate cannot be verified")
        self.assertEqual(web.seen, [])


class Service(Base):
    def test_outage_revoked_key_and_return(self):
        web, base = self.web(api__job={"state": "Printing", "progress": {"completion": 10}})
        box = online.Collector([source("printer", base), source("server", base, enabled=False)])
        feeds.allow("printer", True)
        feed = feeds.Feed()

        def seen():
            feed.next = 0
            return feed.sample(["data.printer.print.state"]).get("data.printer.print.state")

        with patch.object(online, "key_for", return_value=KEY) as keys:
            self.assertEqual(box.step(0), 15)
            self.assertEqual(seen(), "Running")
            web.answers["/api/job"] = 500
            waits = [box.step(t) for t in (100, 1000, 10000, 100000)]
            self.assertEqual(waits, [30, 60, 120, 240], "Asks less and less often")
            self.assertEqual(seen(), "Running", "The last answer stays until it expires")
            self.assertIn("error 500", online.states()["printer"]["problem"])
            web.answers["/api/job"] = 401
            self.assertEqual(box.step(200000), online.SLOWEST)
            self.assertEqual(seen(), "Error")
            web.answers["/api/job"] = {"state": "Paused"}
            box.step(300000)
            self.assertEqual((seen(), online.states()["printer"]["problem"]), ("Waiting", ""))
            self.assertGreater(keys.call_count, 1, "A new key is read after a failure")
        self.assertEqual({p for p, _ in web.seen}, {"/api/job"}, "A source that is off is never asked")
        everything = b"".join(p.read_bytes() for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn(KEY.encode(), everything)

    def test_a_locked_store_is_tried_again_soon(self):
        box = online.Collector([source("printer", "http://127.0.0.1:9")])
        with patch.object(online, "key_for", side_effect=vault.Unavailable("Locked")):
            self.assertEqual(box.step(0), 60)

    def test_unit_comes_and_goes(self):
        with patch.object(onboard, "control") as control, patch.object(onboard, "available", return_value=True):
            online.apply()
            self.assertEqual((control.call_count, online.unit().exists()), (0, False), "A clean installation has no such service")
            online.save([source("weather", items=[1, 2])])
            online.apply()
            text = online.unit().read_text()
            self.assertIn("collect", text)
            self.assertIn("AF_INET6", text)
            self.assertFalse(online.outdated())
            self.assertTrue(online.outdated(self.root / "newer/launch.py"))
            online.save([source("weather", items=[1, 2], enabled=False)])
            online.apply()
            self.assertFalse(online.unit().exists())
            self.assertIn(("disable", "--now", online.UNIT), [c.args for c in control.call_args_list])
            online.unit().write_text("[Service]\n")
            with self.assertRaises(ValueError):
                online.apply()
        self.assertIn("RestrictAddressFamilies=AF_UNIX\n", (onboard.TEMPLATES / onboard.UNIT).read_text(), "The display stays offline")

    def test_ends_when_nothing_is_on(self):
        start = time.monotonic()
        result = subprocess.run([sys.executable, "-I", str(devices.LAUNCH), "collect"], timeout=20, capture_output=True)
        self.assertEqual(result.returncode, 0)
        self.assertLess(time.monotonic() - start, 10)

    def test_the_rest_never_loads_it(self):
        code = "import sys; from scry88 import application, runtime, designer, manager, packs, widgetfile, theme; print([m for m in ('scry88.online', 'scry88.vault', 'http.client', 'ssl') if m in sys.modules])"
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "[]", out.stderr)

    def test_reports_and_backups_leave_it_out(self):
        online.save([source("home", "http://private-house.local:8123", ["sensor.bedroom"])])
        self.assertNotIn("private-house", diagnostics.command())


class Keys(Base):
    def setUp(self):
        super().setUp()
        bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"], stdout=subprocess.PIPE, text=True)
        self.addCleanup(bus.stdout.close)
        self.addCleanup(bus.wait)
        self.addCleanup(bus.kill)
        self.enterContext(patch.dict(os.environ, DBUS_SESSION_BUS_ADDRESS=bus.stdout.readline().strip()))

    def store(self):
        store = subprocess.Popen([sys.executable, str(ROOT / "tests/secret_service.py")], stdout=subprocess.PIPE, text=True)
        self.addCleanup(store.stdout.close)
        self.addCleanup(store.wait)
        self.addCleanup(store.kill)
        self.assertEqual(store.stdout.readline(), "ready\n")

    def test_no_store(self):
        with self.assertRaises(vault.Unavailable):
            vault.Vault()

    def test_kept_read_replaced_and_removed(self):
        self.store()
        with vault.Vault(time.sleep) as v:
            self.assertEqual(v.get("home", "http://a"), "")
            v.put("home", "http://a", KEY)
            v.put("home", "http://a", KEY + "2")
            v.put("printer", "http://a", "other")
            self.assertEqual(v.get("home", "http://a"), KEY + "2")
            self.assertEqual(v.get("home", "http://b"), "", "Never sent to another address")
            v.service.get_dbus_method("Lock", "test.Control")()
            with vault.Vault() as silent, self.assertRaises(vault.Unavailable):
                silent.get("home", "http://a")
            self.assertEqual(v.get("home", "http://a"), KEY + "2", "After the desktop's own prompt")
            v.drop("home")
            self.assertEqual((v.get("home", "http://a"), v.get("printer", "http://a")), ("", "other"))

    def test_window(self):
        self.store()
        app = type(self).app = W.QApplication.instance() or W.QApplication([])
        ui.apply(app)
        web, base = self.web(api__job={"state": "Printing", "progress": {"completion": 10}})
        with patch.object(onboard, "control"), patch.object(onboard, "available", return_value=True), patch.object(W.QMessageBox, "warning") as warned:
            window = connect.Data()
            self.addCleanup(window.deleteLater)
            form = connect.Source(window)
            form.kind.setCurrentIndex(form.kind.findData("printer"))
            self.assertFalse(form.go.isEnabled())
            form.address.setText(base)
            form.key.setText(KEY)
            self.assertTrue(form.go.isEnabled())
            self.assertIn("not encrypted", form.goes.text())
            self.assertEqual(web.seen, [], "Nothing is contacted while typing")
            form.test()
            for _ in range(200):
                app.processEvents()
                if form.test_button.isEnabled():
                    break
                time.sleep(0.05)
            self.assertEqual(form.result_words.text(), "Works. Print: Running")
            with patch.object(connect, "Source", return_value=form), patch.object(form, "exec", return_value=1), patch.object(form, "deleteLater"):
                window.add()
            self.assertEqual(([s["id"] for s in online.load()], warned.call_args_list), (["printer"], []))
            self.assertEqual(feeds.allowed(), {"printer"})
            self.assertEqual(online.key_for(online.load()[0]), KEY)
            self.assertNotIn(KEY, online.path().read_text())
            window.sources.item(0).setCheckState(C.Qt.CheckState.Unchecked)
            self.assertEqual((online.load()[0]["enabled"], feeds.allowed(), online.unit().exists()), (False, set(), False))
            app.processEvents()
            window.sources.setCurrentRow(0)
            window.remove()
            self.assertEqual(online.load(), [])
            with vault.Vault() as v:
                self.assertEqual(v.get("printer", base), "")
            warned.assert_not_called()
            # systemd refuses: nothing is left half on.
            onboard.control.side_effect = ValueError("no")
            window.store(source("server", "https://example.org"))
            self.assertEqual((online.load(), feeds.allowed()), ([], set()))
            warned.assert_called_once()


if __name__ == "__main__":
    unittest.main()
