"""Exercise the installed Debian build under a disposable GNOME Wayland session."""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, "/usr/lib/scry88")
from scry88.application import Workspace
from scry88.qt import C, W


def wait(condition):
    until = time.monotonic() + 12
    while not condition():
        app.processEvents()
        if time.monotonic() > until:
            raise RuntimeError("Timed out waiting for " + str(condition))
        time.sleep(0.025)


if __name__ == "__main__":
    assert os.environ["XDG_CURRENT_DESKTOP"] == "GNOME"
    app = W.QApplication([])
    assert app.platformName() == "wayland"
    app.setQuitOnLastWindowClosed(False)
    root = Path("/usr/share/scry88/examples")
    workspace = Workspace()
    workspace.reveal("design", root / "portrait-16.yaml")
    wait(lambda: workspace.windowHandle().isExposed())
    assert len(workspace.editor.tiles) == 16 and not workspace.grab().isNull()
    workspace.reveal("playback")
    assert workspace.playback.isVisible()
    workspace.reveal("manager")
    w = workspace.manager
    assert not w.icon.isSystemTrayAvailable()
    assert w.isVisible()
    print("PASS unified Wayland workspace and 16-widget layout")
    assert not w.outputs.currentData()
    print("PASS GNOME manager without a tray host")
    w.path.setText(str(root / "day.scryprofile"))
    w.start_button.click()
    wait(lambda: w.child.state() == C.QProcess.ProcessState.Running)
    wait(lambda: "Stopped" not in w.status.text() and "Starting" not in w.status.text())
    assert w.child.state() == C.QProcess.ProcessState.Running, w.status.text()
    print("PASS simulator", w.status.text())
    w.reload_button.click()
    w.stop_button.click()
    wait(lambda: w.child.state() == C.QProcess.ProcessState.NotRunning)
    assert w.status.text() == "Stopped", w.status.text()
    workspace.close()
    assert w.quitting
    print("PASS stop and close")
