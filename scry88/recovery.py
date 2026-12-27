"""Private, atomic snapshots. A directory lock distinguishes live editors."""

import fcntl
import json
import os
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import clips, media, theme
from .qt import W

LIMIT = 1024 * 1024


def root():
    return (
        Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
        / "scry88/recovery"
    )


class Draft:
    def __init__(self, path=None):
        if path is None:
            root().mkdir(mode=0o700, parents=True, exist_ok=True)
            path = Path(tempfile.mkdtemp(dir=root(), prefix="edit-"))
        self.folder = path
        self.file = path / "draft.json"
        self.fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            raise

    def save(self, doc, path, crop):
        theme.validate(doc)
        data = json.dumps(
            [doc, str(path) if path else None, asdict(crop)],
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
        if len(data) > LIMIT:
            raise ValueError("Recovery draft too large")
        tmp = self.folder / "pending"
        try:
            with os.fdopen(
                os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.file)
            os.fsync(self.fd)
        finally:
            tmp.unlink(missing_ok=True)

    def read(self):
        with self.file.open("rb") as stream:
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("Recovery draft too large")
        doc, path, crop = json.loads(data)
        theme.validate(doc)
        if path is not None and (
            not isinstance(path, str) or not Path(path).is_absolute()
        ):
            raise ValueError("Invalid wallpaper")
        return doc, path, media.Crop(**crop)

    def close(self, discard=False):
        try:
            if discard:
                clips.binding(self.file).unlink(missing_ok=True)
                self.file.unlink(missing_ok=True)
                (self.folder / "pending").unlink(missing_ok=True)
                self.folder.rmdir()
        finally:
            os.close(self.fd)


def offer(editor):
    choice = W.QMessageBox.StandardButton
    for folder in sorted(root().glob("edit-*")):
        try:
            draft = Draft(folder)
        except OSError:
            continue
        discard = False
        try:
            if not draft.file.is_file():
                discard = True
                continue
            # A crash during a write can leave a partial temporary copy.
            (folder / "pending").unlink(missing_ok=True)
            when = datetime.fromtimestamp(draft.file.stat().st_mtime).strftime(
                "%Y-%m-%d %H:%M"
            )
            try:
                doc, path, crop = draft.read()
            except (ValueError, TypeError, OSError, RecursionError, OverflowError):
                discard = (
                    W.QMessageBox.question(
                        editor,
                        "Damaged draft",
                        f"Cannot read the draft from {when}. Discard it?",
                        choice.Discard | choice.Cancel,
                        choice.Cancel,
                    )
                    == choice.Discard
                )
                continue
            reply = W.QMessageBox.question(
                editor,
                "Recover unsaved layout",
                f"Restore the draft from {when} with {len(doc['widgets'])} widgets? Cancel keeps it for later.",
                choice.Yes | choice.Discard | choice.Cancel,
                choice.Yes,
            )
            if reply != choice.Yes:
                discard = reply == choice.Discard
                continue
            source = None
            if path:
                try:
                    source = (
                        editor.source
                        if editor.source and editor.source.path == Path(path)
                        else media.Background(path)
                    )
                except (OSError, ValueError, Image.DecompressionBombError):
                    if (
                        W.QMessageBox.question(
                            editor,
                            "Wallpaper unavailable",
                            "Recover with the base color instead?",
                        )
                        != choice.Yes
                    ):
                        continue
                    crop = media.Crop()
            before = editor.snapshot()
            editor.players.merge(draft.file, doc)
            editor.replace_layout(doc, source, crop)
            editor.record(before)
            editor.draft = draft
            draft = None
            editor.statusBar().showMessage(
                "Draft restored. Use Save as to keep a copy."
            )
            return
        finally:
            if draft is not None:
                draft.close(discard)
