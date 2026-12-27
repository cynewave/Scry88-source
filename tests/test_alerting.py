"""The alert editor, the schedule list and the Panel page."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import alerting, alerts, designer, manager, playback, theme
from scry88.qt import W

NAMES = {
    "cpu": "CPU · usage", "memory": "Memory", "disk": "Storage", "time": "Time",
    "gpu0.temperature": "GPU 0 · TEMPERATURE", "net.eth0.rx": "eth0 · download",
}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        keys = ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME")
        env = patch.dict(os.environ, {k: folder.name for k in keys})
        env.start()
        self.addCleanup(env.stop)


class Editing(Base):
    def test_every_starter_is_usable(self):
        e = alerting.Editor(None, NAMES)
        for i, (title, rule) in enumerate(e.examples):
            e.fill(rule)
            if rule["when"] == "closed":
                self.assertFalse(e.done_button.isEnabled())
                e.app.setEditText("game")
            self.assertTrue(e.done_button.isEnabled(), (title, e.words.text()))
            alerts.validate([e.rule()])
            e.timeline.grab()
            self.assertIn("appears", e.timeline.accessibleDescription())
        self.assertEqual(e.source.findData("time"), -1)

    def test_rows_problems_and_words(self):
        e = alerting.Editor(None, NAMES, dict(alerting.BASE, name="Hot", source="gpu0.temperature", at=85.5, clear=80))
        self.assertEqual(e.rule()["at"], 85.5)
        self.assertEqual(e.words.text(), "Shows when: GPU 0 · TEMPERATURE is above 85.5°C for 10 seconds.")
        e.clear.setValue(90)
        self.assertIn("must not be higher", e.words.text())
        self.assertFalse(e.done_button.isEnabled())
        e.clear.setValue(70)
        e.name.setText(" ")
        self.assertEqual(e.words.text(), "Give this alert a name.")
        e.kind.setCurrentIndex(e.kind.findData("offline"))
        for field in (e.source, e.app, e.at, e.clear):
            self.assertFalse(e.form.isRowVisible(field))

    def test_unknown_sensor_is_kept(self):
        rule = dict(alerting.BASE, name="Old", source="gpu7.load", at=9, clear=8)
        self.assertEqual(alerting.Editor(None, NAMES, rule).rule(), rule)

    def test_schedule_keeps_alerts(self):
        doc = theme.read("examples/landscape.yaml")
        theme.write(self.root / "page.yaml", doc)
        editor = designer.Editor(doc)
        dlg = playback.Playback(editor)
        dlg.sensors = NAMES
        rule = dict(alerting.BASE, name="Lost", when="offline")
        hot = dict(alerting.BASE, name="Hot", source="gpu9.load", at=9, clear=8)
        plan = dict(version=1, pages=[dict(layout="page.yaml", seconds=9)], schedule=[], remap={}, alerts=[rule, hot])
        dlg.populate(plan, self.root / "a.scryprofile")
        self.assertEqual(dlg.check(), plan)
        self.assertIn("gpu9.load", dlg.message.text())
        self.assertEqual(dlg.collect(), dlg.saved)
        dlg.tables[4].selectRow(0)
        with patch.object(alerting.Editor, "exec", lambda e: e.name.setText("New name") or True):
            dlg.edit_alert()
        self.assertEqual(dlg.collect()["alerts"][0]["name"], "New name")
        self.assertNotEqual(dlg.collect(), dlg.saved)
        with patch.object(alerting.Editor, "exec", lambda e: True):
            for _ in range(14):
                dlg.add_alert()
            with self.assertRaisesRegex(ValueError, "full"):
                dlg.add_alert()
        dlg.tables[4].setRowCount(0)
        self.assertNotIn("alerts", dlg.collect(), "Older versions refuse files with this key")
        dlg.saved = dlg.collect()
        dlg.reject()
        editor.close()


class Panel(Base):
    def test_current_alerts_and_dismiss(self):
        w = manager.Manager()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.icon.hide)
        self.assertFalse(w.dismiss_button.isEnabled())
        report = dict(
            state="showing", page="a.yaml", detail="", problem="", scheduled=False, reloads=0, level=None,
            stale=False, alerts=[dict(name="<b>Hot</b>", level="warning", dismissed=False)],
        )
        with patch.object(w, "attached", return_value=True), patch.object(w, "report", return_value=report):
            w.show_alerts()
            self.assertEqual(w.alerts.text(), "<b>Hot</b>")
            self.assertTrue(w.dismiss_button.isEnabled())
            w.live = (1, "x", "1-1")
            with patch.object(manager.service, "send") as send:
                w.dismiss_button.click()
            send.assert_called_once_with(1, "dismiss")
            report["alerts"][0]["dismissed"] = True
            w.show_alerts()
            self.assertFalse(w.dismiss_button.isEnabled())
            w.live = None

    def test_history_window(self):
        file = alerts.history_file()
        rule = dict(alerting.BASE, name="Hot", source="cpu", at=9, clear=8)
        for event in ("began", "cleared", "began"):
            alerts.record(file, rule, event)
        h = alerting.History(None)
        self.assertEqual(h.list.count(), 2)
        self.assertIn("still on", h.list.item(0).text())
        self.assertIn("cleared by itself", h.list.item(1).text())
        h.forget()
        self.assertFalse(file.exists())
        self.assertEqual(h.list.item(0).text(), "No alerts yet.")


if __name__ == "__main__":
    unittest.main()
