"""Sound of video widgets. The confined decoder gives plain samples, and the system's
own player sends them to the speakers. A slow or missing player never holds up a picture."""

import os
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

RATE = 48000
FRAME = 4
# 50 ms at a time.
STEP = 2400
RETRY = 30
QUIET = 1
KEEP = ("XDG_RUNTIME_DIR", "HOME", "PULSE_SERVER", "PULSE_COOKIE", "PIPEWIRE_REMOTE", "PIPEWIRE_RUNTIME_DIR")


def command(volume):
    """The first player installed, or None. Both follow the desktop's volume mixer."""
    level = max(0, min(100, volume)) / 100
    pulse, wire = "/usr/bin/pacat", "/usr/bin/pw-cat"
    if Path(pulse).exists():
        # This scale is already the one desktop volume sliders use.
        return [
            pulse, "--playback", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=2",
            "--latency-msec=100", f"--volume={round(65536 * level)}", "--client-name=Scry88",
            "--stream-name=Video widget", "--property=state.restore-props=false",
        ]
    if Path(wire).exists():
        return [
            wire, "--playback", "--raw", "--format=s16", f"--rate={RATE}", "--channels=2",
            "--latency=100ms", f"--volume={level ** 3:.4f}",
            "--properties={ application.name = Scry88, node.name = Scry88, state.restore-props = false }", "-",
        ]
    return None


def output_args(fd):
    """FFmpeg options for the second output."""
    return [
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-threads:a", "1",
        "-af", f"aresample={RATE},asetnsamples=n={STEP}:p=0",
        "-ac", "2", "-ar", str(RATE), "-flush_packets", "1", "-f", "s16le", f"pipe:{fd}",
    ]


class Sink:
    """Passes samples from fd to the player, dropping what does not fit."""

    def __init__(self, fd, volume):
        self.fd = fd
        self.volume = volume
        self.ended = threading.Event()
        self.proc = None
        self.playing = None
        self.next = 0
        # The end of a sample the player has begun, and the start of one just read.
        self.rest = self.part = b""
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def work(self):
        try:
            while not self.ended.is_set():
                if not select.select([self.fd], [], [], QUIET)[0]:
                    # Paused, or the picture is gone. Let the sound card rest.
                    self.quit()
                    continue
                data = os.read(self.fd, 65536)
                if not data:
                    return
                data = self.part + data
                whole = len(data) - len(data) % FRAME
                self.part = data[whole:]
                self.play(data[:whole])
        finally:
            self.quit()
            os.close(self.fd)

    def play(self, data):
        now = time.monotonic()
        if self.proc and (self.proc.poll() is not None or self.playing != self.volume):
            if self.playing == self.volume:
                self.failed("The sound player stopped", now)
            self.quit()
        if not self.proc:
            if now < self.next or not self.volume:
                return
            self.open(now)
            if not self.proc:
                return
        # Always whole samples, or everything after would be noise.
        begun = len(self.rest)
        data = self.rest + data
        try:
            sent = os.write(self.proc.stdin.fileno(), data)
            stop = begun if sent < begun else sent + (begun - sent) % FRAME
            self.rest = data[sent:stop]
        except BlockingIOError:
            pass
        except OSError:
            self.failed("The sound player stopped", now)
            self.quit()

    def open(self, now):
        self.playing = self.volume
        args = command(self.volume)
        if not args:
            self.failed("Install pulseaudio-utils or pipewire to hear videos", now)
            return
        import fcntl

        try:
            self.proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env={k: os.environ[k] for k in KEEP if k in os.environ},
                cwd="/",
            )
            os.set_blocking(self.proc.stdin.fileno(), False)
            # A short queue keeps sound close to the picture.
            fcntl.fcntl(self.proc.stdin, fcntl.F_SETPIPE_SZ, 32768)
        except OSError as exc:
            if self.proc is None:
                self.failed(str(exc), now)

    def failed(self, why, now):
        self.next = now + RETRY
        print(f"No sound: {why}", file=sys.stderr, flush=True)

    def quit(self):
        proc, self.proc = self.proc, None
        self.rest = b""
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=0.35)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            try:
                proc.stdin.close()
            except OSError:
                pass

    def close(self):
        self.ended.set()
        self.thread.join(timeout=2)
