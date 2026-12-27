"""The terminal window. It owns the shell and publishes a picture of its text."""

import codecs
import json
import os
import pwd
import re
import signal
import struct
import subprocess
import uuid
import termios
import time
import unicodedata
from copy import copy
from fcntl import ioctl

try:
    import pyte
except ImportError:
    pyte = None

from . import devices, privacy, service, terminal, ui
from .lock import Lock
from .qt import C, G, Signal, W

MISSING = "The terminal needs the pyte library. Install python3-pyte (python-pyte on Arch), then open Scry88 again."
BLOCK = 16384
MARKS = 7  # Accents on one letter. A cell shows eight characters at most.
PALETTE = dict(
    black="#1b2434",
    red="#ff6b7a",
    green="#7ee787",
    brown="#ffbd63",
    blue="#79a8ff",
    magenta="#d59bff",
    cyan="#53ead6",
    white="#c9d4e5",
    brightblack="#6b7a92",
    brightred="#ff96a1",
    brightgreen="#a5f3ac",
    brightbrown="#ffd595",
    brightyellow="#ffd595",
    brightblue="#a6c5ff",
    brightmagenta="#e5c1ff",
    brightcyan="#93f5e8",
    brightwhite="#ffffff",
    # Spelled this way by some versions of pyte.
    bfightmagenta="#e5c1ff",
)
INK = "#f4f8ff"
BACK = "#0c1420"
# Sequences pyte would print or misread: private replies and device strings.
SKIP = re.compile(r"\x1b\[[<=>][0-9;:]*[ -/]*[@-~]|\x1b[PX^_].*?(?:\x1b\\|\x9c)", re.S)
PARTIAL = re.compile(r"\x1b(?:\[[<=>]?[0-9;:]*|[PX^_][^\x9c]*)?$", re.S)
ALTERNATE = {47, 1047, 1049}


def color(name):
    if name == "default":
        return ""
    if re.fullmatch("[0-9a-f]{6}", name):
        return "#" + name
    return PALETTE.get(name, "")


def emulator():
    def guarded(name):
        original = getattr(pyte.Screen, name)

        def call(self, *args, **kwargs):
            # A malformed sequence from a program must not end the session.
            try:
                return original(self, *args, **kwargs)
            except (TypeError, ValueError, IndexError, KeyError):
                return None

        return call

    base = type(
        "Guarded",
        (pyte.Screen,),
        {name: guarded(name) for name in set(pyte.Stream.csi.values())},
    )

    class Screen(base):
        """Adds the second screen used by editors and full-screen programs."""

        kept = None
        reply = None

        def draw(self, data):
            # Joining thousands of accents to one letter would keep the window busy.
            if not data.isascii():
                x, y = self.cursor.x, self.cursor.y
                x, y = (x - 1, y) if x else (self.columns - 1, y - 1)
                marks = len(self.buffer[y][x].data) - 1 if y >= 0 else 0
                kept = []
                for char in data:
                    marks = marks + 1 if unicodedata.combining(char) else 0
                    if marks <= MARKS:
                        kept.append(char)
                data = "".join(kept)
            super().draw(data)

        def write_process_input(self, data):
            if self.reply:
                self.reply(data.encode())

        def set_mode(self, *modes, **kwargs):
            if kwargs.get("private") and ALTERNATE & set(modes) and not self.kept:
                self.kept = (
                    {y: dict(row) for y, row in self.buffer.items()},
                    copy(self.cursor),
                )
                self.erase_in_display(2)
            super().set_mode(*modes, **kwargs)

        def reset_mode(self, *modes, **kwargs):
            super().reset_mode(*modes, **kwargs)
            if kwargs.get("private") and ALTERNATE & set(modes) and self.kept:
                rows, cursor = self.kept
                self.kept = None
                self.buffer.clear()
                for y, row in rows.items():
                    if y < self.lines:
                        self.buffer[y].update(row)
                self.cursor = cursor
                cursor.x = min(cursor.x, self.columns - 1)
                cursor.y = min(cursor.y, self.lines - 1)
                self.dirty.update(range(self.lines))

    return Screen


def shell():
    for name in (pwd.getpwuid(os.getuid()).pw_shell, "/bin/bash", "/bin/sh"):
        if name and os.path.isabs(name) and os.access(name, os.X_OK):
            return name
    raise ValueError("No shell found for your account.")


def remove_snapshot(file):
    error = None
    for path in (file.with_suffix(".lease"), file):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            error = exc
    if error:
        raise error


class Session:
    """A shell on its own pseudo-terminal."""

    def __init__(self, cols, rows, command=None):
        if pyte is None:
            raise ValueError(MISSING)
        self.cols, self.rows = cols, rows
        self.emulator = emulator()(cols, rows)
        self.emulator.reply = self.send
        self.stream = pyte.Stream(self.emulator)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.pending = ""
        self.lines = [()] * rows
        # The window decides when text may leave it.
        self.sharing = False
        self.token = None
        self.renewed = None
        self.dirty = True
        self.outbox = b""
        self.file = service.folder() / "terminal.json"
        self.fd, slave = os.openpty()
        # A script that starts Scry88 in the background makes it ignore these. The shell must not.
        ignored = [s for s in (signal.SIGINT, signal.SIGQUIT) if signal.getsignal(s) is signal.SIG_IGN]
        for s in ignored:
            signal.signal(s, signal.SIG_DFL)
        try:
            os.set_blocking(self.fd, False)
            self.winsize()
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("LINES", "COLUMNS", "QT_QPA_PLATFORM")
            }
            env.update(TERM="xterm-256color", COLORTERM="truecolor")
            self.proc = subprocess.Popen(
                ["/usr/bin/setsid", "--ctty", *(command or [shell()])],
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=os.path.expanduser("~"),
                env=env,
            )
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)
            for s in ignored:
                signal.signal(s, signal.SIG_IGN)

    def winsize(self):
        ioctl(
            self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", self.rows, self.cols, 0, 0)
        )

    def resize(self, cols, rows):
        if (cols, rows) == (self.cols, self.rows):
            return
        self.cols, self.rows = cols, rows
        self.emulator.resize(rows, cols)
        self.emulator.dirty.update(range(rows))
        self.lines = [()] * rows
        self.dirty = True
        self.winsize()

    def send(self, data):
        self.outbox += data
        self.flush()

    def flush(self):
        while self.outbox:
            try:
                count = os.write(self.fd, self.outbox)
            except BlockingIOError:
                return
            except OSError:
                self.outbox = b""
                return
            self.outbox = self.outbox[count:]

    def receive(self):
        """Read one block. Return its size, or None once the shell has ended."""
        try:
            data = os.read(self.fd, BLOCK)
        except BlockingIOError:
            return 0
        except OSError:
            return None
        if not data:
            return None
        text = SKIP.sub("", self.pending + self.decoder.decode(data))
        self.pending = ""
        cut = PARTIAL.search(text)
        if cut and len(text) - cut.start() <= 4096:
            self.pending = text[cut.start() :]
            text = text[: cut.start()]
        self.stream.feed(text)
        self.dirty = True
        return len(data)

    def mode(self, number):
        return (number << 5) in self.emulator.mode

    def row(self, y):
        """Join equal neighbours. Anything of unusual width stands alone."""
        runs = []
        line = self.emulator.buffer[y]
        x = 0
        while x < self.cols:
            cell = line[x]
            width = 2 if x + 1 < self.cols and line[x + 1].data == "" else 1
            text = "".join(c for c in cell.data[:8] if terminal.shown(c)) or " "
            ink, fill = color(cell.fg), color(cell.bg)
            if cell.reverse:
                ink, fill = fill or BACK, ink or INK
            flags = cell.bold * terminal.BOLD | cell.underscore * terminal.UNDERLINE
            plain = width == 1 and terminal.simple(text)
            look = (ink, fill, flags)
            if plain and runs and runs[-1][5] and tuple(runs[-1][2:5]) == look:
                runs[-1][0] += text
                runs[-1][1] += 1
            else:
                runs.append([text, width, *look, plain])
            x += width
        while runs and not runs[-1][3] and not runs[-1][4] and not runs[-1][0].strip():
            runs.pop()
        return tuple(tuple(run[:5]) for run in runs)

    def screen(self):
        for y in self.emulator.dirty:
            if y < self.rows:
                self.lines[y] = self.row(y)
        self.emulator.dirty.clear()
        cursor = self.emulator.cursor
        return {
            "cols": self.cols,
            "rows": self.rows,
            "lines": self.lines,
            "cursor": None
            if cursor.hidden
            else [min(cursor.x, self.cols - 1), min(cursor.y, self.rows - 1)],
        }

    def revoke(self):
        self.token = self.renewed = None
        remove_snapshot(self.file)

    def renew(self):
        if not self.sharing or not self.token:
            return
        now = terminal.boot_time()
        if self.renewed is not None and now - self.renewed < 1:
            return
        lease = dict(token=self.token, issued=now, slept=terminal.suspend_time())
        devices.save(self.file.with_suffix(".lease"), json.dumps(lease))
        self.renewed = now

    def publish(self, data):
        if not self.sharing:
            self.revoke()
            return
        token = self.token or uuid.uuid4().hex
        pid = os.getpid()
        record = dict(data, pid=pid, start=terminal.identity(pid), token=token)
        devices.save(self.file, json.dumps(record))
        self.token = token
        self.renew()

    def busy(self):
        """True while a program other than the shell is in the foreground."""
        return self.proc.poll() is None and self.foreground() not in (None, self.proc.pid)

    def close(self):
        self.sharing = False
        removed = True
        try:
            self.revoke()
        except OSError:
            # The reader expires permission independently. Always close the PTY.
            removed = False
        if self.fd is None:
            return removed
        if self.proc.poll() is None:
            for group in {self.foreground(), self.proc.pid} - {None}:
                try:
                    os.killpg(group, signal.SIGHUP)
                except OSError:
                    pass
        # Closing the last side also hangs up on anything left behind.
        os.close(self.fd)
        self.fd = None
        try:
            self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        return removed

    def foreground(self):
        try:
            group = os.tcgetpgrp(self.fd)
        except OSError:
            return None
        # Zero until the shell has taken the terminal. Signalling it would reach this app.
        return group if group > 0 else None


KEYS = {
    "Return": b"\r",
    "Enter": b"\r",
    "Backspace": b"\x7f",
    "Tab": b"\t",
    "Backtab": b"\x1b[Z",
    "Escape": b"\x1b",
    "Insert": b"\x1b[2~",
    "Delete": b"\x1b[3~",
    "PageUp": b"\x1b[5~",
    "PageDown": b"\x1b[6~",
    "F1": b"\x1bOP",
    "F2": b"\x1bOQ",
    "F3": b"\x1bOR",
    "F4": b"\x1bOS",
    "F5": b"\x1b[15~",
    "F6": b"\x1b[17~",
    "F7": b"\x1b[18~",
    "F8": b"\x1b[19~",
    "F9": b"\x1b[20~",
    "F10": b"\x1b[21~",
    "F11": b"\x1b[23~",
    "F12": b"\x1b[24~",
}
ARROWS = {"Up": "A", "Down": "B", "Right": "C", "Left": "D", "Home": "H", "End": "F"}


class View(W.QWidget):
    """Same rows and columns as the panel, scaled to the window."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.data = None
        self.anchor = self.head = None
        self.setFocusPolicy(C.Qt.FocusPolicy.StrongFocus)
        self.setAttribute(C.Qt.WidgetAttribute.WA_InputMethodEnabled)
        self.setAttribute(C.Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setCursor(C.Qt.CursorShape.IBeamCursor)
        self.setAccessibleName("Terminal")
        self.setAccessibleDescription("Ctrl+Shift+Tab leaves the terminal")
        self.setMinimumSize(420, 220)

    def metrics(self):
        cols, rows = self.data["cols"], self.data["rows"]
        size = max(6, min(26, self.height() // rows))
        while True:
            face = G.QFont("DejaVu Sans Mono")
            face.setPixelSize(size)
            m = G.QFontMetricsF(face)
            a, b = m.horizontalAdvance("M"), m.height()
            if size <= 6 or (a * cols <= self.width() - 16 and b * rows <= self.height() - 12):
                return face, a, b, m.ascent()
            size -= 1

    def paintEvent(self, event):
        p = G.QPainter(self)
        p.fillRect(self.rect(), G.QColor(BACK))
        if not self.data:
            p.end()
            return
        face, a, b, ascent = self.metrics()
        bold = G.QFont(face)
        bold.setBold(True)
        chosen = self.span()
        for row, runs in enumerate(self.data["lines"]):
            y = 6 + row * b
            x = 8.0
            for text, width, ink, fill, flags in runs:
                if fill:
                    p.fillRect(C.QRectF(x, y, width * a, b), G.QColor(fill))
                p.setFont(bold if flags & terminal.BOLD else face)
                p.setPen(G.QColor(ink or INK))
                p.drawText(C.QPointF(x, y + ascent), text)
                if flags & terminal.UNDERLINE:
                    p.drawLine(C.QPointF(x, y + b - 2), C.QPointF(x + width * a, y + b - 2))
                x += width * a
            if chosen:
                start, stop = self.columns(row, chosen)
                if stop > start:
                    p.fillRect(
                        C.QRectF(8 + start * a, y, (stop - start) * a, b),
                        G.QColor(83, 234, 214, 80),
                    )
        if self.data["cursor"]:
            x, y = self.data["cursor"]
            box = C.QRectF(8 + x * a, 6 + y * b, a, b)
            if self.hasFocus():
                p.fillRect(box, G.QColor(83, 234, 214, 150))
            else:
                p.setPen(G.QColor(ui.TEAL))
                p.drawRect(box)
        p.end()

    # Selecting and copying

    def cell_at(self, event):
        _, a, b, _ = self.metrics()
        at = event.position()
        return (
            max(0, min(self.data["rows"] - 1, int((at.y() - 6) // b))),
            max(0, min(self.data["cols"], round((at.x() - 8) / a))),
        )

    def span(self):
        if self.anchor is None or self.anchor == self.head:
            return None
        return sorted((self.anchor, self.head))

    def columns(self, row, span):
        (first, start), (last, stop) = span
        if not first <= row <= last:
            return 0, 0
        return (
            start if row == first else 0,
            stop if row == last else self.data["cols"],
        )

    def text(self):
        span = self.span()
        if not span:
            return ""
        result = []
        for row in range(span[0][0], span[1][0] + 1):
            start, stop = self.columns(row, span)
            x = 0
            out = ""
            for text, width, *_ in self.data["lines"][row]:
                if len(text) == width:
                    out += text[max(0, start - x) : max(0, stop - x)]
                elif start <= x < stop:
                    out += text
                x += width
            result.append(out.rstrip())
        return "\n".join(result)

    def mousePressEvent(self, event):
        if not self.data:
            return
        if event.button() == C.Qt.MouseButton.LeftButton:
            self.anchor = self.head = self.cell_at(event)
            self.update()
        elif event.button() == C.Qt.MouseButton.MiddleButton:
            board = W.QApplication.clipboard()
            self.paste(board.text(G.QClipboard.Mode.Selection))

    def mouseMoveEvent(self, event):
        if self.anchor is not None and event.buttons() & C.Qt.MouseButton.LeftButton:
            self.head = self.cell_at(event)
            self.update()

    def contextMenuEvent(self, event):
        menu = W.QMenu(self)
        menu.addAction("Copy", self.copy).setEnabled(bool(self.span()))
        menu.addAction("Paste", self.paste)
        menu.exec(event.globalPos())

    def copy(self):
        if self.text():
            W.QApplication.clipboard().setText(self.text())

    def paste(self, text=None):
        s = self.window_.session
        text = W.QApplication.clipboard().text() if text is None else text
        # Control characters could break out of the paste and act as typing.
        text = "".join(c for c in text if c in "\n\t" or c >= " " and c != "\x7f")
        text = re.sub("[\x80-\x9f]", "", text).replace("\n", "\r")
        if s and text:
            wrap = s.mode(2004)
            s.send(
                b"\x1b[200~" * wrap + text.encode("utf-8", "replace") + b"\x1b[201~" * wrap
            )

    # Typing

    def focusNextPrevChild(self, forward):
        return False

    def event(self, event):
        if event.type() == C.QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().event(event)

    def inputMethodEvent(self, event):
        if self.window_.session and event.commitString():
            self.window_.session.send(event.commitString().encode())
        event.accept()

    def keyPressEvent(self, event):
        s = self.window_.session
        if not s:
            return
        mods = event.modifiers()
        flag = C.Qt.KeyboardModifier
        control, shift, alt = (
            bool(mods & f)
            for f in (flag.ControlModifier, flag.ShiftModifier, flag.AltModifier)
        )
        key = C.Qt.Key
        if control and shift and event.key() in (key.Key_C, key.Key_V):
            self.copy() if event.key() == key.Key_C else self.paste()
            return
        if control and event.key() in (key.Key_Backtab, key.Key_Tab) and shift:
            # Tab belongs to the shell, so keyboard users need another way out.
            self.window_.share.setFocus(C.Qt.FocusReason.BacktabFocusReason)
            return
        try:
            name = key(event.key()).name.removeprefix("Key_")
        except ValueError:
            name = ""
        data = b""
        if name in ARROWS:
            held = 1 + shift + 2 * alt + 4 * control
            if held > 1:
                data = f"\x1b[1;{held}{ARROWS[name]}".encode()
            else:
                data = (b"\x1bO" if s.mode(1) else b"\x1b[") + ARROWS[name].encode()
            alt = False
        elif name in KEYS:
            data = KEYS[name]
        elif control and name == "Space":
            data = b"\0"
        elif control and len(name) == 1 and "A" <= name <= "Z":
            data = bytes([ord(name) - 64])
        elif event.text():
            data = event.text().encode()
        if data:
            self.anchor = self.head = None
            s.send(b"\x1b" * alt + data)
            event.accept()


class Console(W.QWidget):
    sharing = Signal(bool)
    ended = Signal()  # Closing the window took the terminal off the panel

    def __init__(self, sizer, leave):
        """sizer returns the columns and rows to use. leave runs when hidden."""
        super().__init__()
        self.sizer = sizer
        self.leave = leave
        self.session = self.notifier = None
        self.setWindowTitle("Scry88 terminal")
        self.resize(980, 460)
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        bar = W.QFrame()
        bar.setObjectName("header")
        line = W.QHBoxLayout(bar)
        self.share = W.QCheckBox("Show on dashboards")
        self.share.setToolTip(
            "Anyone who can see the panel can read this terminal while it is on."
        )
        self.share.toggled.connect(self.shared)
        line.addWidget(self.share)
        self.keep = W.QCheckBox("Keep showing when this window is closed")
        self.keep.setEnabled(False)
        line.addWidget(self.keep)
        self.lock = None
        self.accepted = False
        self.guard = C.QTimer(self)
        self.guard.timeout.connect(self.follow_lock)
        line.addStretch()
        self.note = ui.label("", "muted")
        self.note.setWordWrap(False)
        line.addWidget(self.note)
        self.again = W.QPushButton("Restart")
        self.again.clicked.connect(self.restart)
        line.addWidget(self.again)
        box.addWidget(bar)
        self.panel_warning = ui.label(
            "A disconnected or stalled panel may keep its last picture. Check the display before leaving it unattended.",
            "muted",
        )
        self.panel_warning.hide()
        box.addWidget(self.panel_warning)
        self.view = View(self)
        box.addWidget(self.view, 1)
        self.setFocusProxy(self.view)
        self.soon = C.QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.timeout.connect(self.show_screen)
        self.rest = C.QTimer(self)
        self.rest.setSingleShot(True)
        self.rest.timeout.connect(lambda: self.notifier and self.notifier.setEnabled(True))
        self.cleanup = C.QTimer(self)
        self.cleanup.setInterval(500)
        self.cleanup.timeout.connect(self.retry_cleanup)
        self.pending_cleanup = None
        self.watch = C.QTimer(self)
        self.watch.timeout.connect(self.check)

    def start(self):
        if self.session:
            return
        self.session = s = Session(*self.sizer())
        s.sharing = self.cleared()
        self.notifier = C.QSocketNotifier(s.fd, C.QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self.ready)
        self.watch.start(1000)
        self.explain()
        self.show_screen()

    def ready(self, *_):
        begun = time.monotonic()
        count = self.session.receive() if self.session else None
        if count is None:
            self.stop("The shell has ended")
            return
        # Endless output may use at most half of one processor core.
        self.notifier.setEnabled(False)
        self.rest.start(round(1000 * (time.monotonic() - begun)))
        if not self.soon.isActive():
            self.soon.start(60)

    def show_screen(self):
        s = self.session
        if not s:
            return
        s.flush()
        if s.dirty:
            s.dirty = False
            data = s.screen()
            self.view.data = {**data, "lines": list(data["lines"])}
            self.view.update()
            if self.pending_cleanup:
                return
            if s.sharing and not self.cleared():
                s.sharing = False
            first = s.token is None
            try:
                s.publish(data)
            except OSError:
                if s.sharing:
                    self.publication_failed(s)
                else:
                    self.defer_cleanup(s)
            else:
                if first and s.sharing:
                    self.explain()

    def publication_failed(self, session):
        # Do not renew a previous screen after losing a newer update.
        session.dirty = True
        try:
            session.revoke()
        except OSError:
            self.defer_cleanup(session)
        self.explain()

    def defer_cleanup(self, session):
        self.pending_cleanup = session.file
        self.cleanup.start()
        self.note.setText("Removal unconfirmed. Retrying. The panel may still show text.")
        self.note.setStyleSheet(f"color: {ui.AMBER}")

    def retry_cleanup(self):
        if not self.pending_cleanup:
            return
        try:
            remove_snapshot(self.pending_cleanup)
        except OSError:
            return
        self.pending_cleanup = None
        self.cleanup.stop()
        if self.session and self.session.sharing:
            self.session.dirty = True
        self.explain()

    def check(self):
        """Follow changes to the widget's size."""
        if self.session:
            self.session.resize(*self.sizer())
            self.show_screen()

    def cleared(self):
        """True only while the terminal may be shown on dashboards."""
        if self.pending_cleanup or not self.share.isChecked():
            return False
        state = self.lock.state()
        if state and self.lock.fresh:
            # Asked each time, so taking the permission back works at once.
            return privacy.terminal_stays(privacy.load())
        # Without any lock service, show it only if the user accepted that.
        return state is False or (
            self.accepted and self.lock.fresh and not self.lock.known
        )

    def follow_lock(self):
        lock = self.lock
        if not lock:
            return
        if lock.ready and not lock.known and not self.accepted:
            self.guard.stop()  # Or it would ask again behind the open question
            self.accepted = self.accept()
            if self.lock:
                self.guard.start(200)
            if not self.accepted:
                self.share.setChecked(False)
                return
        self.apply()

    def accept(self):
        choice = W.QMessageBox.StandardButton
        return (
            W.QMessageBox.question(
                self,
                "Screen lock not detected",
                "Scry88 cannot tell when your screen is locked on this desktop, so the terminal would stay on your panel then. Show it anyway?",
                choice.Yes | choice.Cancel,
                choice.Cancel,
            )
            == choice.Yes
        )

    def shared(self, on):
        self.accepted = False
        if self.lock:
            self.lock.end()
            self.lock = None
        if on:
            self.panel_warning.show()
            self.lock = Lock().begin()
            self.guard.start(200)
        else:
            self.guard.stop()
            self.keep.setChecked(False)
        self.keep.setEnabled(on)
        self.apply()
        self.sharing.emit(on)

    def apply(self):
        s = self.session
        if s:
            clear = self.cleared()
            if clear != s.sharing:
                s.sharing = clear
                s.dirty = True
                self.show_screen()
            elif clear:
                try:
                    s.renew()
                except OSError:
                    self.publication_failed(s)
                    return
            self.explain()

    def explain(self):
        if self.pending_cleanup:
            return
        lock = self.lock
        shown = bool(self.session and self.session.sharing)
        if shown and not self.session.token:
            self.note.setText("Terminal update failed. Retrying…")
            self.note.setStyleSheet(f"color: {ui.AMBER}")
            return
        self.note.setText(
            "Private"
            if not lock
            else "Showing while your screen is locked, as you chose"
            if shown and lock.state()
            else ("Showing on your dashboards" if lock.known else "Showing, also while your screen is locked")
            if shown
            else "Hidden while your screen is locked"
            if lock.state()
            else "Hidden. Cannot tell if your screen is locked"
            if lock.ready
            else "Checking your screen lock…"
        )
        self.note.setStyleSheet(f"color: {ui.AMBER}" if shown else "")

    def stop(self, message=""):
        self.watch.stop()
        self.soon.stop()
        self.rest.stop()
        if self.notifier:
            self.notifier.setEnabled(False)
            self.notifier.deleteLater()
            self.notifier = None
        if self.session:
            if not self.session.close():
                self.defer_cleanup(self.session)
            self.session = None
        # Every new shell starts private.
        self.share.setChecked(False)
        if not self.pending_cleanup:
            self.note.setText(message)

    def allowed(self, action):
        """Ask before ending a program that is still running."""
        if not self.session or not self.session.busy():
            return True
        choice = W.QMessageBox.StandardButton
        return (
            W.QMessageBox.question(
                self,
                "Terminal",
                f"A program is still running in the terminal. {action} and end it?",
                choice.Yes | choice.Cancel,
                choice.Cancel,
            )
            == choice.Yes
        )

    def restart(self):
        if self.allowed("Restart"):
            self.stop()
            self.start()
            self.view.setFocus()

    def closeEvent(self, event):
        event.ignore()
        ended = self.share.isChecked() and not self.keep.isChecked()
        if ended:
            self.share.setChecked(False)
        self.hide()
        if ended:
            self.ended.emit()
        if not self.session:
            self.stop()
        self.leave()
