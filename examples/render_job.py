#!/usr/bin/env python3
"""Show a job's progress in Scry88. Copy this file into your own program: it needs only Python.

    python3 render_job.py              a pretend render that finishes
    python3 render_job.py --fail       one that fails
    python3 render_job.py --cancel     one that is cancelled

In Scry88, turn on "studio" under Panel, Data from other programs."""

import json
import os
import sys
import tempfile
import time


class Job:
    """with Job("studio", "render", "Holiday film") as job: job.update(40, "Scene 4 of 10")"""

    def __init__(self, producer, id, name, expires=30):
        self.producer, self.expires = producer, expires
        self.row = {"id": id, "name": name, "state": "waiting", "progress": 0}

    def send(self, **changes):
        self.row.update(changes)
        folder = os.environ["XDG_RUNTIME_DIR"]
        for part in ("scry88", "data"):
            # Both folders must be private, or Scry88 refuses them.
            folder = os.path.join(folder, part)
            os.makedirs(folder, mode=0o700, exist_ok=True)
        data = {
            "format": "scry88-data", "version": 1, "producer": self.producer, "name": self.producer.title(),
            "sent": time.time(), "expires": self.expires, "jobs": [self.row],
        }
        # Write a new file, then swap it in, so that no reader ever sees half of it.
        fd, new = tempfile.mkstemp(dir=folder, prefix=".")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(new, os.path.join(folder, self.producer + ".json"))

    def update(self, progress, detail=""):
        self.send(state="running", progress=progress, detail=detail)

    def __enter__(self):
        self.send(state="running")
        return self

    def __exit__(self, kind, error, trace):
        self.expires = 86400
        if kind is None:
            self.send(state="done", progress=100, detail="")
        elif kind is KeyboardInterrupt:
            self.send(state="cancelled", detail="")
        else:
            self.send(state="failed", detail=str(error)[:80])


def main(args):
    pause = float(os.environ.get("PAUSE", 1))
    with Job("studio", "render", "Holiday film") as job:
        for i in range(1, 11):
            job.update(i * 10 - 5, f"Scene {i} of 10")
            time.sleep(pause)
            if i == 5 and "--fail" in args:
                raise RuntimeError("Out of memory")
            if i == 5 and "--cancel" in args:
                raise KeyboardInterrupt


if __name__ == "__main__":
    main(sys.argv[1:])
