"""Run from checkout: PYTHONPATH=. python3 tools/memory_check.py [movie.mp4]"""

import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scry88 import designer, theme


def rss(pid):
    try:
        for row in Path(f"/proc/{pid}/status").read_text().splitlines():
            if row.startswith("VmRSS:"):
                return int(row.split()[1]) / 1024
    except FileNotFoundError:
        pass
    return 0


app = designer.W.QApplication([])
e = designer.Editor(
    theme.read(os.getenv("SCRY_LAYOUT", "examples/monitor-16.yaml")),
    sys.argv[1] if len(sys.argv) > 1 else None,
)
e.show()
samples = []
seconds = max(2, int(os.environ.get("SCRY_BENCH_SECONDS", 10)))


def sample():
    proc = e.source.proc if e.source else None
    samples.append((rss(os.getpid()), rss(proc.pid) if proc else 0))
    if len(samples) == 4 * seconds:
        for k, name in enumerate(("Editor", "FFmpeg")):
            v = [pair[k] for pair in samples]
            print(
                f"{name} RSS MiB at 2s {v[7]:.1f}, at {seconds}s {v[-1]:.1f}, sampled max {max(v):.1f}"
            )
        e.close()
        app.quit()


timer = designer.C.QTimer()
timer.timeout.connect(sample)
timer.start(250)
app.exec()
