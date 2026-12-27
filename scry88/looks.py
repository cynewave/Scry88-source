"""Named appearance presets. Never save content, media bindings or visibility rules."""

import json

from . import devices, matching, styles, theme
from .qt import W


def path():
    return devices.config() / "scry88/widget-looks.json"


def validate(looks):
    if not isinstance(looks, dict) or len(looks) > 100:
        raise ValueError("Keep up to 100 widget styles.")
    for name, look in looks.items():
        if not name.isprintable() or not name.strip() or len(name) > 64:
            raise ValueError("Use a style name of 1 to 64 visible characters.")
        sample = dict(source="cpu", label="", x=0, y=0, width=300, height=180,
                      accent="#ffffff", opacity=1, background_opacity=1)
        if (not isinstance(look, dict) or look.keys() != matching.style_of(sample).keys()
                or not isinstance(look["style"], dict) or set(look["style"]) != set(matching.STYLE)
                or look["uses"] != {}):
            raise ValueError("Invalid saved widget style.")
        styles.validate(look["style"])
        matching.dress(sample, look, {})
        theme.validate(dict(version=1, rotation=0, background="#000000", widgets=[sample]))
    return looks


def load():
    try:
        with path().open("rb") as f:
            return validate(json.loads(f.read(512 * 1024)))
    except FileNotFoundError:
        return {}


def save(looks):
    devices.save(path(), json.dumps(validate(looks), ensure_ascii=False))


def manage(editor, action):
    try:
        looks = load()
        if action == "Save":
            name, ok = W.QInputDialog.getText(editor, "Save widget style", "Name")
            if not ok:
                return
            name = name.strip()
            if name in looks and W.QMessageBox.question(
                editor, "Save widget style", "Replace the existing style?",
                W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.Cancel,
                W.QMessageBox.StandardButton.Cancel) != W.QMessageBox.StandardButton.Yes:
                return
            looks[name] = matching.style_of(editor.selected()[0]) | {"uses": {}}
        else:
            if not looks:
                editor.statusBar().showMessage("Select a widget and choose Save widget style first.")
                return
            name, ok = W.QInputDialog.getItem(editor, action + " widget style", "Style",
                                              sorted(looks, key=str.casefold), 0, False)
            if not ok:
                return
            if action == "Apply":
                editor.edit_selection(lambda items: [matching.dress(w, looks[name], {}) for w in items])
                return
            del looks[name]
        save(looks)
        editor.statusBar().showMessage("Saved widget styles updated.")
    except (ValueError, OSError, TypeError, RecursionError, KeyError) as exc:
        W.QMessageBox.warning(editor, "Widget styles", str(exc))
