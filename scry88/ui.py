"""One dark look for every window: colors, style sheet and line icons."""

import html
import re
from functools import lru_cache
from pathlib import Path

from .qt import C, G, W

ICONS = Path(__file__).with_name("icons")
TEAL = "#53ead6"
BLUE = "#93b8ff"
AMBER = "#ffbd63"
VIOLET = "#d3a6ff"
INK = "#e8eef7"
MUTED = "#93a1b5"
FAINT = "#56647a"
BACK = "#0c1119"
SCALE = 1
PANEL = "#121925"
FIELD = "#182131"
LINE = "#26334a"
EDGE = "#5b6f92"  # Around things to fill in or tick. Three times lighter than what is behind it.

# Drawn on a 24 × 24 grid. M/L move and line, O circle, R rounded box, A arc.
SHAPES = {
    "design": "R 3 3 8 10 2 R 13 3 8 6 2 R 3 15 8 6 2 R 13 11 8 10 2",
    "themes": "R 3 5 18 14 3 O 8.5 10 1.6 M 4 18 L 10 13.5 L 13 16 L 16.5 11.5 L 21 16",
    "schedule": "R 3 5 18 16 3 M 3 10 L 21 10 M 8 3 L 8 7 M 16 3 L 16 7",
    "panel": "R 2.5 5 19 11 2 M 8 20 L 16 20 M 12 16 L 12 20",
    "landscape": "R 2.5 7 19 10 2",
    "portrait": "R 7 2.5 10 19 2",
    "gauge": "A 3 4 18 18 -45 270 M 12 13 L 16 9",
    "bar": "R 3 9 18 6 3 M 6 12 L 12 12",
    "graph": "M 3 17 L 8 11 L 12 14 L 20 5 M 3 21 L 21 21",
    "number": "M 9 4 L 7 20 M 17 4 L 15 20 M 4 9 L 20 9 M 3 15 L 19 15",
    "clock": "O 12 12 9 M 12 7 L 12 12 L 15.5 14",
    "date": "R 3 5 18 16 3 M 3 10 L 21 10 M 8 3 L 8 7 M 16 3 L 16 7 M 11 14 L 13 14 L 13 18",
    "datetime": "M 20 9 L 20 7 A 14 5 6 6 0 90 L 6 5 A 3 5 6 6 90 90 L 3 18 A 3 15 6 6 180 90 L 9 21 M 3 10 L 12 10 M 7 3 L 7 7 M 16 3 L 16 7 O 17 16.5 5 M 17 13.8 L 17 16.7 L 19 17.7",
    "text": "M 5 7 L 5 5 L 19 5 L 19 7 M 12 5 L 12 19 M 9 19 L 15 19",
    "video": "R 3 5 18 14 3 M 10 9 L 15 12 L 10 15 L 10 9",
    "photo": "R 3 4 18 16 3 O 9 10 2 M 4 18 L 10 14 L 13 16 L 17 11 L 21 15",
    "terminal": "R 3 4 18 16 3 M 7 9 L 10 12 L 7 15 M 12.5 15.5 L 17 15.5",
    "calendar": "M 4 6 L 20 6 L 20 20 L 4 20 L 4 6 M 4 10 L 20 10 M 8 3 L 8 7 M 16 3 L 16 7 M 8 14 L 9 14 M 12 14 L 13 14 M 16 14 L 17 14",
    "reminders": "M 6 17 L 6 11 A 6 5 12 12 180 -180 L 18 17 M 4 17 L 20 17 M 10 20 L 14 20",
    "cores": "M 7 7 L 17 7 L 17 17 L 7 17 L 7 7 M 10 3 L 10 7 M 14 3 L 14 7 M 10 17 L 10 21 M 14 17 L 14 21 M 3 10 L 7 10 M 3 14 L 7 14 M 17 10 L 21 10 M 17 14 L 21 14",
    "top": "M 4 6 L 20 6 M 4 12 L 15 12 M 4 18 L 10 18",
    "jobs": "R 3 4 18 6 2 M 6 7 L 12 7 R 3 14 18 6 2 M 6 17 L 16 17",
    "world": "O 12 12 8.5 M 3.5 12 L 20.5 12 M 12 3.5 L 8.5 8 L 8.5 16 L 12 20.5 M 12 3.5 L 15.5 8 L 15.5 16 L 12 20.5",
    "countdown": "M 6 3 L 18 3 M 6 21 L 18 21 M 7 3 L 7 7 L 17 17 L 17 21 M 17 3 L 17 7 L 7 17 L 7 21",
    "stopwatch": "O 12 14 7 M 12 14 L 12 10 M 10 3 L 14 3 M 12 3 L 12 7",
    "network": "M 8 20 L 8 5 M 4 9 L 8 5 L 12 9 M 16 4 L 16 19 M 12 15 L 16 19 L 20 15",
    "playing": "O 7 17 2.5 O 17 15 2.5 M 9.5 17 L 9.5 6 L 19.5 4 L 19.5 15",
    "levels": "M 4 20 L 4 13 M 8 20 L 8 7 M 12 20 L 12 10 M 16 20 L 16 4 M 20 20 L 20 14",
    "undo": "M 8 5 L 4 9 L 8 13 M 4 9 L 14 9 A 9 9 10 10 -90 180 M 14 19 L 9 19",
    "redo": "M 16 5 L 20 9 L 16 13 M 20 9 L 10 9 A 5 9 10 10 90 180 M 10 19 L 15 19",
    "lock": "R 5 11 14 10 2 A 8 4 8 12 0 180",
    "unlock": "R 5 11 14 10 2 A 8 3 8 12 20 160",
    "show": "M 2.5 12 L 7 7 L 12 5.5 L 17 7 L 21.5 12 L 17 17 L 12 18.5 L 7 17 L 2.5 12 O 12 12 3",
    "hide": "M 2.5 12 L 7 7 L 12 5.5 L 17 7 L 21.5 12 L 17 17 L 12 18.5 L 7 17 L 2.5 12 M 4 4 L 20 20",
    "copy": "R 8 8 13 13 2 M 16 4 L 5 4 L 4 5 L 4 16",
    "trash": "M 4 7 L 20 7 M 9 7 L 9 4 L 15 4 L 15 7 M 6 7 L 7 21 L 17 21 L 18 7 M 10 11 L 10 17 M 14 11 L 14 17",
    "front": "M 12 20 L 12 8 M 7 13 L 12 8 L 17 13 M 5 4 L 19 4",
    "back": "M 12 4 L 12 16 M 7 11 L 12 16 L 17 11 M 5 20 L 19 20",
    "minus": "M 6 12 L 18 12",
    "plus": "M 6 12 L 18 12 M 12 6 L 12 18",
    "fit": "M 4 9 L 4 4 L 9 4 M 15 4 L 20 4 L 20 9 M 20 15 L 20 20 L 15 20 M 9 20 L 4 20 L 4 15",
    "wallpaper": "R 3 4 18 16 3 O 9 10 2 M 4 18 L 10 14 L 13 16 L 17 11 L 21 15",
    "file": "M 6 3 L 14 3 L 19 8 L 19 21 L 6 21 L 6 3 M 14 3 L 14 8 L 19 8",
    "arrange": "M 4 3 L 4 21 R 7 6 13 4 1 R 7 14 8 4 1",
    "send": "M 5 12 L 19 12 M 13 6 L 19 12 L 13 18",
    "down": "M 6 9.5 L 12 15.5 L 18 9.5",
    "up": "M 6 14.5 L 12 8.5 L 18 14.5",
    "check": "M 5 12.5 L 10 17.5 L 19 7",
}


def outline(name):
    path = G.QPainterPath()
    parts = SHAPES[name].split()
    sizes = {"M": 2, "L": 2, "O": 3, "R": 5, "A": 6}
    while parts:
        kind = parts.pop(0)
        n = [float(parts.pop(0)) for _ in range(sizes[kind])]
        if kind == "M":
            path.moveTo(*n)
        elif kind == "L":
            path.lineTo(*n)
        elif kind == "O":
            path.addEllipse(C.QPointF(n[0], n[1]), n[2], n[2])
        elif kind == "R":
            path.addRoundedRect(n[0], n[1], n[2], n[3], n[4], n[4])
        else:
            box = C.QRectF(*n[:4])
            path.arcMoveTo(box, n[4])
            path.arcTo(box, n[4], n[5])
    return path


def drawing(name, color, size=72, weight=1.8):
    pm = G.QPixmap(size, size)
    pm.fill(C.Qt.GlobalColor.transparent)
    p = G.QPainter(pm)
    p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    pen = G.QPen(G.QColor(color), weight)
    pen.setCapStyle(C.Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(C.Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawPath(outline(name))
    p.end()
    return pm


@lru_cache(maxsize=128)
def icon(name, color=INK, checked=None):
    result = G.QIcon(drawing(name, color))
    mode, state = G.QIcon.Mode, G.QIcon.State
    result.addPixmap(drawing(name, FAINT), mode.Disabled)
    if checked:
        result.addPixmap(drawing(name, checked), mode.Normal, state.On)
    return result


@lru_cache(maxsize=16)
def dot(color):
    pm = G.QPixmap(36, 36)
    pm.fill(C.Qt.GlobalColor.transparent)
    p = G.QPainter(pm)
    p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    p.setPen(C.Qt.PenStyle.NoPen)
    p.setBrush(G.QColor(color))
    p.drawEllipse(8, 8, 20, 20)
    p.end()
    return G.QIcon(pm)


SHEET = """
QWidget { font-size: 13px; }
QToolTip { background: #1d2839; color: %(INK)s; border: 1px solid %(LINE)s; padding: 5px; }
QStatusBar { background: %(PANEL)s; color: %(MUTED)s; }
QStatusBar::item { border: none; }
QLabel#muted, QLabel#hint { color: %(MUTED)s; }
QLabel#title { font-size: 16px; font-weight: 600; }
QLabel#page { font-size: 22px; font-weight: 600; }
QLabel#section { font-weight: 600; }
QLabel#group { font-size: 15px; font-weight: 600; color: %(TEAL)s; }
QToolButton#day { border-color: %(EDGE)s; padding: 4px 3px; font-size: 12px; min-height: 16px; }
QToolButton#day:checked { background: %(TEAL)s; border-color: %(TEAL)s; }
QToolButton#day:focus { border-color: #ffffff; }

QFrame#rail { background: %(PANEL)s; border: none; border-right: 1px solid %(LINE)s; }
QFrame#rail QToolButton { border: none; border-radius: 10px; padding: 8px 2px; color: %(MUTED)s; font-size: 12px; }
QFrame#rail QToolButton:focus { border: 2px solid %(TEAL)s; padding: 6px 0px; }
QFrame#rail QToolButton:hover { background: %(FIELD)s; color: %(INK)s; }
QFrame#rail QToolButton:checked { background: #16323a; color: %(TEAL)s; }
QFrame#header { background: %(PANEL)s; border: none; border-bottom: 1px solid %(LINE)s; }
QFrame#side { background: %(PANEL)s; border: none; }
QFrame#card { background: %(PANEL)s; border: 1px solid %(LINE)s; border-radius: 12px; }

QPushButton { background: #1d283a; color: %(INK)s; border: 1px solid #2d3c55; border-radius: 8px; padding: 6px 13px; }
QPushButton:hover { background: #26344b; border-color: #3b4f6e; }
QPushButton:pressed { background: #162030; }
QPushButton:checked { background: #16323a; border-color: %(TEAL)s; color: %(TEAL)s; }
QPushButton:focus { border-color: %(TEAL)s; }
QPushButton:disabled { background: #141c29; color: %(FAINT)s; border-color: #1f2a3c; }
QPushButton#primary { background: %(TEAL)s; color: #04231f; border-color: %(TEAL)s; font-weight: 600; }
QPushButton#primary:hover { background: #7ff3e4; }
QPushButton#primary:focus { border-color: #ffffff; }
QPushButton#primary:disabled { background: #1d4a47; color: #7fa7a2; border-color: #1d4a47; }
QPushButton#chip { background: transparent; border-color: %(LINE)s; border-radius: 14px; }
QPushButton#chip:hover { background: %(FIELD)s; }
QPushButton::menu-indicator { image: url("%(ICONS)s/down.png"); width: 12px; subcontrol-position: right center; right: 7px; }
QPushButton#menu { padding-right: 24px; }

QToolButton { background: transparent; color: %(INK)s; border: 1px solid transparent; border-radius: 8px; padding: 5px; }
QToolButton:hover { background: #22304a; }
QToolButton:focus { border-color: %(TEAL)s; }
QToolButton:checked { background: %(TEAL)s; color: #04231f; }
QToolButton:checked:focus { border-color: #ffffff; }
QToolButton:disabled { color: %(FAINT)s; }
QToolButton::menu-indicator { image: none; }
QFrame#rail QToolButton#signal { font-size: 11px; padding: 6px 0px; }
QToolButton#kind, QToolButton#look { background: %(FIELD)s; border: 1px solid %(LINE)s; border-radius: 10px; padding: 7px 2px 5px 2px; font-size: 12px; }
QToolButton#look { padding: 4px 1px 3px 1px; }
QToolButton#kind:focus, QToolButton#look:focus { border-color: %(INK)s; }
QToolButton#kind:hover, QToolButton#look:hover { border-color: %(TEAL)s; background: #1d2a3f; }
QToolBar { background: %(PANEL)s; border: none; border-bottom: 1px solid %(LINE)s; padding: 4px 8px; spacing: 4px; }
QToolBar::separator { background: %(LINE)s; width: 1px; margin: 5px 7px; }

QLineEdit, QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit, QComboBox { background: %(FIELD)s; color: %(INK)s; border: 1px solid %(EDGE)s; border-radius: 7px; padding: 4px 8px; min-height: 20px; selection-background-color: #1f6f69; selection-color: #ffffff; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QDateEdit:focus, QComboBox:focus { border-color: %(TEAL)s; }
QLineEdit[bad="true"], QSpinBox[bad="true"], QDoubleSpinBox[bad="true"], QComboBox[bad="true"] { border-color: %(AMBER)s; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QTimeEdit:disabled, QDateEdit:disabled, QComboBox:disabled { color: %(FAINT)s; background: #131b28; border-color: %(LINE)s; }
QComboBox::drop-down, QDateEdit::drop-down { border: none; width: 22px; }
QComboBox::down-arrow, QDateEdit::down-arrow { image: url("%(ICONS)s/down.png"); width: 12px; height: 12px; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QTimeEdit::up-button, QDateEdit::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 19px; border: none; }
QSpinBox::down-button, QDoubleSpinBox::down-button, QTimeEdit::down-button, QDateEdit::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 19px; border: none; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow, QTimeEdit::up-arrow, QDateEdit::up-arrow { image: url("%(ICONS)s/up.png"); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QTimeEdit::down-arrow { image: url("%(ICONS)s/down.png"); width: 10px; height: 10px; }
QCheckBox { spacing: 9px; min-height: 24px; }
QCheckBox::indicator, QListWidget::indicator { width: 18px; height: 18px; border: 1px solid %(EDGE)s; border-radius: 5px; background: %(FIELD)s; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: %(TEAL)s; border-color: %(TEAL)s; image: url("%(ICONS)s/check.png"); }
QCheckBox::indicator:disabled { background: #131b28; border-color: %(LINE)s; }
QCheckBox::indicator:focus { border-color: %(INK)s; }
QCheckBox:disabled { color: %(FAINT)s; }
QSlider:horizontal { min-height: 24px; }
QSlider::groove:horizontal { height: 4px; background: #2a3850; border-radius: 2px; }
QSlider::sub-page:horizontal { background: %(TEAL)s; border-radius: 2px; }
QSlider::handle:horizontal { background: %(INK)s; width: 20px; margin: -8px 0; border-radius: 10px; }
QSlider:focus { border: 1px solid %(TEAL)s; border-radius: 6px; }
QSlider::sub-page:horizontal:disabled, QSlider::handle:horizontal:disabled { background: %(FAINT)s; }

QListWidget, QTableWidget, QTreeWidget { background: #0f1621; color: %(INK)s; border: 1px solid %(LINE)s; border-radius: 9px; outline: none; }
QListWidget:focus, QTableWidget:focus, QTreeWidget:focus { border-color: %(TEAL)s; }
QGraphicsView:focus { border: 1px solid %(TEAL)s; }
QListWidget::item { padding: 5px 7px; border-radius: 6px; }
QListWidget::item:hover, QTreeWidget::item:hover { background: #18222f; }
QListWidget::item:selected, QTableWidget::item:selected, QTreeWidget::item:selected { background: #17403f; color: #ffffff; }
QListWidget#gallery { background: transparent; border: none; }
QListWidget#gallery::item { background: %(PANEL)s; border: 1px solid %(LINE)s; border-radius: 12px; padding: 8px; margin: 5px; }
QListWidget#gallery::item:hover { border-color: #3b4f6e; }
QListWidget#gallery::item:selected { border: 2px solid %(TEAL)s; background: #132a30; }
QHeaderView::section { background: %(PANEL)s; color: %(MUTED)s; border: none; border-bottom: 1px solid %(LINE)s; padding: 7px; }
QTabWidget::pane { border: none; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: %(MUTED)s; padding: 8px 14px; border: none; border-bottom: 2px solid transparent; }
QTabBar::tab:hover { color: %(INK)s; }
QTabBar::tab:focus { background: %(FIELD)s; }
QTabBar::tab:selected { color: %(TEAL)s; border-bottom-color: %(TEAL)s; }
QCalendarWidget QAbstractItemView { background: %(PANEL)s; color: %(INK)s; selection-background-color: %(TEAL)s; selection-color: #04231f; }
QCalendarWidget QWidget#qt_calendar_navigationbar { background: %(FIELD)s; }
QMenu { background: #1a2434; color: %(INK)s; border: 1px solid #2d3c55; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: #26384f; }
QMenu::item:disabled { color: %(FAINT)s; }
QMenu::separator { height: 1px; background: %(LINE)s; margin: 5px 8px; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle { background: #33435e; border-radius: 3px; min-height: 26px; min-width: 26px; }
QScrollBar::handle:hover { background: #466087; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollArea { border: none; background: transparent; }
"""


def app_icon():
    return G.QIcon(str(ICONS / "scry88.png"))


def wordmark(width):
    label = W.QLabel()
    label.setAccessibleName("Scry88")
    label.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
    image = G.QPixmap(str(ICONS / "wordmark.png"))
    image = image.scaledToWidth(width * 2, C.Qt.TransformationMode.SmoothTransformation)
    image.setDevicePixelRatio(2)
    label.setPixmap(image)
    return label


def px(n):
    """A length that grows with the desktop's text size."""
    return round(n * SCALE)


def apply(app):
    """Fusion is part of Qt, so the app looks the same on every desktop."""
    global SCALE
    # The design is drawn for 13 px text. Larger desktop text enlarges it.
    wanted = G.QFontInfo(app.font()).pixelSize() / 13
    SCALE = 1 if wanted < 1.1 else min(1.6, wanted)
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    role, group = G.QPalette.ColorRole, G.QPalette.ColorGroup
    p = G.QPalette()
    for r, color in {
        role.Window: BACK,
        role.WindowText: INK,
        role.Base: "#0f1621",
        role.AlternateBase: PANEL,
        role.Text: INK,
        role.Button: "#1d283a",
        role.ButtonText: INK,
        role.BrightText: "#ffffff",
        role.ToolTipBase: "#1d2839",
        role.ToolTipText: INK,
        role.PlaceholderText: MUTED,
        role.Highlight: "#1f6f69",
        role.HighlightedText: "#ffffff",
        role.Link: TEAL,
        role.Light: "#2b3a53",
        role.Midlight: "#223047",
        role.Mid: LINE,
        role.Dark: "#0a0f16",
        role.Shadow: "#05080c",
    }.items():
        p.setColor(r, G.QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(group.Disabled, r, G.QColor(FAINT))
    app.setPalette(p)
    sheet = SHEET % {**globals(), "ICONS": ICONS.as_posix()}
    app.setStyleSheet(
        re.sub(r"font-size: (\d+)px", lambda m: f"font-size: {px(int(m[1]))}px", sheet)
    )


def tip(text):
    """Words for a tooltip that hold a name. Qt would show some names as markup."""
    return f"<span>{html.escape(text)}</span>" if "<" in text else text


def label(text, name=""):
    result = W.QLabel(text)
    result.setTextFormat(C.Qt.TextFormat.PlainText)
    if name:
        result.setObjectName(name)
    if name in ("hint", "muted"):
        result.setWordWrap(True)
    return result


def app_field(names):
    """Choose a running app or type its name."""
    field = W.QComboBox()
    field.setEditable(True)
    field.lineEdit().setMaxLength(64)
    field.lineEdit().setPlaceholderText("Choose a running app or type its name")
    field.addItems(sorted(names, key=str.casefold))
    return field


def level_field():
    """A reading of any sensor."""
    field = W.QDoubleSpinBox()
    field.setRange(-1000, 1000000)
    field.setDecimals(1)
    return field


def tool(name, tip, fn=None, color=INK):
    """An icon-only button with a spoken name."""
    b = W.QToolButton()
    b.setIcon(icon(name, color))
    b.setIconSize(C.QSize(19, 19))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    if fn:
        b.clicked.connect(lambda: fn())
    return b


def card(title=""):
    """A framed section. Returns the frame and the layout to fill."""
    frame = W.QFrame()
    frame.setObjectName("card")
    body = W.QVBoxLayout(frame)
    body.setContentsMargins(18, 14, 18, 16)
    body.setSpacing(10)
    if title:
        body.addWidget(label(title, "section"))
    return frame, body
