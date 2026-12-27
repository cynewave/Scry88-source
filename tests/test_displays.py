import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import adapters, devices, displays, onboard, privacy, resources, screens, sensors, service, theme, ui
from scry88.adapters import Found
from scry88.qt import W

ROOT = Path(__file__).parent.parent
RED, GREEN, BLUE = "#ff0000", "#00ff00", "#0000ff"


def row(name="main", serial="A1", port="1-3", **more):
    return dict(id=name, name="Display " + name, model="lianli88", serial=serial, port=port, profile="", rotation=None, private=False, enabled=True) | more


def found(port, serial=""):
    return Found("lianli88", port, "/dev/null", "Access available", serial)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "run").mkdir(mode=0o700)
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root) for k in ("CONFIG", "STATE", "DATA")} | {"XDG_RUNTIME_DIR": str(self.root / "run")}))

    def schedule(self, path, color, widgets=(), **plan):
        path.parent.mkdir(parents=True, exist_ok=True)
        theme.write(path.with_suffix(".yaml"), dict(version=1, rotation=90, background=color, widgets=list(widgets)))
        theme.write_yaml(path, dict(version=1, pages=[dict(layout=path.with_suffix(".yaml").name, seconds=60)], brightness=70) | plan)
        return path


class Settings(Base):
    def test_only_for_several(self):
        displays.save([row()])
        self.assertFalse(displays.path().exists())
        rows = [row(), row("2", "B2", "1-4", profile="/x/a.scryprofile", rotation=0, private=True)]
        displays.save(rows)
        self.assertEqual(displays.load(), rows)
        self.assertEqual(displays.running(), 2)
        for bad in ([row("2")], [row(), row("2")], [row(), row("2", "", "1-3"), row("3", "", "1-3")], [row(profile="/a.scryprofile")], [row(), row("2", "B", profile="a.scryprofile")], [row(), row("x", "B")], [row(rotation=45)], [row(rotation=True)], [row(port="../x")], [row(model="other")], [row(name="main", extra=1)], [row(str(i) if i > 1 else "main", str(i)) for i in range(1, 7)]):
            with self.subTest(str(bad)[:80]), self.assertRaises(ValueError):
                displays.check(bad)
        displays.path().write_text("{")
        self.assertEqual(displays.load(), [])

    def test_never_the_wrong_panel(self):
        a, b = found("1-3", "A1"), found("1-4", "B2")
        self.assertEqual(displays.locate(row(), [b, a]).port, "1-3")
        self.assertEqual(displays.locate(row(), [found("3-1.2", "A1"), b]).port, "3-1.2", "Followed to another socket")
        for panels in ([], [b], [found("1-3", "B2")], [found("1-3")], [found("7-1", "A1"), found("7-2", "A1")]):
            with self.assertRaises(displays.Missing):
                displays.locate(row(), panels)
        self.assertEqual(displays.locate(row(), [found("1-3", "A1"), found("7-2", "A1")]).port, "1-3")
        self.assertEqual(displays.locate(row(serial=""), [found("1-3"), found("1-4")]).port, "1-3")
        with self.assertRaises(displays.Missing):
            displays.locate(row(serial=""), [found("1-3", "B2")])

    def test_services(self):
        rows = [row(), row("2", "B2", "1-4")]
        with patch.object(onboard, "control") as control, patch.object(onboard, "available", return_value=True):
            calls = lambda: [c.args for c in control.call_args_list]
            displays.save(rows)
            displays.apply()
            text = displays.unit().read_text()
            self.assertIn('launch.py" run --display %i --usb\n', text)
            self.assertIn("RestrictAddressFamilies=AF_UNIX\n", text)
            self.assertEqual(calls(), [("daemon-reload",), ("try-restart", "scry88.service"), ("enable", "scry88-display@2.service"), ("restart", "scry88-display@2.service")])
            control.reset_mock()
            displays.apply(rows)
            self.assertEqual(calls(), [("enable", "scry88-display@2.service")], "What did not change keeps running")
            control.reset_mock()
            displays.save([])
            displays.apply(rows)
            self.assertEqual(calls(), [("disable", "--now", "scry88-display@2.service"), ("daemon-reload",), ("try-restart", "scry88.service")])
            self.assertFalse(displays.unit().exists())

    def test_shared_work(self):
        self.addCleanup(resources.use, "balanced")
        rates = {}
        for n in (1, 2, 3, 4):
            for name in resources.MODES:
                resources.use(name, n)
                rates[name, n] = resources.mode.fps
                self.assertLessEqual(n * resources.mode.fps, 32 if name == "eco" and n > 3 else 24)
        self.assertEqual((rates["balanced", 1], rates["balanced", 2], rates["performance", 2]), (12, 12, 12))

    def test_one_graphics_query_for_all(self):
        tool = self.root / "smi"
        tool.write_text(f"#!/bin/sh\necho x >> {self.root}/count\nsleep 0.2\necho '0, Card, 5, 40, 1, 2, 3, 4'\n")
        tool.chmod(0o755)
        out = []
        with patch.object(sensors, "NVIDIA", tool), patch.object(sensors, "SHARED", self.root / "gpu.json"):
            threads = [threading.Thread(target=lambda: out.append(sensors.nvidia())) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(out, [[["0", "Card", "5", "40", "1", "2", "3", "4"]]] * 4)
            self.assertEqual((self.root / "count").read_text().count("x"), 1)
            (self.root / "gpu.json").write_text('{"when": 1e30, "rows": [5]}')
            self.assertEqual(len(sensors.nvidia()), 1)


class Two(Base):
    """Two programs, two made-up panels."""

    def plug(self, **ports):
        new = self.root / "bus.new"
        new.write_text(json.dumps({k.replace("_", "-"): v for k, v in ports.items()}))
        new.replace(self.root / "bus.json")

    def start(self, *args):
        child = subprocess.Popen(
            [sys.executable, "-m", "tests.fake_bus", "run", *args, "--usb", "--independent-power"], cwd=ROOT,
            env=os.environ | {"FAKE_BUS": str(self.root), "INVOCATION_ID": "x"}, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def log(self, serial):
        try:
            return [line.split() for line in (self.root / f"{serial}.log").read_text().splitlines()]
        except OSError:
            return []

    def until(self, fn, words, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if result := fn():
                return result
            time.sleep(0.05)
        self.fail(words)

    def colors(self, serial, since=0):
        names = {}
        for r in self.log(serial):
            if r[1] == "frame" and float(r[0]) > since:
                names[tuple(int(v) > 128 for v in r[2:])] = 1
        return set(names) - {(False, False, False)}

    def test_two_panels(self):
        text = dict(source="time", label="", accent="#ffffff", x=700, y=100, width=400, height=200, opacity=1, background_opacity=0, style={"kind": "value"})
        self.schedule(onboard.dashboard(), RED, [text])
        other = self.schedule(self.root / "other/b.scryprofile", BLUE, [text | {"source": "uptime"}])
        self.plug(**{"1_3": "A1", "1_4": "B2"})
        displays.save([row(), row("2", "B2", "1-4", profile=str(other), private=False)])
        first, second = self.start(str(onboard.dashboard())), self.start("--display", "2")
        red, blue = {(True, False, False)}, {(False, False, True)}
        self.until(lambda: self.colors("A1") == red and self.colors("B2") == blue, "Both panels show their own dashboard")
        self.until(lambda: (service.report(first.pid) or {}).get("state") == "showing" and (service.report(second.pid) or {}).get("state") == "showing", "Both report")

        # Brightness and preview reach one display only.
        service.send(second.pid, "33")
        self.until(lambda: [r for r in self.log("B2") if r[1:] == ["level", "33"]], "Brightness")
        theme.write(service.draft(), dict(version=1, rotation=90, background=GREEN, widgets=[]))
        service.send(second.pid, "preview 15")
        self.until(lambda: (False, True, False) in self.colors("B2"), "Preview")
        self.assertFalse([r for r in self.log("A1") if r[1:] == ["level", "33"]])

        # Unplug one. The other keeps going and never receives the wrong picture.
        self.plug(**{"1_4": "B2"})
        self.until(lambda: service.report(first.pid)["state"] == "retrying", "Notices the unplugged panel", 20)
        gone = time.monotonic()
        self.assertEqual(service.report(second.pid)["state"], "showing")
        # Both come back with their sockets exchanged.
        self.plug(**{"1_3": "B2", "1_4": "A1"})
        self.until(lambda: self.colors("A1", gone) and self.colors("B2", gone), "Both return", 25)
        self.assertEqual(self.colors("A1", gone), red)
        self.assertLessEqual(self.colors("B2"), blue | {(False, True, False)})
        self.assertEqual([r[2] for r in self.log("A1") if r[1] == "start"], ["1-3", "1-4"])
        self.assertEqual([r[2] for r in self.log("B2") if r[1] == "start"], ["1-4", "1-3"])

        second.send_signal(signal.SIGTERM)
        self.assertEqual(second.wait(10), 130)
        self.assertIsNone(first.poll(), "Ending one leaves the other alone")

    def test_mirrored_turned_and_private(self):
        secret = dict(source="text", label="SECRET", accent="#ffffff", x=0, y=0, width=1920, height=480, opacity=1, background_opacity=1, private=True, style={"kind": "text", "fill": GREEN, "end": GREEN})
        self.schedule(onboard.dashboard(), RED, [secret])
        self.plug(**{"1_3": "A1", "1_4": "B2"})
        privacy.change(show="widgets")
        displays.save([row(), row("2", "B2", "1-4", rotation=0, private=True)])
        first, second = self.start(str(onboard.dashboard())), self.start("--display", "2")
        self.until(lambda: (service.report(first.pid) or {}).get("state") == "showing" and (service.report(second.pid) or {}).get("state") == "showing", "Both show")
        self.assertEqual((service.report(first.pid)["private"], service.report(second.pid)["private"]), ("", "chosen"))
        self.assertNotIn((False, True, False), self.colors("B2"))

    def test_a_display_that_is_not_set_up(self):
        self.plug(**{"1_3": "A1"})
        child = self.start("--display", "3")
        self.assertEqual(child.wait(15), 0)
        self.assertEqual(self.log("A1"), [])


class Models(Base):
    def test_a_second_model_runs_the_same_dashboard(self):
        doc = theme.read(ROOT / "examples/styled-16.yaml")
        theme.write(self.root / "a.yaml", doc)
        theme.write_yaml(self.root / "a.scryprofile", dict(version=1, pages=[dict(layout="a.yaml", seconds=60)]))
        (self.root / "out").mkdir()
        subprocess.run([sys.executable, "-I", str(devices.LAUNCH), "run", str(self.root / "a.scryprofile"), "--simulate", str(self.root / "out"), "--frames", "2"], check=True, timeout=30, capture_output=True)
        with Image.open(self.root / "out/display.png") as im:
            self.assertEqual(im.size, (320, 480))
            self.assertGreater(len(im.convert("RGB").getcolors(1 << 20)), 50)

    def test_pictures(self):
        small = adapters.simulated(self.root)
        im = Image.new("RGB", (480, 1920), "#ff8040")
        data = small.encode(im, 0)
        self.assertEqual(len(data), 320 * 480 * 2)
        with small.open(None) as panel:
            panel.frame(data)
            with self.assertRaises(ValueError):
                panel.frame(b"x")
        with Image.open(self.root / "display.png") as out:
            self.assertEqual((out.getpixel((160, 240)), out.getpixel((0, 0))), ((248, 128, 64), (0, 0, 0)))
        with self.assertRaises(ValueError):
            adapters.simulated(self.root / "none").open(None).__enter__()

    def test_limits_are_explained(self):
        self.assertEqual(adapters.ADAPTERS["lianli88"].limits(), {})
        self.assertIn("no adjustable light", adapters.simulated("").limits()["brightness"])

    def test_unknown_devices_are_left_alone(self):
        bus = self.root / "bus"
        for name, ids in (("1-1", ("1cbe", "a088")), ("1-2", ("1cbe", "a099")), ("1-3", ("dead", "beef"))):
            (bus / name).mkdir(parents=True)
            for file, text in zip(("idVendor", "idProduct", "busnum", "devnum"), (*ids, "1", "9")):
                (bus / name / file).write_text(text)
        self.assertEqual([p for p, *_ in devices.discover(bus)], ["1-1"])
        (bus / "1-1/serial").write_text("0000\n")
        self.assertEqual(adapters.serial("1-1", bus), "")
        (bus / "1-1/serial").write_text("AB12\n")
        self.assertEqual(adapters.serial("1-1", bus), "AB12")


class Window(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def test_setting_up_and_removing(self):
        self.schedule(onboard.dashboard(), RED)
        panels = [found("1-3"), found("1-4"), found("1-5", "C3")]
        with patch.object(adapters, "discover", side_effect=lambda: panels), patch.object(onboard, "control") as control, patch.object(onboard, "available", return_value=True), \
                patch.object(service, "active", return_value=None), patch.object(W.QMessageBox, "warning") as warned:
            box = screens.Displays()
            self.addCleanup(box.deleteLater)
            self.assertIn("main display", box.help.text())
            box.free.setCurrentIndex(1)
            box.add()
            self.assertFalse(displays.path().exists(), "One display needs no settings")
            self.assertIn("socket, USB 1-4", box.note.text())
            box.free.setCurrentIndex(1)
            box.add()
            self.assertEqual([(r["id"], r["port"], r["serial"]) for r in displays.load()], [("main", "1-4", ""), ("2", "1-5", "C3")])
            self.assertIn(("try-restart", "scry88.service"), [c.args for c in control.call_args_list])
            self.assertIn("anywhere", box.note.text())
            box.private.click()
            box.angle.setCurrentIndex(3)
            box.angle.activated.emit(3)
            self.assertEqual((displays.get("2")["private"], displays.get("2")["rotation"]), (True, 0))
            control.side_effect = ValueError("no")
            box.on.click()
            self.assertTrue(displays.get("2")["enabled"], "Refused, so nothing changed")
            warned.assert_called_once()
            control.side_effect = None
            box.remove()
            self.assertEqual((displays.load(), box.rows, displays.path().exists()), ([], [], False))
        theme.validate(screens.card(row(rotation=0)))


if __name__ == "__main__":
    unittest.main()
