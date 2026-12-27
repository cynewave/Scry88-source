"""Replace several small files as one step, or leave all of them as they were.

Before changing more than one file, a journal records where the old contents are.
If the program or computer stops halfway, recover() puts them back next time."""

import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
from pathlib import Path

PREFIX = ".scry88-"


class RecoveryError(OSError):
    """A save failed and some files could not be put back yet."""


def fingerprint(path):
    """Identify a file's exact contents. None if there is no file.

    A file that exists but cannot be read gets an answer that matches nothing."""
    try:
        with open(path, "rb") as f:
            return digest(f.read(1 << 20))
    except FileNotFoundError:
        return None
    except OSError:
        return "unreadable"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def journals():
    state = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "scry88/saves"


def beside(path, data):
    """Write data to a new file in the same folder and wait until it is on disk."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=PREFIX)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


def settle(folder):
    """Make renames in a folder survive a power cut."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def owner(pid):
    """When a process began, or None if it has ended."""
    try:
        text = Path(f"/proc/{int(pid)}/stat").read_text()
        return int(text.rpartition(")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def commit(files):
    """files maps each path to its new bytes, or None to remove it.

    New contents and copies of the old ones are on disk before anything changes,
    so a full disk is noticed first and undoing needs no more space."""
    files = {Path(path).absolute(): data for path, data in files.items()}
    for path in files:
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(mode):
            raise OSError(f"{path.name} is not a regular file")
    recover(files)
    rows = []
    journal = None
    try:
        for path, data in files.items():
            row = dict(path=path, new=None, old=None)
            rows.append(row)
            if data is not None:
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                row["new"] = beside(path, data)
            if path.exists():
                row["old"] = beside(path, path.read_bytes())
                shutil.copystat(path, row["old"])
            row["wrote"] = digest(data) if data is not None else None
        journal = write_journal(rows)
        try:
            for row in rows:
                if row["new"]:
                    os.replace(row["new"], row["path"])
                else:
                    row["path"].unlink(missing_ok=True)
            for folder in {path.parent for path in files}:
                if folder.is_dir():
                    settle(folder)
            # From here on the new version counts.
            journal.unlink()
            journal = None
        except BaseException as exc:
            stuck = []
            for row in rows:
                try:
                    put_back(row["path"], row["old"], row["wrote"])
                except OSError:
                    stuck.append(row)
            if stuck:
                for row in stuck:
                    # Keep these copies. The journal says where they belong.
                    row["old"] = None
                journal = None
                names = ", ".join(row["path"].name for row in stuck)
                raise RecoveryError(f"{exc}. Could not restore {names}") from exc
            raise
        forget(files)
    finally:
        if journal:
            journal.unlink(missing_ok=True)
        for row in rows:
            for copy in (row["new"], row["old"]):
                if copy:
                    copy.unlink(missing_ok=True)


def put_back(path, old, wrote):
    """Undo one file, unless it is already back or someone has since changed it.

    Return False in the last case."""
    now = fingerprint(path)
    before = fingerprint(old) if old else None
    if now == before:
        return True
    if now != wrote:
        if now == "unreadable" or before == "unreadable":
            raise OSError(f"Cannot read {path.name}")
        return False
    if old and before is None:
        return False
    if old:
        os.replace(old, path)
    else:
        path.unlink(missing_ok=True)
    return True


def write_journal(rows):
    folder = journals()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / (uuid.uuid4().hex + ".json")
    data = dict(
        pid=os.getpid(),
        start=owner(os.getpid()),
        files=[
            dict(
                path=str(row["path"]),
                old=str(row["old"]) if row["old"] else None,
                wrote=row["wrote"],
            )
            for row in rows
        ],
    )
    try:
        with open(path, "x") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        settle(folder)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def read_journal(path):
    with path.open("rb") as f:
        data = json.loads(f.read(1 << 16))
    rows = []
    for row in data["files"]:
        file, old = Path(row["path"]), row["old"] and Path(row["old"])
        if not file.is_absolute() or (
            old and (old.parent != file.parent or not old.name.startswith(PREFIX))
        ):
            raise ValueError("Invalid journal")
        rows.append((file, old, row["wrote"]))
    return data["pid"], data["start"], rows


def pending():
    try:
        return sorted(journals().glob("*.json"))
    except OSError:
        return []


def recover(only=None):
    """Undo saves that stopped halfway. Return names put back and still stuck."""
    fixed, stuck = [], []
    for journal in pending():
        try:
            pid, start, rows = read_journal(journal)
        except (OSError, ValueError, KeyError, TypeError):
            # It was being written, so no file had been changed yet.
            try:
                journal.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        if pid != os.getpid() and start is not None and owner(pid) == start:
            continue
        if only is not None and not any(path in only for path, _, _ in rows):
            continue
        waiting = False
        for path, old, wrote in rows:
            try:
                changed = fingerprint(path) == wrote
                if put_back(path, old, wrote):
                    if changed:
                        fixed.append(path.name)
                    if old:
                        old.unlink(missing_ok=True)
                elif old and old.exists():
                    # Changed since. Keep both, and say where the older one is.
                    stuck.append(f"{path.name} (older copy: {old})")
            except OSError:
                waiting = True
                stuck.append(path.name)
        if not waiting:
            journal.unlink(missing_ok=True)
    return fixed, stuck


def forget(files):
    """A completed save replaces what an earlier, failed one wanted to restore."""
    for journal in pending():
        try:
            pid, _, rows = read_journal(journal)
            if pid != os.getpid() and owner(pid) is not None:
                continue
            if rows and all(path in files for path, _, _ in rows):
                journal.unlink(missing_ok=True)
                for _, old, _ in rows:
                    if old:
                        old.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError):
            continue
