import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import connect, feeds, panels, privacy, render, sensors, styles, theme, ui
from scry88.qt import C, W

ROOT = Path(__file__).parent.parent


def data(**more):
    return dict(format="scry88-data", version=1, producer="demo", sent=time.time(), expires=30) | more


def widget(source, kind="auto", **more):
    return dict(source=source, label="", accent="#53ead6", x=0, y=0, width=400, height=200, opacity=1, background_opacity=0.9, style={"kind": kind}) | more


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "run").mkdir(mode=0o700)
        self.enterContext(patch.dict(os.environ, {f"XDG_{k}_HOME": str(self.root) for k in ("CONFIG", "STATE", "DATA")} | {"XDG_RUNTIME_DIR": str(self.root / "run")}))

    def put(self, content, name="demo"):
        path = feeds.folder() / (name + ".json")
        path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
        path.chmod(0o600)
        return path

    def sample(self, feed, *wanted):
        feed.next = 0
        return feed.sample(wanted)


class Format(Base):
    def test_accepts(self):
        good = data(name="Demo", values=[dict(id="fps", name="Frames", value=59.94, unit="fps"), dict(id="mood", value="Calm"), dict(id="lost", error="No cable")],
                    jobs=[dict(id="render", state="running", progress=12.5, detail="Scene 1", ends=time.time() + 60)])
        self.assertEqual(feeds.check(good, "demo"), good)

    def test_refuses(self):
        row, job = dict(id="a", value=1), dict(id="b", state="running")
        for bad in (
            None, [], "x", data(version=2), data(version=True), data(format="x"), data(producer="other"), data(extra=1), data(expires=1), data(expires=10**9), data(sent=float("nan")), data(sent="now"), data(name="a\nb"), data(name=""), data(error="x" * 201),
            data(values=[row] * 2), data(values=[dict(id=f"v{i}", value=1) for i in range(33)]), data(jobs=[dict(id=f"j{i}", state="done") for i in range(17)]), data(values={}), data(values=[5]),
            data(values=[dict(id="A", value=1)]), data(values=[dict(id="a/b", value=1)]), data(values=[dict(id="a")]), data(values=[row | {"error": "x"}]), data(values=[row | {"path": "/etc/passwd"}]), data(values=[dict(id="a", value=float("inf"))]), data(values=[dict(id="a", value=True)]), data(values=[dict(id="a", value=[1])]), data(values=[dict(id="a", value="x" * 81)]), data(values=[dict(id="a", value=1, unit="x" * 9)]),
            data(jobs=[job | {"state": "busy"}]), data(jobs=[job | {"state": []}]), data(jobs=[job | {"progress": 101}]), data(jobs=[job | {"progress": "5"}]), data(jobs=[job | {"command": "x"}]), data(jobs=[job | {"ends": -1}]), data(values=[row], jobs=[dict(id="a", state="done")]),
        ):
            with self.subTest(str(bad)[:90]), self.assertRaises(ValueError):
                feeds.check(bad, "demo")

    def test_files_that_are_not_read(self):
        path = self.put(data())
        feeds.read(path)
        path.chmod(0o666)
        with self.assertRaises(ValueError):
            feeds.read(path)
        path.unlink()
        path.symlink_to("/etc/passwd")
        with self.assertRaises(OSError):
            feeds.read(path)
        path.unlink()
        os.mkfifo(path, 0o600)
        start = time.monotonic()
        with self.assertRaises(ValueError):
            feeds.read(path)
        self.assertLess(time.monotonic() - start, 1, "Never waits for a pipe")
        path.unlink()
        for bad in (b"", b"{", b"\xff\xfe", b"[" * 60000, b" " * (feeds.LIMIT + 1)):
            with self.assertRaises(ValueError):
                feeds.read(self.put(bad))
        feeds.folder().parent.chmod(0o755)
        self.assertTrue(feeds.folder(), "Made by another program first")
        self.assertEqual(feeds.folder().parent.stat().st_mode & 0o777, 0o700)
        feeds.folder().chmod(0o755)
        with self.assertRaises(ValueError):
            feeds.folder()


class Reading(Base):
    def test_only_trusted_programs(self):
        self.put(data(values=[dict(id="fps", value=60, unit="fps")]))
        feed = feeds.Feed()
        self.assertEqual((self.sample(feed, "data.demo.fps", "jobs"), feed.names()), ({"jobs": ()}, {}))
        self.assertEqual(list(feeds.offered()), ["demo"])
        feeds.allow("demo", True)
        self.assertEqual(self.sample(feed, "data.demo.fps"), {"data.demo.fps": "60 fps"})
        self.assertEqual(feed.names(), {"data.demo.fps": "demo · fps"})
        feeds.allow("demo", False)
        self.assertEqual(self.sample(feed, "data.demo.fps"), {})
        with self.assertRaises(ValueError):
            feeds.allow("../x", True)

    def test_values_and_states(self):
        feeds.allow("demo", True)
        feed = feeds.Feed()
        self.put(data(values=[dict(id="load", value=41.6, unit="%"), dict(id="t", value=21.5, unit="°C"), dict(id="bad", error="x")], jobs=[dict(id="r", state="running", progress=33.4)]))
        self.assertEqual(
            self.sample(feed, "data.demo.load", "data.demo.t", "data.demo.bad", "data.demo.none", "data.demo.r.progress", "data.demo.r.state"),
            {"data.demo.load": 42, "data.demo.t": "21.5°C", "data.demo.bad": "Error", "data.demo.r.progress": 33, "data.demo.r.state": "Running"},
        )
        self.assertEqual(styles.number("data.demo.t", "21.5°C"), 21.5)
        self.put(data(sent=time.time() - 100, values=[dict(id="t", value=1)]))
        self.assertEqual(self.sample(feed, "data.demo.t"), {"data.demo.t": "No news"})
        self.put(data(sent=time.time() + 4000, values=[dict(id="t", value=1)]))
        self.assertEqual(self.sample(feed, "data.demo.t"), {"data.demo.t": "No news"}, "A clock far ahead cannot make data last")
        self.put(b"{broken")
        self.assertEqual(self.sample(feed, "data.demo.t"), {"data.demo.t": "Error"})
        self.put(data(values=[dict(id="t", value=2)]))
        self.assertEqual(self.sample(feed, "data.demo.t"), {"data.demo.t": "2"})
        (feeds.folder() / "demo.json").unlink()
        self.assertEqual(self.sample(feed, "data.demo.t"), {})

    def test_reads_once_a_second_and_only_changes(self):
        feeds.allow("demo", True)
        self.put(data(values=[dict(id="t", value=1)]))
        feed = feeds.Feed()
        with patch.object(feeds, "read", wraps=feeds.read) as read, patch.object(feeds, "allowed", wraps=feeds.allowed) as allowed:
            for _ in range(200):
                feed.sample(["data.demo.t"])
            self.assertEqual((read.call_count, allowed.call_count), (1, 1))
            self.sample(feed, "data.demo.t")
            self.assertEqual(read.call_count, 1, "Unchanged files are not read again")
            feed.sample(["cpu"])
            self.assertEqual(allowed.call_count, 2)

    def test_a_flood_of_files(self):
        for i in range(300):
            self.put(b"x" * 70000, f"p{i}")
        start = time.monotonic()
        self.assertLessEqual(len(feeds.offered()), 64)
        self.assertLess(time.monotonic() - start, 1)

    def test_drawing(self):
        feeds.allow("demo", True)
        self.put(data(jobs=[dict(id="a", name="Holiday film", state="running", progress=40, detail="Scene 4"), dict(id="b", state="failed", detail="Out of memory"), dict(id="c", state="done")]))
        feed = feeds.Feed()
        rows = self.sample(feed, "jobs")["jobs"]
        self.assertEqual([r[1] for r in rows], ["running", "failed", "done"])
        doc = {"version": 1, "rotation": 90, "background": "#000000", "widgets": [widget("jobs", "jobs"), widget("data.demo.a.progress", "bar", x=500), widget("data.demo.a.state", x=1000)]}
        theme.validate(doc)
        shown = render.render(doc, {"jobs": rows, "data.demo.a.progress": 40, "data.demo.a.state": "Running"})
        empty = render.render(doc, {"jobs": ()})
        self.assertNotEqual(shown.tobytes(), empty.tobytes())
        self.put(data(sent=0, jobs=[dict(id="a", state="running"), dict(id="c", state="done")]))
        self.assertEqual([r[1] for r in self.sample(feed, "jobs")["jobs"]], ["stale", "done"])

    def test_private_and_out_of_files(self):
        for source in ("jobs", "data.demo.t"):
            self.assertTrue(privacy.private(widget(source), True))
        self.assertIn("jobs", panels.KINDS)
        self.assertRegex("data.demo.t", feeds.PATTERN)
        self.assertNotRegex("data.demo.t.x.y", f"^(?:{feeds.PATTERN})$")


class Job(Base):
    def run_job(self, *args, pause="0"):
        return subprocess.run([sys.executable, str(ROOT / "examples/render_job.py"), *args], env=os.environ | {"PAUSE": pause}, capture_output=True, timeout=20)

    def states(self):
        feed = feeds.Feed()
        return self.sample(feed, "data.studio.render.state", "data.studio.render.progress", "jobs")

    def test_the_sample(self):
        feeds.allow("studio", True)
        self.assertEqual(self.run_job().returncode, 0)
        found = self.states()
        self.assertEqual((found["data.studio.render.state"], found["data.studio.render.progress"]), ("Done", 100))
        self.run_job("--fail")
        self.assertEqual(self.states()["jobs"], (("Holiday film", "failed", 45, "Out of memory"),))
        self.run_job("--cancel")
        self.assertEqual(self.states()["data.studio.render.state"], "Cancelled")
        self.assertEqual([p.name for p in feeds.folder().iterdir()], ["studio.json"])

    def test_a_stopped_job_goes_stale(self):
        feeds.allow("studio", True)
        job = subprocess.Popen([sys.executable, str(ROOT / "examples/render_job.py")], env=os.environ | {"PAUSE": "30"})
        self.addCleanup(job.wait)
        self.addCleanup(job.kill)
        for _ in range(100):
            if self.states().get("data.studio.render.state") == "Running":
                break
            time.sleep(0.05)
        job.kill()
        now = time.time()
        with patch.object(feeds.time, "time", return_value=now + 31):
            self.assertEqual(self.states()["data.studio.render.state"], "No news")
            self.assertEqual(self.states()["jobs"][0][1], "stale")

    def test_containers(self):
        tool = self.root / "bin"
        tool.mkdir()
        (tool / "docker").write_text("#!/bin/sh\nprintf 'Web App\\tUp 3 hours (healthy)\\ndb\\tUp 1 hour (unhealthy)\\nold\\tExited (0) 2 days ago\\n'\n")
        (tool / "docker").chmod(0o755)
        script = [sys.executable, str(ROOT / "examples/container_status.py")]
        subprocess.run(script, env=os.environ | {"PATH": f"{tool}:/usr/bin:/bin"}, check=True, timeout=20)
        feeds.allow("containers", True)
        feed = feeds.Feed()
        self.assertEqual(self.sample(feed, "data.containers.web-app", "data.containers.db", "data.containers.bad"),
                         {"data.containers.web-app": "Healthy", "data.containers.db": "Unhealthy", "data.containers.bad": "2"})
        (tool / "docker").write_text("#!/bin/sh\nexit 1\n")
        subprocess.run(script, env=os.environ | {"PATH": f"{tool}:/usr/bin:/bin"}, check=True, timeout=20)
        self.assertEqual(self.sample(feed, "data.containers.db"), {"data.containers.db": "Error"})


class Window(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        ui.apply(cls.app)

    def test_ticking(self):
        self.put(data(name="Demo program", values=[dict(id="t", value=1)]))
        self.put(b"{", "broken")
        box = connect.Data()
        self.addCleanup(box.deleteLater)
        self.assertIn("Cannot be read", box.programs.item(0).text())
        item = box.programs.item(1)
        self.assertEqual((item.text(), item.checkState()), ("demo  ·  Demo program · 1 entry", C.Qt.CheckState.Unchecked))
        item.setCheckState(C.Qt.CheckState.Checked)
        self.assertEqual(feeds.allowed(), {"demo"})
        self.assertIn("data.demo.t", sensors.Sensors().names)


if __name__ == "__main__":
    unittest.main()
