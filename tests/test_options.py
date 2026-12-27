"""Every option offered for a widget changes its picture, and the pages show only what matters."""

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image

from scry88 import clocks, connect, designer, levels, manager, playing, privacy, render, sensors, showing, styles, theme, ui, units, wizard
from scry88.application import Workspace
from scry88.qt import C, W
from tests.test_interface import Base

NOW = datetime(2026, 12, 26, 14, 45)
CLIP = "c" * 32


VALUES = {
    "_clips": {CLIP: Image.effect_noise((200, 120), 90).convert("RGB")},
    "cpu": 63, "time": "14:45", "datetime": units.SPLIT.join(("14:45", "Sat 26 Dec")), "uptime": "3 h",
    "hw.x.0.temp1": "63°C",
    "_history": {"cpu": tuple((i * 37) % 90 for i in range(120))},
    "calendar": clocks.month(NOW), "cores": (10, 50, 90, 100) * 4,
    "top": (("program", 12.5, 2e9), ("b", 5.0, 5e6)),
    "jobs": (("job", "running", 50.0, "x"), ("c", "failed", None, "x")),
    "reminders": ((NOW + timedelta(hours=1), "tea", False), (NOW, "now", True)),
    "playing": {"": playing.Track(title="T", artist="A", album="B", status="Playing", position=60, length=200)},
    "levels": {"spectrum": (0, 5) * 12, "vu": (levels.STEPS, levels.STEPS // 2)},
    "terminal": dict(cols=40, rows=10, lines=[[(0, "hello", 5, "", "", 0)]] * 10, cursor=(1, 1)),
}
OTHER = dict(
    fit="contain", font="Serif", weight="regular", align="right", font_size=9, text_opacity=30,
    foreground="#ff0000", track="#ff00ff", history=20, stroke=2, minimum=-300, maximum=700,
    unit="zz", thresholds="1 #ff0011", warning=5, warning_color="#00ff00",
)
SHOWN = [("auto", "cpu"), ("value", "cpu"), ("value", "time"), ("value", "datetime"), ("value", "uptime"),
         ("value", "hw.x.0.temp1"), ("gauge", "cpu"), ("bar", "cpu"), ("graph", "cpu"), ("text", "text"),
         *((k, k) for k in styles.SPECIAL)]


class Options(Base):
    def picture(self, kind, source, **style):
        w = dict(source=source, label="Hi", x=0, y=0, width=460, height=300, accent="#53ead6",
                 opacity=1, background_opacity=0.8, style={"kind": kind, **style})
        if source in styles.MEDIA:
            w["clip"] = CLIP
        return w, render.tile(w, VALUES).tobytes()

    def test_offered_options_are_the_ones_that_matter(self):
        for kind, source in SHOWN:
            for meter in ("spectrum", "vu") if kind == "levels" else ("spectrum",):
                offered = styles.draws(source, kind, meter)
                for key, value in OTHER.items():
                    base = {"meter": meter} | ({"warning": 5} if key == "warning_color" else {})
                    before, after = (self.picture(kind, source, **s)[1] for s in (base, base | {key: value}))
                    with self.subTest(kind=kind, source=source, meter=meter, option=key):
                        # An automatic widget may turn into a bar with other readings.
                        if not (kind == "auto" and key in ("stroke", "track", "minimum", "maximum")):
                            self.assertEqual(before != after, key in offered)

    def editor(self):
        e = designer.Editor(theme.read("examples/landscape.yaml"))
        self.addCleanup(e.close)
        self.addCleanup(lambda: setattr(e, "original", e.snapshot()))
        return e

    def test_wizard_shows_only_those(self):
        dlg = wizard.Wizard(self.editor())
        self.addCleanup(dlg.reject)

        def pick(kind, source=None):
            if source:
                dlg.source.setCurrentIndex(dlg.source.findData(source))
            dlg.fields["kind"].setCurrentIndex(dlg.fields["kind"].findData(kind))

        pick("value", "time")
        self.assertFalse(dlg.tabs.isTabVisible(2), "A clock has no scale")
        self.assertFalse(dlg.data_form.isRowVisible(dlg.fields["stroke"]))
        self.assertFalse(dlg.typo_form.isRowVisible(dlg.colors["track"]))
        pick("photo")
        self.assertFalse(dlg.tabs.isTabVisible(3), "A photo has no text")
        self.assertEqual(dlg.data_form.labelForField(dlg.label).text(), "Name")
        pick("terminal")
        self.assertTrue(dlg.tabs.isTabVisible(3))
        self.assertFalse(dlg.typo_form.isRowVisible(dlg.fields["align"]))
        pick("graph", "cpu")
        self.assertTrue(dlg.tabs.isTabVisible(2) and dlg.data_form.isRowVisible(dlg.fields["history"]))
        # A scale that is wrong but no longer on screen cannot block the button.
        dlg.fields["minimum"].setValue(500)
        self.assertFalse(dlg.finish.isEnabled())
        pick("value", "time")
        self.assertTrue(dlg.finish.isEnabled(), dlg.note.text())
        self.assertNotIn("minimum", dlg.draft["style"])
        dlg.fields["minimum"].setValue(20)
        dlg.fields["maximum"].setValue(300)
        self.assertEqual(dlg.draft["style"]["maximum"], 300, "Kept for when it becomes a gauge")

    def test_reset_keeps_size_and_the_dashboards_look(self):
        e = self.editor()
        w = e.doc["widgets"][0]
        others = styles.matching(e.doc["widgets"][1:])
        dlg = wizard.Wizard(e, w)
        self.addCleanup(dlg.reject)
        size = dlg.draft["width"], dlg.draft["height"]
        dlg.fields["radius"].setValue(200)
        dlg.reset_widget()
        self.assertEqual((dlg.draft["width"], dlg.draft["height"]), size)
        self.assertEqual(dlg.draft["accent"], others[1])
        self.assertEqual(dlg.style["radius"], (styles.DEFAULTS | others[0])["radius"])

    def test_lock_condition_tells_what_the_panel_does(self):
        dlg = wizard.Wizard(self.editor())
        self.addCleanup(dlg.reject)
        dlg.way.setCurrentIndex(dlg.way.findData("locked"))
        self.assertIn("until the computer locks", dlg.when_words.text())
        for show, words in (("clock", "only the date"), ("off", "turns off"), ("widgets", "until the computer locks")):
            privacy.change(locked=True, lock_show=show)
            dlg.changed()
            self.assertIn(words, dlg.when_words.text())
        dlg.private.setChecked(True)
        dlg.changed()
        self.assertIn("Private widgets are hidden", dlg.when_words.text())

    def test_unshared_terminal_is_explained_in_the_designer_only(self):
        e = self.editor()
        e.cards["terminal"].click()
        tile = e.tiles[-1]
        with patch.object(tile, "placeholder", wraps=tile.placeholder) as drawn:
            e.view.grab()
            self.assertTrue(drawn.called)
            drawn.reset_mock()
            e.values["terminal"] = VALUES["terminal"]
            e.view.grab()
            drawn.assert_not_called()


class Pages(Base):
    def workspace(self):
        w = Workspace()
        self.addCleanup(w.manager.icon.hide)
        self.addCleanup(w.close)
        return w

    def test_schedule_days_and_undo(self):
        e = designer.Editor(theme.read("examples/landscape.yaml"))
        self.addCleanup(e.close)
        from scry88 import playback

        p = playback.Playback(e)
        plan = {
            "version": 1, "pages": [dict(layout=f"{n}.yaml", seconds=i + 5) for i, n in enumerate("abc")],
            "schedule": [dict(layout="n.yaml", days=["Mon", "Sun"], start="22:00", end="06:00")],
            "remap": {"cpu1": "cpu", "cpu2": "memory"}, "power": [dict(level=0, days=["Fri"], start="01:00", end="02:00")],
        }
        p.populate(plan, None)
        self.assertEqual(p.collect(), plan)
        days = p.tables[1].cellWidget(0, 1)
        days.buttons["Mon"].click()
        days.buttons["Sun"].click()
        self.assertEqual(days.value(), ["Sun"], "One day must stay")
        days.buttons["Mon"].click()
        self.assertEqual(p.collect(), plan)
        for i, r in ((0, 1), (1, 0), (2, 0), (3, 0), (0, 0)):
            p.tables[i].selectRow(r)
            p.remove(p.tables[i])
        self.assertNotEqual(p.collect(), plan)
        while p.undo_button.isEnabled():
            p.undo()
        got = p.collect()
        self.assertEqual(got, plan)
        self.assertEqual(list(got["remap"]), ["cpu1", "cpu2"], "In the same order")

    def test_condition_days(self):
        form = W.QFormLayout(holder := W.QWidget())
        heard = []
        fields = showing.Fields(form, {}, lambda: heard.append(1))
        fields.fill(dict(when="between", start="01:00", end="02:00", days=["Tue"]))
        heard.clear()
        fields.days.buttons["Wed"].click()
        self.assertEqual((fields.read()["days"], heard), (["Tue", "Wed"], [1]))
        holder.deleteLater()

    def test_brightness_follows_the_panel(self):
        m = manager.Manager()
        self.addCleanup(m.icon.hide)
        report = dict(page="a.yaml", level=30, reason="", scheduled=False, problem="", safe=False, stale=False, sleeping="")
        with patch.object(m, "attached", return_value=True), patch.object(m, "report", lambda: report), \
                patch.object(manager, "describe", return_value=("", "", "x")), patch.object(m, "show_alerts"):
            m.show_report()
            self.assertEqual((m.level.value(), m.slider.value()), (30, 30))
            m.level.setValue(55)
            m.show_report()
            self.assertEqual(m.level.value(), 55, "Not overwritten before Set")
            report["level"] = 0
            m.show_report()
            self.assertEqual(m.level.value(), 55, "Turn screen on needs a level")

    def test_minimized_window_stops_the_preview(self):
        w = self.workspace()
        w.show()
        w.design()
        self.app.processEvents()
        with patch.object(w, "preview") as preview:
            w.setWindowState(C.Qt.WindowState.WindowMinimized)
            self.app.processEvents()
            preview.assert_called_with(False)
            w.setWindowState(C.Qt.WindowState.WindowNoState)
            self.app.processEvents()
            preview.assert_called_with(True)


class Graphics(Base):
    ROW = ["0", "Card", "10", "40", "1", "10", "20", "30"]

    def test_nvidia_is_asked_only_when_something_shows_it(self):
        with patch.object(sensors, "nvidia", return_value=[self.ROW]) as query, patch.object(sensors, "asleep", return_value=False):
            s = sensors.Sensors(graphics=False)
            s.prepare({"cpu", "time"})
            s.sample({"cpu"})
            s.discover()
            query.assert_not_called()
            s.prepare({"gpu0.load"})
            self.assertIn("gpu0.load", s.names)
            self.assertEqual(query.call_count, 1)

    def test_a_sleeping_card_is_left_asleep(self):
        with patch.object(sensors, "nvidia", return_value=[self.ROW]) as query, patch.object(sensors, "asleep", return_value=True) as asleep:
            s = sensors.Sensors()
            self.assertEqual(query.call_count, 1, "Once, for its name")
            s.next_gpu = 0
            s.sample({"gpu0.load"})
            self.assertEqual(query.call_count, 1)
            asleep.return_value = False
            s.sample({"gpu0.load"})
            self.assertEqual(query.call_count, 2)

    def test_sleep_state(self):
        with patch.object(sensors, "PCI", self.root):
            self.assertFalse(sensors.asleep())
            for name, state in (("0000:01:00.0", "suspended"), ("0000:02:00.0", "active")):
                (self.root / name / "power").mkdir(parents=True)
                (self.root / name / "power/runtime_status").write_text(state + "\n")
                self.assertEqual(sensors.asleep(), state == "suspended")


def light(color):
    parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(k * (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4) for k, v in zip((0.2126, 0.7152, 0.0722), parts))


class Reach(unittest.TestCase):
    """Things to click are large and clear enough."""

    def setUp(self):
        self.app = W.QApplication.instance() or W.QApplication([])

    def test_edges(self):
        for back in (ui.FIELD, ui.PANEL, ui.BACK):
            self.assertGreaterEqual((light(ui.EDGE) + 0.05) / (light(back) + 0.05), 3)

    def test_heights(self):
        sheet, colors = self.app.styleSheet(), self.app.palette()
        self.addCleanup(lambda: (self.app.setStyleSheet(sheet), self.app.setPalette(colors)))
        ui.apply(self.app)
        for widget in (W.QCheckBox("Words"), W.QSlider(C.Qt.Orientation.Horizontal)):
            widget.ensurePolished()
            self.assertGreaterEqual(widget.sizeHint().height(), 24)

    def test_weather_needs_a_place(self):
        box = connect.Source(None)
        self.addCleanup(box.reject)
        box.kind.setCurrentIndex(box.kind.findData("weather"))
        self.assertFalse(box.go.isEnabled() or box.test_button.isEnabled())
        box.lon.setValue(-0.1)
        self.assertTrue(box.go.isEnabled() and box.test_button.isEnabled())
