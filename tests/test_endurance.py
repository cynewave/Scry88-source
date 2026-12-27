import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import resume_check as check


class WakeTests(unittest.TestCase):
    def observe(self, *, restart=False, stalled=False, fail=False, reconnect=False):
        t = 0
        n = 0

        def tick(seconds):
            nonlocal t
            t += seconds

        def panel(port):
            nonlocal n
            n += 1
            if reconnect and n == 2:
                raise OSError("enumerating")
            return dict(
                pid=10,
                restarts=int(n > 1 and restart),
                address=6 if reconnect and n > 1 else 5,
                urbs=0 if stalled else n * 5,
            )

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(check, "panel", side_effect=panel),
            patch.object(check, "counter", side_effect=[0, 0, 1, 1, int(fail)]),
            patch.object(check, "sleep_clock", side_effect=[0, 30]),
            patch.object(check.time, "monotonic", side_effect=lambda: t),
            patch.object(check.time, "sleep", side_effect=tick),
        ):
            dest = Path(folder) / "wake.json"
            result = check.observe("1-2", dest, 200)
            report = json.loads(dest.read_text())
            self.assertEqual(result, int(report["status"] != "passed"))
            return report

    def test_resume(self):
        self.assertEqual(self.observe()["status"], "passed")

    def test_new_address(self):
        report = self.observe(reconnect=True)
        self.assertEqual(report["status"], "passed")
        self.assertIn("error", report["observations"][0])

    def test_restart(self):
        self.assertEqual(self.observe(restart=True)["status"], "review")

    def test_stalled_traffic(self):
        self.assertEqual(self.observe(stalled=True)["status"], "review")

    def test_failed_kernel_transition(self):
        self.assertEqual(self.observe(fail=True)["status"], "review")
