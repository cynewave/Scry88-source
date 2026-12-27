#!/usr/bin/env python3
"""Show the health of your containers in Scry88.

Scry88 never touches Docker. This separate script asks Docker, with the rights you already
have, and passes on names and states only. Run it yourself, for example once a minute from a
systemd timer. In Scry88, turn on "containers" under Panel, Data from other programs."""

import json
import os
import re
import subprocess
import tempfile
import time


def rows(text):
    found = []
    for line in text.splitlines()[:30]:
        name, _, status = line.partition("\t")
        key = re.sub("[^a-z0-9_-]", "-", name.lower()).strip("-_")[:32]
        if key:
            word = "Unhealthy" if "(unhealthy)" in status else "Healthy" if "(healthy)" in status else "Running" if status.startswith("Up") else "Stopped"
            found.append({"id": key, "name": name[:60], "value": word})
    return found


def main():
    data = {"format": "scry88-data", "version": 1, "producer": "containers", "name": "Containers", "sent": time.time(), "expires": 180}
    try:
        out = subprocess.run(["docker", "ps", "--all", "--format", "{{.Names}}\t{{.Status}}"], capture_output=True, text=True, timeout=20, check=True).stdout
        found = rows(out)
        bad = sum(r["value"] in ("Unhealthy", "Stopped") for r in found)
        data["values"] = [{"id": "total", "name": "Containers", "value": len(found)}, {"id": "bad", "name": "Not healthy or stopped", "value": bad}]
        data["values"] += [r for r in found if r["id"] not in ("total", "bad")]
    except (OSError, subprocess.SubprocessError):
        data["error"] = "Docker did not answer"
    folder = os.environ["XDG_RUNTIME_DIR"]
    for part in ("scry88", "data"):
        # Both folders must be private, or Scry88 refuses them.
        folder = os.path.join(folder, part)
        os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, new = tempfile.mkstemp(dir=folder, prefix=".")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(new, os.path.join(folder, "containers.json"))


if __name__ == "__main__":
    main()
