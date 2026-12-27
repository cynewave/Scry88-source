"""Jump to existing settings without changing their values."""

from .qt import C, G, W


def entries(parent, tabs=None):
    pages = [(None, parent, "Panel")] if tabs is None else [
        (i, tabs.widget(i).widget(), tabs.tabText(i)) for i in range(tabs.count()) if tabs.isTabVisible(i)]
    for index, page, title in pages:
        for field in page.findChildren(W.QWidget):
            if field.isHidden() or not field.isVisibleTo(page):
                continue
            name = field.accessibleName()
            if isinstance(field, (W.QCheckBox, W.QPushButton, W.QRadioButton)):
                name = name or field.text()
            elif isinstance(field, W.QLabel):
                if tabs is None and field.objectName() != "section":
                    continue
                if tabs is not None and not isinstance(field.parentWidget().layout(), W.QFormLayout):
                    continue
                name = field.text()
                layout = field.parentWidget().layout()
                if isinstance(layout, W.QFormLayout):
                    row, role = layout.getWidgetPosition(field)
                    if role == W.QFormLayout.ItemRole.LabelRole:
                        item = layout.itemAt(row, W.QFormLayout.ItemRole.FieldRole)
                        if item and item.widget():
                            field = item.widget()
            if name and len(name) <= 75 and name != "Find setting…":
                yield title + "  ›  " + name.replace("&", ""), index, field


def choose(parent, tabs=None):
    unique = {}
    for name, index, field in entries(parent, tabs):
        unique.setdefault((index, name), (name, index, field))
    options = list(unique.values())
    dialog = W.QDialog(parent)
    dialog.setWindowTitle("Find setting")
    dialog.resize(430, 400)
    box = W.QVBoxLayout(dialog)
    query = W.QLineEdit()
    query.setPlaceholderText("Search settings…")
    query.setAccessibleName("Search settings")
    box.addWidget(query)
    found = W.QListWidget()
    found.setAccessibleName("Matching settings")
    box.addWidget(found)
    found.addItems([title for title, _, _ in options])

    def search(text):
        words = text.casefold().split()
        first = -1
        for i, (title, _, _) in enumerate(options):
            hit = all(word in title.casefold() for word in words)
            found.item(i).setHidden(not hit)
            if hit and first < 0:
                first = i
        found.setCurrentRow(first)

    search("")
    query.textChanged.connect(search)
    query.returnPressed.connect(lambda: dialog.accept() if found.currentRow() >= 0 else None)
    down = G.QShortcut(G.QKeySequence("Down"), query)
    down.setContext(C.Qt.ShortcutContext.WidgetShortcut)
    down.activated.connect(found.setFocus)
    found.itemActivated.connect(lambda *_: dialog.accept())
    if dialog.exec() and found.currentRow() >= 0:
        _, index, target = options[found.currentRow()]
        if tabs is not None:
            tabs.setCurrentIndex(index)
        target.setFocus(C.Qt.FocusReason.ShortcutFocusReason)
        area = target.parentWidget()
        while area and not isinstance(area, W.QScrollArea):
            area = area.parentWidget()
        if area:
            area.ensureWidgetVisible(target, 30, 80)
        if not target.hasFocus():
            W.QToolTip.showText(target.mapToGlobal(target.rect().center()), "Selected setting", target)
    dialog.deleteLater()


def button(parent, tabs=None):
    b = W.QPushButton("Find setting…")
    b.setToolTip("Search settings (Ctrl+F)")
    b.setAutoDefault(False)
    b.clicked.connect(lambda: choose(parent, tabs))
    shortcut = G.QShortcut(G.QKeySequence("Ctrl+F"), b)
    shortcut.activated.connect(b.click)
    return b
