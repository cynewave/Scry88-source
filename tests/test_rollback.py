import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scry88 import runtime, trial

sys.path.insert(0, str(Path(__file__).parent))
import waits


class Rollback(unittest.TestCase):
    def setUp(self):
        # The real tool waits in its own thread, which patched sleep calls would also count.
        tool = patch("scry88.sensors.NVIDIA", Path("/none"))
        tool.start()
        self.addCleanup(tool.stop)

    def test_default_has_no_side_effects(self):
        with (
            patch.object(trial.subprocess, "run") as execute,
            patch.object(trial, "Sensors") as sensors,
        ):
            sensors.return_value.sample.return_value = {}
            self.assertEqual(trial.trial("examples/day.scryprofile", None, 30), 0)
            execute.assert_not_called()

    def test_service_guards(self):
        with (
            patch.object(trial, "preflight"),
            patch.object(trial.os, "geteuid", return_value=1000),
            patch.object(
                trial.devices, "discover", return_value=[("2-1", "/dummy", "busy")]
            ),
            patch.object(trial.os, "access", return_value=True),
            patch.object(
                trial, "serving", side_effect=[False, True, True, True, False]
            ),
            patch.object(trial.subprocess, "run") as execute,
        ):
            execute.return_value.returncode = 0
            self.assertEqual(trial.trial("a", "2-1", 10, True), 0)
            self.assertNotIn("scry88.service", " ".join(execute.call_args.args[0]))
            execute.return_value.returncode = 1
            self.assertEqual(trial.trial("a", "2-1", 10, True), 1)
            cmd = execute.call_args.args[0]
            self.assertIn(
                "--property=ExecStopPost=/usr/bin/systemctl --user start scry88.service",
                cmd,
            )
            self.assertIn("--property=RuntimeMaxSec=18", cmd)
            self.assertIn("--fail-fast", cmd)
            with self.assertRaisesRegex(RuntimeError, "did not come back"):
                trial.trial("a", "2-1", 10, True)

    def test_early_disconnect(self):
        panel = MagicMock()
        panel.__enter__.return_value = panel
        panel.frame.side_effect = OSError("unplugged")
        sleep, wait = waits.own()
        with (
            patch("scry88.lianli.Panel", return_value=panel),
            patch.object(runtime.time, "sleep", sleep),
        ):
            with self.assertRaisesRegex(RuntimeError, "Trial stopped"):
                runtime.run(
                    "examples/day.scryprofile", usb=True, fail_fast=True, frames=1
                )
            wait.assert_not_called()
            panel.__exit__.assert_called_once()
