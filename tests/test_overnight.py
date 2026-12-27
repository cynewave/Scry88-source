import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import overnight
from scry88 import manager


class OvernightTests(unittest.TestCase):
    def check_run(self, second, expected):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                overnight, "sample", side_effect=[(1, 0, 50000, 8, 60000000), second]
            ),
            patch.object(overnight.time, "monotonic", side_effect=[0, 0, 30]),
            patch.object(overnight.time, "sleep"),
        ):
            dest = Path(tmp) / "run"
            result = overnight.monitor(dest, "1-2", 30, 30)
            report = json.loads((dest / "status.json").read_text())
            self.assertEqual(report["status"], expected)
            self.assertEqual(result, int(expected != "passed"))

    def test_live(self):
        self.check_run((1, 0, 51000, 8, 61000000), "passed")

    def test_restarted(self):
        self.check_run((2, 1, 51000, 8, 61000000), "review")

    def test_growth(self):
        self.check_run((1, 0, 80000, 8, 90000000), "review")

    def test_disconnected(self):
        self.check_run(OSError("missing"), "review")

    def test_busy(self):
        with patch.object(
            manager.devices,
            "discover",
            return_value=[("1-2", "node", "Interface in use")],
        ):
            with self.assertRaises(ValueError):
                manager.Manager.check_free("1-2")
            manager.Manager.check_free("1-3")
            manager.Manager.check_free("")
