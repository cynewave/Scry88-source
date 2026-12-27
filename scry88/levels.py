"""How loud and how high the sound of one chosen output is, for the level bars.

Only an output's own monitor is ever read, never a microphone. Samples stay in memory
for a fraction of a second. The choice belongs to this computer, not to a dashboard."""

import array
import cmath
import json
import math
import os
import re
import select
import subprocess
import sys
import threading
import time

from . import devices, sound

PAREC = "/usr/bin/parec"
PACTL = "/usr/bin/pactl"
MONITOR = ".monitor"
DEFAULT = "default"
NAME = r"[A-Za-z0-9_.:+-]{1,200}"
RATE = 24000
WINDOW = 1024
FPS = 12
STEP = RATE // FPS
BANDS = 24
LOW, HIGH = 50, 10000
# Heights are whole steps, so silence and steady tones do not redraw the panel.
STEPS = 40
FLOOR = -60
FALL = 4
UNUSED = 3
RETRY = 10
QUIET = 0.4
MODES = ("spectrum", "vu")
ZERO = {"spectrum": (0,) * BANDS, "vu": (0, 0)}
UNCHOSEN = "Choose a sound output"


def path():
    return devices.config() / "scry88/audio.json"


def load():
    """The chosen output: "", "default" or its name. Anything odd means none."""
    try:
        with path().open("rb") as f:
            value = json.loads(f.read(4096))["output"]
        return value if isinstance(value, str) and re.fullmatch(NAME, value) else ""
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return ""


def save(output):
    if output and not re.fullmatch(NAME, output):
        raise ValueError("Unknown sound output")
    devices.save(path(), json.dumps({"output": output}))


def outputs():
    """Names and descriptions of the outputs that can be watched."""
    env = {k: os.environ[k] for k in sound.KEEP if k in os.environ} | {"LC_ALL": "C.UTF-8"}

    def ask(*args):
        return subprocess.run(
            [PACTL, *args], capture_output=True, text=True, timeout=3, env=env, check=True
        ).stdout

    try:
        try:
            found = [(s["name"], str(s.get("description") or s["name"])) for s in json.loads(ask("-f", "json", "list", "sinks"))]
        except (ValueError, KeyError, TypeError, subprocess.CalledProcessError):
            found = [(row.split("\t")[1],) * 2 for row in ask("list", "short", "sinks").splitlines()]
        return [(n, d) for n, d in found if re.fullmatch(NAME, n)]
    except (OSError, IndexError, UnicodeError, subprocess.SubprocessError):
        return []


def command(output):
    device = "@DEFAULT_MONITOR@" if output == DEFAULT else output + MONITOR
    return [
        PAREC, "--verbose", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=2",
        "--latency-msec=50", f"--device={device}", "--client-name=Scry88", "--stream-name=Sound levels",
        # Without these, PipeWire may use another source, even a microphone.
        "--property=node.dont-fallback=true", "--property=node.dont-reconnect=true",
        "--property=stream.capture.sink=true", "--property=state.restore-props=false",
    ]


def confirmed(line, output):
    """What parec says about its source: True, False, or None for any other message."""
    match = re.search(r"(?:Connected to|Stream moved to) device (\S+) \(", line)
    if not match:
        return None
    name = match[1]
    return name.endswith(MONITOR) and (output == DEFAULT or name == output + MONITOR)


TURNS = {}
n = 2
while n <= WINDOW:
    TURNS[n] = [cmath.exp(-2j * math.pi * k / n) for k in range(n // 2)]
    n *= 2
HANN = [0.5 - 0.5 * math.cos(2 * math.pi * k / WINDOW) for k in range(WINDOW)]


def fft(x):
    if len(x) == 1:
        return x
    even, odd = fft(x[::2]), fft(x[1::2])
    odd = [w * b for w, b in zip(TURNS[len(x)], odd)]
    return [a + b for a, b in zip(even, odd)] + [a - b for a, b in zip(even, odd)]


def edges():
    """The first line of each band. Every band has at least one of its own."""
    out = []
    for i in range(BANDS + 1):
        line = round(LOW * (HIGH / LOW) ** (i / BANDS) * WINDOW / RATE)
        out.append(max(line, out[-1] + 1 if out else 1))
    return out


EDGES = edges()


def height(amount, floor=FLOOR):
    """0–STEPS for an amplitude of 0–1, on the scale of hearing."""
    if amount <= 0:
        return 0
    return max(0, min(STEPS, round(STEPS * (1 - 20 * math.log10(amount) / floor))))


def spectrum(samples):
    """Band heights from interleaved stereo samples."""
    left, right = samples[-2 * WINDOW :: 2], samples[1 - 2 * WINDOW :: 2]
    if len(left) < WINDOW or not (any(left) or any(right)):
        return ZERO["spectrum"]
    lines = fft([(a + b) * h / 65536 for a, b, h in zip(left, right, HANN)])
    # A full tone reaches a quarter of the window with this shape.
    return tuple(
        height(max(map(abs, lines[a:b])) * 4 / WINDOW) for a, b in zip(EDGES, EDGES[1:])
    )


def vu(samples):
    """Average loudness of both sides."""
    sides = samples[-2 * STEP :: 2], samples[1 - 2 * STEP :: 2]
    return tuple(
        height(math.sqrt(2 * sum(v * v for v in side) / len(side)) / 32768) if side else 0
        for side in sides
    )


class Feed:
    """Listens in a thread of its own, only while someone keeps reading."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.guard = threading.Lock()
        self.thread = None
        # When each kind was last asked for. Several widgets and windows may read.
        self.wishes = {}
        self.heights = dict(ZERO)
        self.problem = ""
        self.output = None
        self.checked = -math.inf
        self.proc = None

    def read(self, modes=MODES):
        """Return the heights, or a text saying why there are none."""
        now = self.clock()
        with self.guard:
            self.wishes |= dict.fromkeys(modes, now)
            if now - self.checked >= 1:
                self.checked = now
                self.output = load()
            if not self.output:
                return UNCHOSEN
            if self.thread is None:
                self.problem = ""
                self.thread = threading.Thread(target=self.work, daemon=True)
                self.thread.start()
        return self.problem or {m: self.heights[m] for m in modes}

    def needed(self, output):
        return self.output == output and self.clock() - max(self.wishes.values(), default=-math.inf) <= UNUSED

    def work(self):
        try:
            while True:
                output = self.output
                with self.guard:
                    if not output or not self.needed(output):
                        self.thread = None
                        return
                self.problem = self.listen(output)
                self.heights = dict(ZERO)
                again = self.clock() + RETRY
                while self.problem and self.needed(output) and self.clock() < again:
                    time.sleep(0.25)
        finally:
            self.heights = dict(ZERO)

    def listen(self, output):
        """Follow one output until it is not needed. Return what went wrong, or ""."""
        try:
            proc = self.proc = subprocess.Popen(
                command(output),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env={k: os.environ[k] for k in sound.KEEP if k in os.environ} | {"LC_ALL": "C"},
                cwd="/",
            )
        except FileNotFoundError:
            return "Install pulseaudio-utils"
        except OSError:
            return "No access to sound"
        data, said, fine = bytearray(), b"", False
        keep = 4 * max(WINDOW, STEP)
        heard = self.clock()
        fresh = 0
        try:
            while self.needed(output):
                ready = select.select([proc.stdout, proc.stderr], [], [], 0.2)[0]
                # Its messages first: they decide whether samples may be used.
                if proc.stderr in ready:
                    chunk = os.read(proc.stderr.fileno(), 4096)
                    said = (said + chunk)[-8192:]
                    *lines, said = re.split(rb"[\r\n]", said)
                    for line in lines:
                        answer = confirmed(line.decode("ascii", "replace"), output)
                        if answer is False:
                            return "Sound output is missing"
                        fine = fine or answer is True
                    if not chunk:
                        return "No access to sound"
                if proc.stdout in ready:
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        return "No access to sound"
                    if fine:
                        heard = self.clock()
                        data += chunk
                        fresh += len(chunk)
                        if fresh >= 4 * STEP:
                            fresh = 0
                            whole = len(data) - len(data) % 4
                            self.measure(array.array("h", bytes(data[max(0, whole - keep) : whole])))
                            data = data[max(0, whole - keep) :]
                if fine and self.clock() - heard > QUIET:
                    self.heights = dict(ZERO)
            return ""
        finally:
            self.proc = None
            proc.kill()
            proc.wait()
            proc.stdout.close()
            proc.stderr.close()

    def measure(self, samples):
        if sys.byteorder == "big":
            samples.byteswap()
        found = dict(ZERO)
        for mode, work in (("spectrum", spectrum), ("vu", vu)):
            if self.clock() - self.wishes.get(mode, -math.inf) <= UNUSED:
                # Rise at once, fall slowly.
                found[mode] = tuple(max(a, b - FALL) for a, b in zip(work(samples), self.heights[mode]))
        self.heights = found
