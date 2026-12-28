import gc

try:
    from PySide6 import QtCore as C
    from PySide6 import QtGui as G
    from PySide6 import QtWidgets as W
except ImportError:
    from PyQt6 import QtCore as C
    from PyQt6 import QtGui as G
    from PyQt6 import QtWidgets as W

Signal = getattr(C, "Signal", None) or C.pyqtSignal

__all__ = ["C", "G", "Signal", "W", "pixmap"]


class MessageBox(W.QMessageBox):
    """Always plain text. Qt would otherwise show names from shared files as markup."""

    def __init__(self, *args):
        super().__init__(*args)
        self.setTextFormat(C.Qt.TextFormat.PlainText)

    def setInformativeText(self, text):
        super().setInformativeText(text)
        for part in self.findChildren(W.QLabel):
            part.setTextFormat(C.Qt.TextFormat.PlainText)

    @classmethod
    def ask(cls, icon, parent, title, text, buttons, default):
        box = cls(icon, title, text, buttons, parent)
        if default is not None:
            box.setDefaultButton(default)
        answer = cls.StandardButton(box.exec())
        box.deleteLater()
        return answer

    @staticmethod
    def question(parent, title, text, buttons=None, default=None):
        box = W.QMessageBox
        return box.ask(box.Icon.Question, parent, title, text, buttons or box.StandardButton.Yes | box.StandardButton.No, default)

    @staticmethod
    def information(parent, title, text):
        box = W.QMessageBox
        return box.ask(box.Icon.Information, parent, title, text, box.StandardButton.Ok, None)

    @staticmethod
    def warning(parent, title, text):
        box = W.QMessageBox
        return box.ask(box.Icon.Warning, parent, title, text, box.StandardButton.Ok, None)


W.QMessageBox = MessageBox


class Cleaner(C.QObject):
    """Runs Python's garbage collector in the window's thread only.

    By itself it starts in whichever thread happens to run, such as the one that reads
    sensors. If it then deletes parts of a closed window, that thread and the window
    can wait for each other's locks forever."""

    def __init__(self, parent):
        super().__init__(parent)
        self.turns = 0
        gc.disable()
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.clean)
        self.timer.start(2000)

    def clean(self):
        # Like Python itself: nothing until enough is new, and old objects less often.
        if gc.get_count()[0] > gc.get_threshold()[0]:
            self.turns += 1
            gc.collect(2 if self.turns % 15 == 0 else 1 if self.turns % 5 == 0 else 0)


class Application(W.QApplication):
    def __init__(self, *args):
        super().__init__(*args)
        self.cleaner = Cleaner(self)


W.QApplication = Application


def pixmap(im):
    rgb = im.mode == "RGB"
    raw = im.tobytes()
    fmt = G.QImage.Format.Format_RGB888 if rgb else G.QImage.Format.Format_RGBA8888
    return G.QPixmap.fromImage(
        G.QImage(raw, im.width, im.height, im.width * (3 if rgb else 4), fmt)
    )
