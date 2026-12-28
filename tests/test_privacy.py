import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageChops, ImageFilter

from scry88 import clips, context, lianli, media, privacy, render, runtime, service, theme

MARK = "#ff00ff"


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        keys = ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME")
        env = patch.dict(os.environ, {k: folder.name for k in keys})
        env.start()
        self.addCleanup(env.stop)
        tool = patch("scry88.sensors.NVIDIA", self.root / "none")
        tool.start()
        self.addCleanup(tool.stop)


def widget(source, x=20, y=20, **more):
    return dict(source=source, label="", x=x, y=y, width=300, height=300, accent="#53ead6",
                opacity=1, background_opacity=0) | more


class Settings(Base):
    def test_choices(self):
        self.assertEqual(privacy.load(), privacy.DEFAULTS)
        privacy.change(locked=True, dim=dict(minutes=5, level=20))
        self.assertTrue(privacy.load()["locked"])
        self.assertEqual(privacy.path().stat().st_mode & 0o077, 0)
        for bad in (dict(show="all"), dict(lock_show="all"), dict(backdrop=1), dict(terminal="yes"), dict(awake=1), dict(ceiling=0), dict(ceiling=True), dict(now=1), dict(dim={}),
                    dict(dim=dict(minutes=0, level=5)), dict(command="x")):
            with self.assertRaises((ValueError, TypeError), msg=str(bad)):
                privacy.change(**bad)
        self.assertTrue(privacy.load()["locked"])

    def test_damaged_file_hides(self):
        privacy.path().parent.mkdir(parents=True, exist_ok=True)
        for text in ("", "{", "[]", '{"now": false}', "[" * 5000, json.dumps(privacy.DEFAULTS | {"now": 0})):
            privacy.path().write_text(text)
            self.assertEqual(privacy.load(), privacy.STRICT)
            self.assertEqual(privacy.Keeper().state(), "chosen")

    def test_lock_choice_and_older_files(self):
        old = {k: v for k, v in privacy.DEFAULTS.items() if k not in ("lock_show", "backdrop", "terminal", "awake")}
        privacy.path().parent.mkdir(parents=True, exist_ok=True)
        privacy.path().write_text(json.dumps(old | {"locked": True, "show": "clock"}))
        self.assertEqual(privacy.load()["lock_show"], "clock", "As it was before")
        privacy.change(show="widgets")
        self.assertEqual(privacy.load()["lock_show"], "clock")
        privacy.change(lock_show="widgets")
        self.assertEqual(set(json.loads(privacy.path().read_text())), set(old), "Older versions can read it")

    def test_the_stricter_choice_wins(self):
        watcher = MagicMock(ready=True)
        watcher.begin.return_value = watcher
        for now, locked, show, lock_show, expected in (
            (False, True, "widgets", "off", "off"), (False, True, "off", "widgets", "widgets"),
            (True, True, "clock", "off", "off"), (True, True, "off", "widgets", "off"),
            (True, False, "clock", "off", "clock"), (True, None, "widgets", "clock", "clock"),
        ):
            privacy.change(now=now, locked=True, show=show, lock_show=lock_show)
            watcher.state.return_value = locked
            reason, rules = privacy.Keeper(lambda: watcher).look()
            self.assertTrue(reason)
            self.assertEqual(rules["show"], expected)

    def test_lock_states(self):
        answers = [None]
        watcher = MagicMock()
        watcher.begin.return_value = watcher
        watcher.ready = True
        watcher.state.side_effect = lambda: answers[0]
        privacy.change(locked=True)
        k = privacy.Keeper(lambda: watcher)
        for answer, state in ((None, "unknown"), (True, "locked"), (False, ""), (None, "unknown")):
            answers[0] = answer
            self.assertEqual(k.state(), state)
        privacy.change(locked=False)
        k.poll(10)
        self.assertEqual(k.state(), "")
        watcher.end.assert_called_once()

    def test_brightness(self):
        k = privacy.Keeper()
        idle = MagicMock(read=lambda *_: away[0])
        away = [False]
        self.assertIsNone(k.level(None, idle, 0), "Nothing changes unless asked")
        self.assertEqual(k.level(80, idle, 0), 80)
        k.policy = privacy.DEFAULTS | dict(ceiling=60, dim=dict(minutes=5, level=20))
        self.assertEqual([k.level(n, idle, 0) for n in (None, 80, 30, 0)], [60, 60, 30, 0])
        away[0] = True
        self.assertEqual([k.level(n, idle, 0) for n in (None, 80, 10, 0)], [20, 20, 10, 0])
        away[0] = None
        self.assertEqual(k.level(80, idle, 0), 60)


class Views(Base):
    def test_clock_fills_and_is_centered_in_each_orientation(self):
        for rotation in (0, 90, 180, 270):
            doc = privacy.layout(rotation)
            for time in ("12:58 PM", "9:05 AM", "09:41"):
                with self.subTest(rotation=rotation, time=time):
                    whole = render.render(doc, dict(time=time, date="Wed 30 Sep")).convert("L").point(lambda n: 255 * (n > 130))
                    alone = render.render(doc, dict(time=time, date="")).convert("L").point(lambda n: 255 * (n > 130))
                    width, height = whole.size
                    for left, top, right, bottom in (whole.getbbox(), alone.getbbox()):
                        self.assertLess(abs(left + right - width), 8)
                        self.assertLess(abs(top + bottom - height), 24)
                        self.assertGreater(right - left, width * 0.4)
                    # The date is a line of its own above the time.
                    rows = [whole.crop((0, y, width, y + 1)).getbbox() is not None for y in range(height)]
                    top = rows.index(True)
                    gap = rows.index(False, top)
                    self.assertTrue(any(rows[gap:]))
                    self.assertLess(gap - top, sum(rows[gap:]))

    def wall(self):
        """A dashboard with a bright red picture as its wallpaper."""
        file = self.root / "wall.yaml"
        doc = dict(version=1, rotation=90, background="#000000", widgets=[widget("cpu")])
        theme.write(file, doc)
        Image.new("RGB", (1920, 480), "#ff2020").save(self.root / "wall.png")
        media.save_binding(file, self.root / "wall.png", media.Crop())
        return file, doc

    def test_wallpaper_behind_the_clock_only_when_chosen(self):
        file, doc = self.wall()
        sensors = MagicMock(names={}, sample=lambda wanted: dict(time="12:58 PM", date="Wed 30 Sep"))
        watch = MagicMock(ready=True)
        watch.begin.return_value = watch
        for backdrop, answer, red in ((True, True, True), (False, True, False), (True, None, False)):
            with self.subTest(backdrop=backdrop, answer=answer):
                privacy.change(locked=True, lock_show="clock", backdrop=backdrop)
                watch.state.return_value = answer
                _, rules = privacy.Keeper(lambda: watch).look()
                page = runtime.Page(file, privacy.view(doc, rules), wallpaper=privacy.wallpaper(rules))
                image = page.frame(sensors, 0).convert("RGB")
                page.close()
                r, g, b = image.getpixel((8, 8))
                self.assertEqual(r > 120 and g < 60, red)
                self.assertEqual({w["source"] for w in page.doc["widgets"]}, {"datetime"})

    def test_clock_is_readable_on_a_white_wallpaper(self):
        clock = privacy.layout(90)["widgets"][0]
        clock.over = True
        layer = render.tile(clock, dict(time="12:58 PM", date="Wed 30 Sep"))
        image = Image.new("RGBA", layer.size, "white")
        image.alpha_composite(layer)
        shades = image.convert("L")
        text = layer.convert("L").point(lambda n: 255 * (n > 170))
        near = ImageChops.subtract(text.filter(ImageFilter.MaxFilter(9)), text.filter(ImageFilter.MaxFilter(5)))
        mean = lambda m: sum(i * n for i, n in enumerate(shades.histogram(m))) / sum(shades.histogram(m))
        self.assertGreater(mean(text), 2 * mean(near))

    def test_clock_without_a_reading_or_in_joined_script(self):
        for time, day in (("—", ""), ("23:59", "الأربعاء 30 سبتمبر")):
            self.assertEqual(render.render(privacy.layout(90), dict(time=time, date=day)).size, (1920, 480))

    def test_widget_lock_rules(self):
        privacy.change(locked=True, lock_show="rules")
        watch = MagicMock()
        watch.begin.return_value = watch
        keeper = privacy.Keeper(lambda: watch)
        self.addCleanup(keeper.close)
        watch.state.return_value = True
        reason, policy = keeper.look()
        self.assertEqual((reason, policy["show"]), ("locked", "rules"))
        doc = dict(rotation=90, widgets=[
            widget("terminal"), widget("photo", private=True),
            widget("video", visible=dict(when="locked", invert=True)),
            widget("datetime", visible=dict(when="locked")), widget("photo")])
        self.assertEqual(privacy.view(doc, policy)["widgets"], [widget("datetime"), widget("photo")])
        self.assertTrue(privacy.wallpaper(policy))
        self.assertEqual(privacy.view(dict(doc, widgets=doc["widgets"][:3]), policy)["widgets"], [])
        watch.state.return_value = None
        self.assertEqual(keeper.look()[1]["show"], "clock")
        watch.state.return_value = False
        self.assertEqual(keeper.state(), "")
        watch.state.return_value = True
        keeper.policy["now"] = True
        self.assertEqual(keeper.look()[1]["show"], "widgets")

    def test_terminal_while_locked_only_if_allowed(self):
        shell = widget("terminal", style={"kind": "terminal"}, x=6, y=1506, width=468, height=348)
        doc = dict(rotation=0, widgets=[
            shell, dict(shell, hidden=True), widget("cpu"), widget("photo", private=True)])
        watch = MagicMock(ready=True)
        watch.begin.return_value = watch
        privacy.change(locked=True, lock_show="rules", terminal=True)
        keeper = privacy.Keeper(lambda: watch)

        def seen():
            shown = privacy.view(doc, keeper.look()[1])["widgets"]
            return [w["source"] for w in shown if not w.get("hidden")]

        for show, others in (("rules", ["cpu"]), ("widgets", ["cpu"]), ("clock", ["datetime"])):
            keeper.policy.update(lock_show=show, now=False, terminal=True)
            for old in ({}, dict(private=True), dict(visible=dict(when="locked", invert=True))):
                doc["widgets"][0] = shell | old
                watch.state.return_value = True
                self.assertEqual(sorted(seen()), sorted(["terminal", *others]), (show, old))
                watch.state.return_value = None
                self.assertNotIn("terminal", seen(), "Never without a clear answer")
                watch.state.return_value = True
                keeper.policy["now"] = True
                self.assertNotIn("terminal", seen(), "Hiding by hand always wins")
                keeper.policy.update(now=False, terminal=False)
                self.assertNotIn("terminal", seen())
                keeper.policy["terminal"] = True
        for show, stays in (("rules", True), ("clock", True), ("widgets", True), ("off", False)):
            policy = privacy.DEFAULTS | dict(locked=True, lock_show=show, terminal=True)
            self.assertEqual(privacy.terminal_stays(policy), stays)
            self.assertFalse(privacy.terminal_stays(policy | dict(now=True)))

    def test_clock_and_terminal_never_overlap(self):
        policy = privacy.DEFAULTS | dict(show="clock", terminal=True)
        places = {
            0: [(6, 1506, 468, 348), (0, 0, 480, 1920), (0, 0, 480, 400), (0, 760, 480, 400), (0, 300, 480, 1500)],
            90: [(0, 0, 1920, 480), (1200, 0, 700, 480), (0, 0, 600, 480), (500, 10, 900, 400)],
        }
        for rotation, boxes in places.items():
            for x, y, width, height in boxes:
                shell = widget("terminal", style={"kind": "terminal"}, x=x, y=y, width=width, height=height, paper="a" * 32)
                clock, seen = privacy.view(self.doc(shell, rotation=rotation), policy)["widgets"]
                a, b, c, d = clock.area
                self.assertGreaterEqual(c if rotation else d, 360)
                apart = a + c <= seen["x"] or seen["x"] + seen["width"] <= a or b + d <= seen["y"] or seen["y"] + seen["height"] <= b
                self.assertTrue(apart, (clock.area, seen))
                self.assertNotIn("paper", seen)
                ink = render.tile(clock, {"datetime": 1766700000}).convert("L").point(lambda n: 255 * (n > 150)).getbbox()
                self.assertTrue(a <= ink[0] and b <= ink[1] and ink[2] <= a + c and ink[3] <= b + d, (ink, clock.area))
        kept = privacy.view(self.doc(widget("terminal", style={"kind": "terminal"}, x=6, y=1506, width=468, height=348), rotation=0), policy)
        self.assertEqual([kept["widgets"][1][k] for k in ("x", "y", "width", "height")], [6, 1506, 468, 348], "Stays where you put it")

    def test_terminal_with_every_optional_field_stays_beside_the_clock(self):
        shell = widget("terminal", style={"kind": "terminal"}, x=6, y=1506, width=468, height=348, uses={"accent": "main"},
                       group=2, linked=1, locked=True, lock_ratio=True)
        doc = dict(version=1, rotation=0, background="#000000", colors={"main": "#53ead6"}, widgets=[shell])
        theme.validate(doc)
        for show in ("clock", "widgets"):
            seen = privacy.view(doc, privacy.DEFAULTS | dict(show=show, terminal=True))
            self.assertEqual([w["source"] for w in seen["widgets"]], ["datetime", "terminal"])

    def doc(self, *widgets, rotation=90):
        doc = dict(version=1, rotation=rotation, background="#000000", widgets=list(widgets))
        theme.validate(doc)
        return doc

    def test_what_is_private(self):
        clip = dict(clip="a" * 32)
        rows = [
            (widget("cpu"), False, False),
            (widget("cpu", private=True), True, True),
            (widget("terminal", style={"kind": "terminal"}), True, True),
            (widget("terminal", style={"kind": "terminal"}, private=False), True, True),
            (widget("photo", style={"kind": "photo"}, **clip), True, False),
            (widget("video", style={"kind": "video"}, private=True, **clip), True, True),
        ]
        for w, strict, loose in rows:
            self.assertEqual((privacy.private(w, False), privacy.private(w, True)), (strict, loose), w)

    def test_views(self):
        doc = self.doc(widget("cpu"), widget("memory", x=400, private=True))
        shown = privacy.view(doc, privacy.DEFAULTS)
        self.assertEqual([w["source"] for w in shown["widgets"]], ["cpu"])
        self.assertEqual(len(doc["widgets"]), 2)
        for rotation in (0, 90, 180, 270):
            for d in (self.doc(rotation=rotation), self.doc(widget("cpu", private=True), rotation=rotation),
                      self.doc(widget("cpu", hidden=True), rotation=rotation)):
                shown = privacy.view(d, privacy.DEFAULTS)
                self.assertEqual(shown["rotation"], rotation)
                self.assertEqual([w["source"] for w in shown["widgets"]], ["datetime"], "Nothing else is left")
        self.assertFalse(privacy.wallpaper(privacy.DEFAULTS))
        self.assertTrue(privacy.wallpaper(privacy.DEFAULTS | {"media": True}))
        self.assertFalse(privacy.wallpaper(privacy.DEFAULTS | {"media": True, "show": "clock"}))

    def test_private_media_is_never_opened(self):
        doc = self.doc(widget("cpu"), widget("photo", x=400, style={"kind": "photo"}, clip="a" * 32))
        theme.write(self.root / "a.yaml", doc)
        with patch.object(clips, "player") as player, patch.object(media, "load_binding") as wall, \
                patch.object(clips, "load", side_effect=lambda f, d: {k: "/x" for k in clips.ids(d)}):
            page = runtime.Page(self.root / "a.yaml", privacy.view(doc, privacy.DEFAULTS), wallpaper=False)
            page.frame(MagicMock(sample=lambda wanted: {}), 0)
            player.assert_not_called()
            wall.assert_not_called()
            self.assertEqual(page.players.paths, {})

    def test_banner(self):
        self.assertIsNone(privacy.banner(None))
        self.assertIsNone(privacy.banner(("warning", "Bank app closed", "x", 0)))
        self.assertNotIn("Bank", " ".join(map(str, privacy.banner(("critical", "Bank app closed", "x", 3)))))


class Shifting(Base):
    def test_edges(self):
        size = (1920, 480)
        tight = widget("cpu", x=0, y=0, style={"padding": 0, "border": 0})
        self.assertEqual(privacy.room([tight], size)[:2], (0, 0))
        self.assertEqual(privacy.room([widget("cpu", x=1620, y=180, style={"padding": 0})], size)[2:], (0, 0))
        self.assertEqual(privacy.room([widget("cpu", x=0, y=0)], size), (4, 4, 4, 4), "Usual padding is enough")

    def test_text_is_never_cut(self):
        for rotation in (0, 90, 180, 270):
            size = (1920, 480) if rotation % 180 else (480, 1920)
            corners = [
                widget("text", x=x, y=y, label="WWWWW", style={"kind": "text", "padding": pad, "shadow": 0})
                for x in (0, size[0] - 300) for y in (0, size[1] - 300) for pad in (0, 16)
            ]
            for w in corners:
                doc = dict(version=1, rotation=rotation, background="#000000", widgets=[w])
                theme.validate(doc)
                picture = render.render(doc, {}).convert("RGB")
                ink = ImageChops.difference(picture, Image.new("RGB", size)).getbbox()
                total = sum(picture.convert("L").histogram()[64:])
                seen = set()
                for step in range(9):
                    by = privacy.offset([w], size, step * privacy.SHIFT_SECONDS)
                    seen.add(by)
                    self.assertTrue(0 <= ink[0] + by[0] and ink[2] + by[0] <= size[0], (rotation, w["x"], by))
                    self.assertTrue(0 <= ink[1] + by[1] and ink[3] + by[1] <= size[1])
                    out = privacy.moved(picture, by)
                    self.assertEqual(out.size, size)
                    self.assertGreaterEqual(sum(out.convert("L").histogram()[64:]), total)
                self.assertTrue(all(abs(n) <= privacy.SHIFT for by in seen for n in by))


class Playing(Base):
    """The real loop with a pretend panel, clock and lock. Every sent picture is kept."""

    def play(self, events, steps, rotation=90, show="widgets", plan=None, first=False, lock_show=None):
        doc = dict(version=1, rotation=rotation, background="#101010", widgets=[
            widget("cpu", accent="#00ff00"),
            widget("memory", y=0, x=0, private=True, background_opacity=1, style=dict(kind="value", fill=MARK, gradient="none", radius=0)),
        ])
        theme.write(self.root / "a.yaml", doc)
        path = self.root / "a.scryprofile"
        theme.write_yaml(path, dict(version=1, pages=[dict(layout="a.yaml", seconds=60)], brightness=70) | (plan or {}))
        privacy.change(locked=True, show=show, lock_show=lock_show)
        clock, state = [100.0], dict(lock=first, blank=False, broken=False)
        sent, told = [], []
        self.events = state
        watcher = MagicMock(ready=True)
        watcher.begin.return_value = watcher
        watcher.state.side_effect = lambda: state["lock"]

        def picture(image, angle):
            size = image.size
            found = image.resize((size[0] // 4, size[1] // 4), Image.Resampling.NEAREST)
            sent.append((clock[0] - 100, any(c == (255, 0, 255) for _, c in found.getcolors(1 << 20)), dict(state)))
            return b"x"

        def sleep(seconds):
            clock[0] += 1
            event = events.get(clock[0] - 100)
            if callable(event):
                event()
            elif event:
                state.update(event)

        def frame(data):
            if state["broken"]:
                state["broken"] = False
                raise OSError("unplugged")

        class Channel:
            override, reload, request, measure, dismiss, show, preview = None, False, "", False, False, None, None

            def poll(self):
                pass

            def status(self, record):
                told.append((clock[0] - 100, service.check(dict(record))))

            beat = poll

        panel = MagicMock(port="1", serial="x")
        panel.__enter__.return_value = panel
        panel.frame.side_effect = frame
        sensors = MagicMock(names={}, sample=lambda wanted: {k: clock[0] % 90 for k in wanted})
        power = MagicMock(resumed=False, sleeping=False, poll=lambda: state["blank"])
        real = privacy.Keeper
        with patch.object(lianli, "Panel", return_value=panel), patch.object(lianli, "jpeg", picture), \
                patch.object(runtime.render, "Sensors", return_value=sensors), \
                patch.object(runtime.time, "sleep", sleep), patch.object(runtime.time, "monotonic", lambda: clock[0]), \
                patch.object(context.Inputs, "need"), \
                patch.object(privacy, "Keeper", lambda: real(lambda: watcher)):
            runtime.run(path, usb=True, frames=steps, controls=Channel(), power=power)
        return sent, told, panel

    def check(self, sent):
        for when, marked, state in sent:
            if state["lock"] is not False or state["blank"]:
                self.assertFalse(marked, f"Private content was sent at {when}")

    def test_locked_unknown_and_back(self):
        for rotation in (0, 90, 180, 270):
            for show in privacy.SHOW:
                with self.subTest(rotation=rotation, show=show):
                    sent, told, _ = self.play({5: dict(lock=True), 10: dict(lock=None), 15: dict(lock=False)}, 20, rotation, show)
                    self.check(sent)
                    self.assertTrue(any(m for t, m, s in sent if t < 5))
                    self.assertTrue(any(m for t, m, s in sent if t >= 15))
                    self.assertEqual([r["private"] for i, (_, r) in enumerate(told) if not i or r["private"] != told[i - 1][1]["private"]],
                                     ["", "locked", "unknown", ""])
                    self.assertEqual({r["state"] for _, r in told if r["private"]}, {"sleeping" if show == "off" else "showing"})

    def test_off_only_while_locked(self):
        sent, told, _ = self.play({5: dict(lock=True), 10: dict(lock=False)}, 15, lock_show="off")
        self.check(sent)
        self.assertEqual({r["state"] for t, r in told if 5 <= t < 10}, {"sleeping"})
        self.assertEqual({r["state"] for t, r in told if t >= 10}, {"showing"})
        self.assertTrue(sent[-1][1])

    def test_unknown_at_start(self):
        sent, told, _ = self.play({4: dict(lock=False)}, 8, first=None)
        self.check(sent)
        self.assertFalse(sent[0][1])
        self.assertTrue(sent[-1][1])

    def test_lock_while_dark_then_wake(self):
        sent, told, _ = self.play({3: dict(blank=True), 5: dict(lock=True), 8: dict(blank=False), 12: dict(lock=False)}, 16)
        self.check(sent)
        first = next(m for t, m, s in sent if t >= 8)
        self.assertFalse(first, "The first picture after waking")

    def test_unplugged_while_locked(self):
        sent, told, panel = self.play({3: dict(lock=True), 5: dict(broken=True), 20: dict(lock=False)}, 24)
        self.check(sent)
        self.assertIn("retrying", {r["state"] for _, r in told})

    def test_lock_as_the_dashboard_changes(self):
        theme.write(self.root / "b.yaml", dict(version=1, rotation=0, background="#101010", widgets=[
            widget("memory", private=True, background_opacity=1, style=dict(kind="value", fill=MARK, gradient="none", radius=0))]))
        pages = [dict(layout="a.yaml", seconds=2), dict(layout="b.yaml", seconds=2)]
        for moment in range(3, 8):
            with self.subTest(moment=moment):
                sent, told, _ = self.play({moment: dict(lock=True)}, 12, plan=dict(pages=pages))
                self.check(sent)

    def test_a_blank_picture_comes_first(self):
        sent, _, panel = self.play({5: dict(lock=True)}, 7)
        self.assertEqual(len([1 for t, m, s in sent if t == 5]), 2)

    def test_stricter_rules_while_hidden_also_blank_first(self):
        sent, _, _ = self.play({3: dict(lock=True), 8: lambda: privacy.change(lock_show="clock")}, 12)
        self.assertEqual(max(sum(t == when for t, *_ in sent) for when in (8, 9)), 2)

    def test_locked_while_a_slow_page_opens(self):
        real, began = runtime.Page, []
        done = threading.Event()
        self.addCleanup(done.set)

        def slow(file, doc, **more):
            if not began:
                began.append(1)
                self.events["lock"] = True
                done.wait(5)
            return real(file, doc, **more)

        for when in ("opening", "reading"):
            with self.subTest(when=when):
                began.clear()
                page = slow if when == "opening" else real
                frame = real.frame

                def reading(page, sensors, now, again=False):
                    if when == "reading" and not began:
                        began.append(1)
                        self.events["lock"] = True
                    return frame(page, sensors, now, again)

                begun = time.perf_counter()
                with patch.object(runtime, "Page", page), patch.object(real, "frame", reading):
                    sent, _, _ = self.play({}, 3)
                self.assertLess(time.perf_counter() - begun, 4, "Did not wait for the slow page")
                self.assertTrue(sent)
                self.assertFalse([1 for _, marked, _ in sent if marked])

    def test_chosen_by_hand(self):
        sent, told, _ = self.play({4: lambda: privacy.change(now=True), 9: lambda: privacy.change(now=False)}, 13)
        self.assertFalse([t for t, marked, _ in sent if marked and 4 <= t < 9])
        self.assertIn("chosen", [r["private"] for _, r in told])
        self.assertTrue(sent[-1][1])


if __name__ == "__main__":
    unittest.main()
