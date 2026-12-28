"""Headless single-panel playback. USB access is an explicit CLI decision."""

import functools
import io
import os
import signal
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageColor

from . import adapters, alerts, clips, context, displays, lights, media, orient, privacy, render, resources, safety, service, styles, theme
from . import sensors as sensing
from .profile import Playlist, layouts


def log(message):
    print(message, file=sys.stderr, flush=True)


def overlaps(a, b):
    return all(
        a[p] < b[p] + b[n] and b[p] < a[p] + a[n]
        for p, n in (("x", "width"), ("y", "height"))
    )


class Look(threading.Thread):
    """See whether missing files appeared or changed."""

    def __init__(self, files):
        super().__init__(daemon=True)
        self.files, self.found = files, False
        self.start()

    def run(self):
        self.found = any(clips.stamp(file) != before for file, before in self.files)


def veil_of(hidden, rules):
    """What decides how much may be shown while hidden."""
    return hidden and (hidden, rules["show"], rules["media"], rules["backdrop"], rules["terminal"])


class Page:
    """Draw a layout. Everything that cannot change between readings is painted once.

    Animated pages keep one flattened canvas. Each new frame restores and repaints
    only the clips and any widgets that overlap them."""

    def __init__(self, file, doc, audible=False, wallpaper=True, crop=None):
        self.size = theme.validate(doc)
        if "typeface" in doc:
            doc = dict(doc, widgets=[render.inherit(w, doc) for w in doc["widgets"]])
        self.doc = doc
        # Widgets with a condition stay out until their first answer.
        self.switches = {
            i: context.Switch(w["visible"], **context.WIDGET)
            for i, w in enumerate(doc["widgets"])
            if "visible" in w and not w.get("hidden")
            # Whether a terminal shows while locked is this computer's choice, not the dashboard's.
            and not (w["source"] == "terminal" and w["visible"]["when"] == "locked")
        }
        self.conditions = [s.condition for s in self.switches.values()]
        self.watched = {c["source"] for c in self.conditions if "source" in c}
        self.inputs = context.Inputs()
        self.off = frozenset(self.switches)
        self.pick()
        # Read with the dashboard's own sensors, but never shown by a widget.
        self.extra = set()
        self.layers = {}
        self.history = styles.History()
        self.last = self.charted = None
        self.governor = None
        # Set by the runtime if the panel may follow the computer's lights.
        self.lights = None
        self.values = {}
        self.source = None
        self.still = None
        # A wallpaper that failed: its file, how the file looked, and if it played before.
        self.lost = None
        self.look = None
        self.players = clips.Players(fit=True, audible=audible)
        self.base = self.shape = self.stamp = None
        self.held, self.shown = {}, None
        self.steps = []
        self.patches = []
        path, self.crop = media.load_binding(file) if wallpaper else (None, media.Crop())
        self.crop = crop or self.crop
        # Do not decode a wallpaper that cannot be seen.
        if path and doc.get("wallpaper_opacity", 1):
            try:
                self.source = media.Background(path, view=(self.size, self.crop))
                if not self.source.animated:
                    self.still = media.behind(self.source.frame, self.size, self.crop, doc)
                    self.close_wall()
            except (ValueError, OSError) as exc:
                self.close_wall()
                log(f"Wallpaper unavailable, using base color. {exc}")
                self.lost = path, clips.stamp(path), False

        self.players.paths = clips.load(file, doc)
        self.sync()

    @property
    def needs(self):
        """Every sensor this page may show, also in widgets that are away now."""
        found = {w["source"] for w in self.doc["widgets"] if not w.get("hidden")}
        return found - set(styles.MEDIA) | self.watched

    def pick(self):
        self.visible = [
            w
            for i, w in enumerate(self.doc["widgets"])
            if not w.get("hidden") and i not in self.off
        ]
        self.wanted = {w["source"] for w in self.visible} - set(styles.MEDIA)
        self.typing = "terminal" in self.wanted
        self.players_wanted = {w.get("player", "") for w in self.visible if w["source"] == "playing"}
        self.meters = {
            w["style"].get("meter", styles.DEFAULTS["meter"]) for w in self.visible if w["source"] == "levels"
        }

    def sync(self):
        """Run decoders only for widgets that are showing."""
        self.players.sync({**self.doc, "widgets": self.visible}, self.doc)

    def judge(self, values, now):
        """Update which widgets show. Return True if that changed."""
        off = frozenset(
            i
            for i, s in self.switches.items()
            if not s.feed(self.inputs.read(s.condition, values, now), now)
        )
        if off == self.off:
            return False
        self.off = off
        self.pick()
        self.sync()
        return True

    @property
    def animated(self):
        return bool(self.source) or self.players.animated or bool(self.meters)

    @property
    def interval(self):
        if self.animated:
            return self.governor.interval if self.governor else 1 / resources.mode.fps
        # Follow typing closely, but only while a terminal is open.
        if self.typing and self.values.get("terminal"):
            return 1 / 8
        if self.lights and self.lights.spectrum:
            return lights.STEP
        # Privacy, power and requests are looked at every second in any mode.
        return min(1, resources.mode.seconds)

    def close(self):
        self.players.close()
        self.layers = {}
        self.base = self.shape = None
        self.steps = []
        self.patches = []
        self.close_wall()

    def mended(self, age):
        """True if media that failed is worth another try, as when its drive connected late.

        A drive that hangs would block whoever looks at it, so a thread does. Its answer counts at the next call."""
        lost = [*self.players.lost.values(), *([self.lost] if self.lost else [])]
        if any(played for *_, played in lost) and age >= MEDIA_RETRY:
            return True
        if self.look and self.look.found:
            return True
        waiting = [(file, before) for file, before, played in lost if not played]
        if waiting and not (self.look and self.look.is_alive()):
            self.look = Look(waiting)
        return False

    def close_wall(self):
        if self.source:
            self.source.close()
            self.source = None

    def build(self, frames):
        """Flatten fixed widgets. Return the base and what to paint on each frame."""
        if self.source:
            # Under the widgets lies what fades a moving wallpaper, so a frame costs no more to draw.
            veil = 255 - round(255 * self.doc.get("wallpaper_opacity", 1))
            base = Image.new("RGBA", self.size, (*ImageColor.getrgb(self.doc["background"]), veil) if veil else 0)
            paint = base.alpha_composite
        else:
            base = (
                self.still.copy()
                if self.still
                else Image.new("RGB", self.size, self.doc["background"])
            )

            def paint(layer, position):
                base.paste(layer, position, layer)

        steps = []
        above = []
        for original in self.visible:
            w = original
            position = (w["x"], w["y"])
            if isinstance(w, render.PrivacyClock):
                w.over = bool(self.source or self.still)
            elif self.lights:
                w = self.lights.paint(w, self.size[1])
            frame = frames.get(w.get("clip"))
            covered = any(overlaps(w, other) for other in above)
            paper = self.players.papers.get(w.get("paper"))
            if w["source"] == "levels":
                layer, *place = render.level_parts(w, paper)
                # Never opaque, so what lies below is always put back.
                place += [None, True]
            elif frame is None:
                layer = self.layer(original, w)
            else:
                layer, *place = render.clip_parts(w, frame.size, paper)
            if covered:
                bounds = layer.getbbox()
                if bounds:
                    steps.append(
                        (
                            layer.crop(bounds),
                            (position[0] + bounds[0], position[1] + bounds[1]),
                        )
                    )
            else:
                paint(layer, position)
            if w["source"] == "levels":
                steps.append((w, *place))
            elif frame is not None:
                steps.append((w["clip"], *place))
            if covered or frame is not None or w["source"] == "levels":
                above.append(w)
        return base, steps

    def settle(self, values, now):
        """Let widgets with their own pace keep their reading. Return True if any widget changed."""
        shown = []
        for w in self.visible:
            value = values.get(w["source"])
            if "refresh" in w:
                held = self.held.get(id(w))
                if held is None or now - held[0] >= w["refresh"] / 1000 - 0.02:
                    self.held[id(w)] = now, value
                else:
                    value = held[1]
            shown.append(value)
        before, self.shown = self.shown, shown
        return before != shown

    def layer(self, w, painted):
        """Terminal output must not redraw every other widget. Painted is w in the colors to draw."""
        values = self.values
        if id(w) in self.held:
            values = {**values, w["source"]: self.held[id(w)][1]}
        if not self.typing or w["source"] == "terminal":
            return render.tile(painted, values)
        if id(w) not in self.layers:
            self.layers[id(w)] = render.tile(painted, values)
        return self.layers[id(w)]

    @staticmethod
    def clean(base, steps):
        """Copy what lies beneath each step, except where a clip replaces it all."""
        patches = []
        for first, (x, y), *place in steps:
            if place:
                (width, height), _, mask = place
                if mask is None:
                    continue
            else:
                width, height = first.size
            patches.append((base.crop((x, y, x + width, y + height)), (x, y)))
        return patches

    def frame(self, sensors, now, again=False):
        """Return the picture, or None when nothing on the page has changed.

        The picture is only valid until the next call."""
        changed = self.last is None or again
        if self.last is None or now - self.last >= resources.mode.seconds - 0.02:
            values = sensors.sample(self.wanted | self.extra | self.watched)
            self.last = now
            if self.switches:
                known = self.wanted
                if self.judge(values, now):
                    changed = True
                    if new := self.wanted - known - values.keys():
                        values |= sensors.sample(new)
            if self.players_wanted:
                values["playing"] = sensors.playing.read(self.players_wanted)
            if self.meters:
                values["levels"] = self.values.get("levels")
            # Graphs always cover two minutes, however often readings come.
            if self.charted is None:
                self.charted = now - 1
            times = min(120, int(now - self.charted + 0.1))
            self.charted += times
            values["_history"] = self.history.update(self.visible, values, times)
            settled = self.settle(values, now)
            changed = changed or bool(values["_history"]) or settled
            values["_papers"] = self.players.papers
            self.values = values
            self.layers = {}
        elif self.typing:
            screen = sensors.terminal.read()
            if screen is not self.values.get("terminal"):
                self.values = {**self.values, "terminal": screen}
                changed = True
        if self.lights and self.lights.due(now):
            self.layers = {}
            changed = True
        heard = False
        if self.meters:
            found = sensors.levels.read(self.meters)
            if heard := found != self.values.get("levels"):
                self.values = {**self.values, "levels": found}
        if self.source and now - getattr(self.source, "updated", now) > 65:
            self.source.error = "Wallpaper decoder stopped producing frames."
        if self.source and self.source.error:
            log(self.source.error)
            self.lost = self.source.path, None, True
            self.close_wall()
            changed = True
        frames = self.players.frames()
        shape = {key: frame.size for key, frame in frames.items()}
        wall = self.source.frame if self.source else None
        # Hold the frames themselves, so an address is never mistaken for a repeat.
        stamp = [wall, *frames.values()]
        fresh = self.stamp is None or [*map(id, stamp)] != [*map(id, self.stamp)]
        if not (changed or fresh or heard or shape != self.shape):
            return None
        self.stamp = stamp
        # A slideshow can change between still and moving at any moment.
        animated = self.animated
        base, steps = self.base, self.steps
        if changed or base is None or shape != self.shape:
            self.base = self.steps = base = None
            self.patches = []
            base, steps = self.build(frames)
            if animated and not wall:
                self.patches = self.clean(base, steps)
            # A still page has no use for the base until its next reading.
            self.base = base if animated else None
            self.steps = steps
            self.shape = shape
        if wall:
            out = wall.copy() if self.source.framed else media.compose(wall, self.size, self.crop)
            out.paste(base, mask=base)
        else:
            out = base
            for patch, position in self.patches:
                out.paste(patch, position)
        for first, position, *place in steps:
            if place:
                size, affine, mask = place
                if isinstance(first, dict):
                    layer = render.bars(first, size, self.values)
                    out.paste(layer, position, layer)
                    continue
                out.paste(render.clip_scale(frames[first], size, affine), position, mask)
            else:
                out.paste(first, position, first)
        return out


class Opening:
    """Open a page in its own thread. A slow drive must never keep the old one on the panel."""

    def __init__(self, make):
        self.make = make
        self.page = self.error = None
        self.dropped = False
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def work(self):
        try:
            page = self.make()
        except BaseException as exc:
            self.error = exc
            return
        with self.lock:
            if not self.dropped:
                self.page = page
                return
        page.close()

    def ready(self, seconds):
        self.thread.join(seconds)
        return not self.thread.is_alive()

    def take(self):
        if self.error:
            raise self.error
        return self.page

    def drop(self):
        """Not needed any more. Whatever still opens is closed as soon as it has."""
        with self.lock:
            self.dropped = True
            page, self.page = self.page, None
        if page:
            page.close()


MEDIA_CHECK = 10  # Seconds between looks at media that could not be opened
MEDIA_RETRY = 60  # Seconds before media that stopped playing is opened again

# Not a valid file name for a dashboard, so it never stands for one.
PREVIEW = "Preview"


def turned(doc, display):
    """The dashboard as this display hangs, with the arrangement made for that side."""
    if not display or display["rotation"] in (None, doc["rotation"]):
        return doc
    return orient.turn(doc, display["rotation"])


def framing(doc, display):
    """The wallpaper's framing for the side this display uses, if it was set there."""
    if display and display["rotation"] is not None and "other" in doc and orient.landscape(display["rotation"]) != orient.landscape(doc["rotation"]):
        return media.Crop(**doc["other"])
    return None


def fitted(plan, display):
    plan.framing = {}
    if display and display["rotation"] is not None:
        for name, (file, doc) in plan.docs.items():
            plan.framing[name] = framing(doc, display)
            plan.docs[name] = file, turned(doc, display)
    return plan


def between(old, new):
    """Pictures for a short change from one page to the next, made from what was sent."""
    from .lianli import jpeg

    with Image.open(io.BytesIO(old)) as a, Image.open(io.BytesIO(new)) as b:
        a.load()
        b.load()
        for share in (0.25, 0.5, 0.75):
            yield jpeg(Image.blend(a, b, share), 0)


def snapshot(path, image):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            image.save(f, "PNG")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def trim_idle():
    # Release large temporary image buffers at transitions, never on a frame tick.
    import ctypes

    trim = getattr(ctypes.CDLL(None), "malloc_trim", None)
    if trim:
        trim(ctypes.c_size_t(0))


class Runner:
    """One panel or simulator picture, from start to stop. Each part of a turn has its own method."""

    def __init__(self, path, usb, port, frames, output, controls, fail_fast, trial_seconds, power, guard, adapter, display):
        # display is one entry of displays.json. Without it, the only panel is used.
        self.path, self.usb, self.port, self.controls = path, usb, port, controls
        self.fail_fast, self.power, self.guard, self.display = fail_fast, power, guard, display
        self.adapter = adapter or adapters.ADAPTERS[display["model"] if display else "lianli88"]
        self.main = not display or display["id"] == displays.MAIN
        # Why the built-in dashboard is showing: "", "damaged" or "stopped".
        self.safe = self.problem = ""
        if guard:
            self.checked = time.monotonic()
            try:
                plan = guard.load()
                if guard.blocked:
                    self.safe = "stopped"
            except safety.ERRORS as exc:
                self.safe, self.problem = "damaged", " ".join(str(exc).split())
            if self.safe:
                plan = fitted(safety.Safe(path), display)
                log("Safe mode. " + (self.problem or "The dashboard ended this program repeatedly."))
        else:
            plan = Playlist(path)
        self.plan = fitted(plan, display)
        self.output = Path(output) if output else None
        if output and (self.output.suffix.lower() != ".png" or self.output.resolve() == Path(path).resolve()):
            raise ValueError("Use a separate PNG for simulator output")
        if display and displays.running() > 1:
            sensing.SHARED = service.folder() / "gpu.json"
        self.began = time.monotonic()
        self.refresh = self.began + 60
        self.deadline = time.monotonic() + trial_seconds if trial_seconds else None
        self.remaining = frames
        self.delay = 1
        self.stack = ExitStack()
        self.sensors = self.screen = self.page = self.name = self.data = self.last = None
        self.serial = display["serial"] or None if display else None
        self.sent = self.misses = self.opened_at = self.media_check = 0
        self.level = self.previous = self.fallback = None
        self.asleep = False
        self.reload_requested = False
        self.request = self.asked = ""
        self.reloads = 0
        self.told = None
        self.beaten = 0
        # Plain totals. They leave this program only when a performance view asks.
        self.pictures = self.frames_sent = self.bytes_sent = self.late = self.reconnects = 0
        self.lost = False
        self.board = self.banner = self.strip = None
        self.inputs = context.Inputs()
        self.chooser = self.manual = self.trying = None
        self.latest = {}
        # Why this dashboard shows: "" for the usual rotation, and the rule in words.
        self.reason = self.why = ""
        self.history = alerts.history_file() if usb and controls and self.main else None
        self.keeper = privacy.Keeper()
        self.keeper.always = bool(display and display["private"])
        self.chosen = resources.load()
        resources.use(self.chosen["mode"], displays.running())
        self.governor = resources.Governor(self.chosen["ease"])
        self.lights = lights.Follower()
        # Why private content is hidden, and what the open page was filtered for.
        self.hidden, self.rules = self.keeper.state(), None
        self.veil = None
        self.place = (0, 0)

    # Reporting

    def tell(self, state, detail=""):
        """Report changes only. Never includes terminal text or full media paths."""
        if not self.controls:
            return
        record = dict(
            state=state,
            page=self.name or "",
            level=self.level,
            scheduled=self.reason == "schedule",
            reloads=self.reloads,
            request=self.request,
            problem=self.problem[:200],
            detail=detail[:200],
            safe=self.safe,
            alerts=self.board.summary() if self.board else [],
            reason=self.reason,
            why=self.why[:120],
            private=self.hidden,
            model=self.adapter.id,
        )
        asked = self.controls.measure is True
        if record != self.told or asked:
            self.told = record
            self.beaten = time.monotonic()
            if asked:
                self.controls.measure = False
                record = record | {"counters": self.counters()}
            self.controls.status(record)
        elif time.monotonic() - self.beaten >= service.BEAT:
            self.beaten = time.monotonic()
            self.controls.beat()

    def counters(self):
        return dict(
            clock=self.beaten,
            began=self.began,
            pictures=self.pictures,
            sent=self.frames_sent,
            bytes=self.bytes_sent,
            late=self.late,
            reconnects=self.reconnects,
            sensors=len(self.page.wanted) if self.page else 0,
            target=round(1 / self.page.interval) if self.page else 0,
        )

    # The panel

    def release(self):
        self.sensors = self.previous = self.data = None
        self.asleep = False
        if self.page:
            self.page.close()
        self.screen = self.page = self.name = None
        self.stack.close()

    def disconnect(self, exc):
        self.lost = self.last is not None
        if self.guard and not self.safe:
            self.guard.pause()
        if self.fail_fast:
            raise RuntimeError(f"Trial stopped on panel error: {exc}") from exc
        self.release()
        if self.power and self.power.sleeping:
            self.power.ready()
        log(f"Panel unavailable ({exc}). Retrying in {self.delay}s.")
        if self.controls:
            self.tell("retrying", str(exc))
            for _ in range(4 * self.delay):
                self.controls.poll()
                if self.controls.reload or self.reload_requested:
                    self.delay = 1
                    return
                self.tell("retrying", str(exc))
                time.sleep(0.25)
        else:
            time.sleep(self.delay)
        self.delay = min(30, self.delay * 2)

    def connect(self):
        """Open the panel. False if there is none now."""
        try:
            # Only follow a move when the original serial can be matched.
            search = not self.port and self.serial and self.misses % 4 == 3
            place = displays.locate(self.display).port if self.display else None if search else self.port or self.last
            device = self.adapter.open(place)
            if self.serial and device.serial != self.serial:
                raise RuntimeError("Panel identity changed. Reconnect the original panel")
            self.screen = self.stack.enter_context(device)
            self.last = device.port
            if isinstance(device.serial, str) and device.serial:
                self.serial = device.serial
            self.screen.start()
        except (RuntimeError, OSError) as exc:
            if self.screen is None:
                self.misses += 1
            self.disconnect(exc)
            return False
        self.misses = 0
        self.reconnects += self.lost
        self.lost = False
        return True

    def attempt(self, *calls):
        """Do this with the panel. False, and disconnected, if it did not answer."""
        try:
            for call in calls:
                call()
        except (RuntimeError, OSError) as exc:
            self.disconnect(exc)
            return False
        return True

    def cover(self, rotation):
        """Hide what the panel shows now. Opening the next page can take a moment."""
        self.data = self.adapter.encode(privacy.black(rotation), rotation)
        return self.attempt(lambda: self.screen.frame(self.data))

    def count(self, now):
        self.delay = 1
        self.sent = now
        self.frames_sent += 1
        self.bytes_sent += len(self.data)

    def finished(self):
        """Count down a limited number of pictures."""
        if self.remaining:
            self.remaining -= 1
            return not self.remaining
        return False

    # Requests from the window

    def leave_safe_mode(self):
        """Try the user's own dashboard again."""
        self.plan = fitted(self.guard.load(again=True), self.display)
        self.safe = self.problem = ""
        self.name = self.sensors = None
        self.refresh = 0
        log("Leaving safe mode")

    def reload(self):
        self.reload_requested = False
        self.reloads += 1
        self.request, self.asked = self.asked, ""
        if (again := resources.load()) != self.chosen:
            self.chosen = again
            if resources.use(self.chosen["mode"], displays.running()):
                # Moving pictures start again at the new rate and size.
                self.name = None
            self.governor = resources.Governor(self.chosen["ease"])
            if self.page:
                self.page.governor = self.governor
        try:
            if self.safe:
                self.leave_safe_mode()
                candidate = self.plan
            else:
                candidate = self.guard.load(again=True) if self.guard else Playlist(self.path)
        except safety.ERRORS as exc:
            self.problem = " ".join(str(exc).split())
            log(f"Reload rejected. Keeping the current profile. {exc}")
        else:
            self.plan = fitted(candidate, self.display)
            self.problem = ""
            self.name = None
            self.refresh = 0
            log("Profile reloaded")

    def listen(self):
        """Reload the schedule if asked, or if a damaged one may work again."""
        controls = self.controls
        if controls:
            controls.poll()
            if controls.reload:
                self.reload_requested = True
                self.asked = controls.request
                controls.reload = False
        if self.reload_requested:
            self.reload()
        elif self.safe == "damaged" and time.monotonic() - self.checked >= safety.RETRY:
            # The file may have been repaired, or its disk connected late.
            self.checked = time.monotonic()
            try:
                self.leave_safe_mode()
            except safety.ERRORS:
                pass
        if self.board is None or self.board.plan is not self.plan:
            self.board = alerts.Board(self.plan.plan.get("alerts", []), self.history, self.board, self.inputs)
            self.board.plan = self.plan
            self.chooser = context.Chooser(self.plan.plan.get("switch", []), self.chooser)

    def follow(self):
        """Show a dashboard or try a design for a while, or dismiss an alert."""
        controls = self.controls
        if not controls:
            return
        if isinstance(controls.show, tuple):
            asked, controls.show = controls.show, None
            self.manual = None
            if asked and not self.safe:
                names = layouts(self.plan.plan)
                if asked[0] < len(names):
                    self.manual = names[asked[0]], time.monotonic() + 60 * asked[1]
            if not asked:
                self.trying = None
        if type(controls.preview) is int:
            seconds, controls.preview = controls.preview, None
            try:
                if self.safe:
                    raise ValueError("Safe mode")
                file = service.draft()
                if file.is_symlink():
                    raise ValueError("Linked design")
                doc = theme.read(file)
                self.trying = file, turned(doc, self.display), time.monotonic() + seconds, framing(doc, self.display)
            except safety.ERRORS as exc:
                log(f"Preview refused. {exc}")
            else:
                if self.name == PREVIEW:
                    self.name = None
        if controls.dismiss is True:
            controls.dismiss = False
            self.board.dismiss()

    # What to show

    def decide_level(self, blank, wall, now):
        """How bright the panel should be now. 0 is off."""
        scheduled = self.plan.level(wall)
        level = self.controls.override if self.controls and self.controls.override is not None else scheduled
        self.keeper.poll(now)
        self.hidden, self.rules = self.keeper.look()
        level = self.keeper.level(level, self.inputs, now)
        if blank or self.hidden and self.rules["show"] == "off":
            level = 0
        if level is not None and self.fallback is None:
            self.fallback = self.plan.plan.get("brightness", 70)
        self.level = self.fallback if level is None else level

    def go_dark(self, wall, now):
        """Close everything the panel does not need while it is off."""
        if self.guard and not self.safe:
            self.guard.pause()
        if self.page:
            self.page.close()
        self.page = self.name = self.sensors = self.data = None
        if self.output:
            size = theme.validate(self.plan.docs[self.plan.pick(wall, now)][1])
            snapshot(self.output, Image.new("RGB", size))
        if self.usb:
            self.data = self.adapter.encode(Image.new("RGB", adapters.CANVAS), 0)
        trim_idle()
        self.asleep = True
        log("Display sleeping")

    def rest(self, blank, transition, now):
        """One turn while the panel is off. True when all pictures are done."""
        if self.usb and (transition or now - self.sent >= self.adapter.refresh):
            if not self.attempt(lambda: self.screen.frame(self.data)):
                return False
            self.count(now)
        self.tell("sleeping", "desktop" if blank else "private" if self.hidden else "")
        if self.power and self.power.sleeping:
            self.release()
            self.power.ready()
            log("System suspending. Display blanked and USB released.")
        if self.finished():
            return True
        time.sleep(1)
        return False

    def choose(self, wall, now):
        """The dashboard for this moment: a trial, one chosen by hand, a rule, or the schedule."""
        self.inputs.alert = any(not w.dismissed for w in self.board.active())
        self.chooser.step(self.inputs, self.latest, now)
        rule = self.chooser.choice()
        if self.manual and (now >= self.manual[1] or self.manual[0] not in self.plan.docs):
            self.manual = None
        if self.trying and now >= self.trying[2]:
            self.trying = None
        self.why = ""
        if self.trying:
            target, self.reason = PREVIEW, "manual"
        elif self.manual:
            target, self.reason = self.manual[0], "manual"
        elif rule:
            target, self.reason, self.why = rule["layout"], "rule", context.words(rule["while"])
        else:
            target = self.plan.pick(wall, now)
            self.reason = "schedule" if self.plan.scheduled else ""
        return target

    def outdated(self):
        """Whether what must be hidden changed since this turn began."""
        return veil_of(*self.keeper.look()) != veil_of(self.hidden, self.rules)

    def open(self, target, shade, now):
        """Replace the page. False if the panel went away, or a lock or unlock came first."""
        # Nothing private stays while the next page opens.
        if shade and self.page and self.usb and not self.cover(self.page.doc["rotation"]):
            return False
        if self.page:
            self.page.close()
        self.page = None
        self.veil = shade
        file, doc = self.trying[:2] if target == PREVIEW else self.plan.docs[target]
        if shade:
            doc = privacy.view(doc, self.rules)
        self.name = None
        opening = Opening(functools.partial(
            Page, file, doc, audible=self.usb and self.main, wallpaper=not shade or privacy.wallpaper(self.rules),
            crop=self.trying[3] if target == PREVIEW else self.plan.framing.get(target),
        ))
        try:
            while not opening.ready(0.1):
                self.keeper.poll(time.monotonic())
                if self.outdated():
                    break
            else:
                self.page = opening.take()
        finally:
            if not self.page:
                opening.drop()
        if not self.page:
            # Locked or unlocked meanwhile. Hide the old picture before anything else.
            if self.keeper.look()[0] and self.usb and self.sent:
                self.cover(doc["rotation"])
            return False
        self.opened_at, self.media_check = now, now + MEDIA_CHECK
        if self.page.still:
            trim_idle()
        self.name = target
        log(f"Page {target}")
        self.page.inputs = self.inputs
        self.page.governor = self.governor
        if not self.safe:
            self.page.lights = self.lights
        self.sensors.prepare(self.page.needs | self.board.sources | self.chooser.sources)
        missing = {n for n in self.page.needs if n not in self.sensors.names and n not in styles.SPECIAL}
        if missing:
            log("Missing sensors: " + ", ".join(sorted(missing)))
        return True

    # The picture

    def finish_picture(self, image, opened, shade, now):
        """Add the alert banner and shift the picture. None if nothing changed."""
        page, board = self.page, self.board
        if board.watches:
            if page.last == now:
                board.step(page.values, now)
            shown = board.banner(page.values)
            if shade:
                shown = privacy.banner(shown)
            if shown != self.banner or opened:
                self.banner = shown
                self.strip = alerts.draw(page.size, shown) if shown else None
                if image is None:
                    image = page.frame(self.sensors, now, again=True)
            if image is not None:
                image = self.with_banner(image)
        elif self.banner:
            self.banner = None
            image = image or page.frame(self.sensors, now, again=True)
        step = privacy.offset(page.visible, page.size, now) if self.keeper.policy["shift"] else (0, 0)
        if step != self.place:
            self.place = step
            if image is None:
                image = self.with_banner(page.frame(self.sensors, now, again=True))
        return None if image is None else privacy.moved(image, self.place)

    def with_banner(self, image):
        if self.banner:
            # The page keeps its picture, so never paint on that one.
            image = image.copy()
            image.paste(self.strip, (12, 12), self.strip)
        return image

    def deliver(self, image):
        """Put a new picture in the simulator file and make it ready for the panel."""
        self.pictures += 1
        if self.output:
            level = self.level
            snapshot(
                self.output,
                image.point([round(v * level / 100) for v in range(256)] * 3) if level and level < 100 else image,
            )
        if self.usb:
            self.data = self.adapter.encode(image, self.page.doc["rotation"])

    def send(self, fade):
        for step in between(fade, self.data) if fade else ():
            self.screen.frame(step)
            time.sleep(0.04)
        self.screen.frame(self.data)

    # The turns

    def turn(self):
        """Do everything once. True when there is nothing left to do."""
        if self.deadline and time.monotonic() >= self.deadline and self.sent:
            return True
        self.listen()
        self.follow()
        power, usb, adapter = self.power, self.usb, self.adapter
        blank = power.poll() if power else False
        if blank and self.keeper.policy["awake"]:
            blank = power.sleeping  # The monitors may be off, but not the computer
        if power and power.resumed:
            power.resumed = False
            self.release()
            self.delay = 1
            log("System resumed. Reopening the display.")
        if power and power.sleeping and self.screen is None:
            power.ready()
            time.sleep(0.25)
            return False
        if usb and self.screen is None and not self.connect():
            return False
        now = time.monotonic()
        wall = datetime.now()
        self.decide_level(blank, wall, now)
        level = self.level
        transition = level != self.previous
        if level == 0 and not self.asleep:
            self.go_dark(wall, now)
        if usb and adapter.brightness and transition and level is not None:
            if not self.attempt(lambda: self.screen.brightness(max(1, level))):
                return False
        self.previous = level
        if level == 0:
            return self.rest(blank, transition, now)
        self.asleep = False
        if self.guard and not self.safe:
            self.guard.attempt()  # Before anything that could end this program
        if self.sensors is None:
            self.sensors = render.Sensors(basic=bool(self.safe), graphics=False)
            self.refresh = now + 60
        elif now >= self.refresh:
            # Look for new hardware without losing rates and CPU counters.
            self.sensors.discover()
            self.refresh = now + 60
        target = self.choose(wall, now)
        if self.page and self.name == target and now >= self.media_check:
            self.media_check = now + MEDIA_CHECK
            if self.page.mended(now - self.opened_at):
                self.name = None
        if transition and self.page and self.output:
            self.page.last = None
        rules = self.rules
        shade = (rules["show"], rules["media"], rules["backdrop"], rules["terminal"], getattr(self.keeper, "face_stamp", None)) if self.hidden and not self.safe else None
        opened = self.name != target or shade != self.veil
        fade = None
        if opened:
            if usb and adapter.fades and self.data and self.sent and self.name and not (shade or self.veil or self.safe) and self.plan.plan.get("transition") and not resources.still():
                fade = self.data
            if not self.open(target, shade, now):
                return False
        page = self.page
        self.inputs.need(self.chooser.conditions + page.conditions + self.keeper.conditions)
        page.extra = self.board.sources | self.chooser.sources
        image = page.frame(self.sensors, now)
        self.latest = page.values
        if self.outdated():
            # Locked while this page opened or read its sensors. Choose again before showing it.
            self.name = None
            return False
        image = self.finish_picture(image, opened, shade, now)
        changed = image is not None
        if changed:
            self.deliver(image)
            del image
        if usb and (changed or now - self.sent >= adapter.refresh or self.sent == 0):
            if not self.attempt(lambda: self.send(fade)):
                return False
            self.count(now)
        # Only now has the panel accepted this page.
        self.tell("showing")
        if self.guard and not self.safe and self.name != PREVIEW:
            self.guard.shown(self.name, now)
        if self.finished():
            return True
        interval = max(page.interval, 1 / adapter.fps) if usb else page.interval
        spent = time.monotonic() - now
        if page.animated and not opened:
            # Moments a moving picture should have changed but could not.
            self.late += int(spent / interval)
            if self.governor.feed(spent, now):
                log(f"Moving pictures now at {self.governor.fps} a second")
        time.sleep(max(0, interval - spent))
        return False

    def request_reload(self, *_):
        self.reload_requested = True

    def stop(self, *_):
        raise KeyboardInterrupt

    def run(self):
        old = signal.signal(signal.SIGTERM, self.stop)
        old_reload = signal.signal(signal.SIGHUP, self.request_reload)
        try:
            self.tell("starting")
            while not self.turn():
                pass
            return 0
        finally:
            signal.signal(signal.SIGTERM, old)
            signal.signal(signal.SIGHUP, old_reload)
            if self.guard and not self.safe and sys.exc_info()[0] in (None, KeyboardInterrupt):
                self.guard.pause()
            self.inputs.close()
            self.keeper.close()
            if self.board:
                self.board.finish()
            self.release()


def run(path, usb=False, port=None, frames=0, output=None, controls=None, fail_fast=False, trial_seconds=None, power=None, guard=None, adapter=None, display=None):
    return Runner(path, usb, port, frames, output, controls, fail_fast, trial_seconds, power, guard, adapter, display).run()
