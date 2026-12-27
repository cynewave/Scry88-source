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


def pixmap(im):
    rgb = im.mode == "RGB"
    raw = im.tobytes()
    fmt = G.QImage.Format.Format_RGB888 if rgb else G.QImage.Format.Format_RGBA8888
    return G.QPixmap.fromImage(
        G.QImage(raw, im.width, im.height, im.width * (3 if rgb else 4), fmt)
    )
