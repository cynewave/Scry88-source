"""Scry88 visual editor. The simulator never claims the display."""

import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from PIL import Image

from . import typefaces
from . import arrange, backup, clips, clocks, grid, matching, health, media, orient, panels, recovery, render, safety, sensors, store, styles, theme, ui, units
from .dialogs import Browser, Framing, conflict, named
from .qt import C, G, W, pixmap
from . import widgetbox, widgetfile, wizard
from .wizard import Wizard


class Tile(W.QGraphicsItem):
    def __init__(self, window, w):
        super().__init__()
        self.widget = w
        self.window = window
        self.cache = None
        self.key = None
        self.resize_corner = None
        flag = W.QGraphicsItem.GraphicsItemFlag
        self.setFlags(flag.ItemIsSelectable | flag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setPos(w["x"], w["y"])

    def boundingRect(self):
        return C.QRectF(0, 0, self.widget["width"], self.widget["height"])

    def pixmap(self):
        w = self.widget
        key = (
            w["width"],
            w["height"],
            w["accent"],
            w["opacity"],
            w["background_opacity"],
            w["label"],
            w["source"],
            w.get("clock"),
            w.get("paper"),
            w.get("paper_crop"),
            id(self.window.players.papers.get(w.get("paper"))),
            typefaces.key(typefaces.inherit(w, self.window.doc)),
            self.window.values.get(w["source"]),
            tuple(w.get("style", {}).items()),
            self.window.values.get("_history", {}).get(w["source"])
            if w.get("style", {}).get("kind") == "graph"
            else None,
        )
        if self.cache is not None and key == self.key:
            return self.cache
        self.cache = None
        pm = pixmap(render.tile(typefaces.inherit(w, self.window.doc), self.window.values))
        # Cache at most ~7 MiB total. Large overlapping layers are painted on demand.
        if (
            sum(
                t.widget["width"] * t.widget["height"]
                for t in self.window.tiles
                if t.isVisible()
            )
            <= 1843200
        ):
            self.cache = pm
            self.key = key
        return pm

    def mouseDoubleClickEvent(self, event):
        if self.widget["source"] == "terminal":
            self.window.open_terminal()
        else:
            super().mouseDoubleClickEvent(event)

    def paint(self, painter, option, widget=None):
        painter.drawPixmap(0, 0, self.pixmap())
        if self.widget["source"] == "terminal" and not isinstance(self.window.values.get("terminal"), dict):
            self.placeholder(painter)
        if self.isSelected():
            r = self.boundingRect()
            pen = G.QPen(G.QColor("#53ead6"), 2)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawRect(r.adjusted(1, 1, -1, -1))
            if self.window.current() is not self:
                return
            side = self.handle()
            for x in (0, r.width() - side):
                for y in (0, r.height() - side):
                    painter.fillRect(C.QRectF(x, y, side, side), G.QColor("#53ead6"))

    def placeholder(self, painter):
        """The panel shows nothing here until a terminal is shared. Say so, only in the designer."""
        r = self.boundingRect()
        painter.save()
        painter.setPen(G.QPen(G.QColor("#7ee787"), 2, C.Qt.PenStyle.DashLine))
        painter.setBrush(G.QColor(5, 10, 20, 215))
        painter.drawRect(r.adjusted(2, 2, -2, -2))
        face = painter.font()
        face.setPixelSize(max(11, min(28, int(min(r.width() / 16, r.height() / 5)))))
        painter.setFont(face)
        flags = C.Qt.AlignmentFlag.AlignCenter.value | C.Qt.TextFlag.TextWordWrap.value
        painter.drawText(r.adjusted(10, 10, -10, -10), flags,
                         "Terminal not shared\nDouble-click to open it, then check Show on dashboards")
        painter.restore()

    def handle(self):
        return min(30, 10 / max(0.1, self.window.view.transform().m11()))

    def corner(self, p):
        if self.window.current() is not self:
            return None
        r = self.boundingRect()
        h = self.handle()
        if min(p.x(), r.width() - p.x()) <= h and min(p.y(), r.height() - p.y()) <= h:
            return p.x() < h, p.y() < h

    def hoverMoveEvent(self, event):
        c = self.corner(event.pos())
        self.setCursor(
            C.Qt.CursorShape.SizeAllCursor
            if c is None
            else C.Qt.CursorShape.SizeFDiagCursor
            if c[0] == c[1]
            else C.Qt.CursorShape.SizeBDiagCursor
        )

    def itemChange(self, kind, value):
        if kind == self.GraphicsItemChange.ItemPositionChange:
            w = self.widget
            for i, (p, dim, v) in enumerate(
                [("x", "width", value.x()), ("y", "height", value.y())]
            ):
                limit = self.window.size_px[i]
                w[p] = max(0, min(limit - w[dim], round(v)))
            return C.QPointF(w["x"], w["y"])
        return super().itemChange(kind, value)

    def mousePressEvent(self, event):
        event.accept()
        editor = self.window
        row = editor.tiles.index(self)
        modifiers = C.Qt.KeyboardModifier
        toggle = event.modifiers() & (
            modifiers.ControlModifier | modifiers.ShiftModifier
        )
        corner = self.corner(event.pos())
        if corner is not None:
            toggle = False
        if toggle:
            editor.select(editor.rows ^ editor.expand({row}))
        elif row not in editor.rows:
            editor.select({row})
        self.before = None
        if toggle or not editor.movable():
            return
        self.before = editor.snapshot()
        self.resize_corner = corner
        self.start = self.widget.copy()
        self.anchor = event.scenePos()
        editor.show_grid(True)

    def mouseMoveEvent(self, event):
        if self.before is None:
            return
        delta = event.scenePos() - self.anchor
        if self.resize_corner is None:
            self.window.drag(self.before[0], delta, event)
            return
        self.prepareGeometryChange()
        (box,) = arrange.resized(
            [self.start],
            self.window.size_px,
            self.resize_corner,
            self.window.stretch([self.start], self.resize_corner, delta, event),
            bool(event.modifiers() & C.Qt.KeyboardModifier.ShiftModifier),
        )
        self.widget.update(box)
        self.cache = self.key = None
        self.setPos(self.widget["x"], self.widget["y"])
        self.update()
        self.window.inspect()

    def mouseReleaseEvent(self, event):
        if self.before is None:
            return
        self.resize_corner = None
        self.window.show_grid()
        self.window.record(self.before)
        self.before = None
        self.window.inspect()


class Editor(W.QMainWindow):
    def __init__(self, doc, wall=None, crop=media.Crop()):
        super().__init__()
        self.layout_path = ""
        # What the open file held when last read or saved, and its latest state.
        self.disk = self.stamp = None
        self.outside = False
        self.small = False
        self.players = clips.Players()
        self.on_terminal = None
        self.on_swaps = None
        self.video_timer = C.QTimer(self)
        self.video_timer.timeout.connect(self.video_tick)
        self.setWindowTitle("Scry88")
        self.resize(1180, 760)
        self.scene = W.QGraphicsScene(self)
        self.view = panels.Canvas(self.scene, self)
        self.view.installEventFilter(self)
        self.view.setBackgroundBrush(G.QColor("#080c12"))
        self.view.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform)
        self.zoom = None
        self.sensors = render.Sensors()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self._closed = False
        self.browsing = False
        self.values = {}
        self.history = styles.History()
        self.pending_source = None
        self.draft_graph = None
        self.busy = False
        self.source = None
        self.wall = None
        self.crop = media.Crop()
        self.fading = None
        self.controls = {}
        self.draft = None
        self.autosave = C.QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.timeout.connect(self.save_draft)
        self.undo_stack = []
        self.redo_stack = []
        self.dated = None
        self.on_apply = self.on_themes = self.on_restored = self.on_swapped = self.on_try = None
        self.canvas = grid.load()
        self.original = None
        self.copied = None
        self.widget_clipboard = None
        panels.assemble(self)
        self.list.itemSelectionChanged.connect(self.list_changed)
        self.scene.selectionChanged.connect(self.scene_changed)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.motion = C.QTimer(self)
        self.motion.timeout.connect(self.tick)
        self.load_doc(doc)
        if wall:
            self.set_wall(media.Background(wall), crop)
        self.original = self.snapshot()
        self.show_state()
        C.QTimer.singleShot(0, self.fit)

    def fit(self):
        if self.zoom:
            self.view.setTransform(G.QTransform.fromScale(self.zoom, self.zoom))
        else:
            self.view.fitInView(
                self.scene.sceneRect().adjusted(-8, -8, 8, 8),
                C.Qt.AspectRatioMode.KeepAspectRatio,
            )
        self.zoom_label.setText(f"{round(self.view.transform().m11() * 100)}%")
        if hasattr(self, "rows") and not self.busy:
            self.update_grips()

    def set_zoom(self, factor):
        """Fixed scale, or None to fit the whole dashboard in the window."""
        self.zoom = factor and max(0.1, min(4, factor))
        self.fit()

    def zoom_by(self, step):
        self.set_zoom(self.view.transform().m11() * step)
        if self.rows:
            self.view.centerOn(self.tiles[min(self.rows)])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def show_state(self):
        """Name and saved state in the header."""
        if self.original is None:
            return
        self.name.setText(Path(self.layout_path).stem if self.layout_path else "New dashboard")
        self.name.setToolTip(ui.tip(self.layout_path))
        changed = self.original != (
            self.doc,
            self.source.path if self.source else None,
            self.crop,
        )
        self.state.setText(
            "Changed elsewhere"
            if self.outside
            else "Unsaved"
            if changed
            else "Saved"
            if self.layout_path
            else ""
        )
        self.state.setToolTip(
            "Another program changed this file. Save to choose which version to keep."
            if self.outside
            else ""
        )
        self.state.setStyleSheet(
            f"color: {ui.AMBER if changed or self.outside else ui.MUTED}"
        )
        self.actions_by_name["Undo"].setEnabled(bool(self.undo_stack))
        self.actions_by_name["Redo"].setEnabled(bool(self.redo_stack))
        for name in ("Move and zoom…", "Remove wallpaper"):
            self.actions_by_name[name].setEnabled(bool(self.source))
        self.fade.show_value(round(self.doc.get("wallpaper_opacity", 1) * 100), bool(self.source))

    def snapshot(self):
        return deepcopy(self.doc), self.source.path if self.source else None, self.crop

    def record(self, before):
        if matching.settle(self.doc, before[0]):
            self.load_doc(self.doc, set(self.rows))
        if before != (self.doc, self.source.path if self.source else None, self.crop):
            self.undo_stack.append(before)
            self.undo_stack = self.undo_stack[-40:]
            self.redo_stack.clear()
            self.schedule_draft()
        self.show_state()

    def schedule_draft(self):
        if not self.autosave.isActive():
            self.autosave.start(2000)

    def save_draft(self):
        state = (self.doc, self.source.path if self.source else None, self.crop)
        if state == self.original:
            self.clear_draft()
            return
        try:
            if self.draft is None:
                self.draft = recovery.Draft()
            self.draft.save(*state)
            clips.save(self.draft.file, self.doc, self.players.paths)
            self.statusBar().showMessage("Recovery draft saved locally.", 2500)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(
                f"Autosave failed. Save a copy manually. {exc}"
            )
            self.autosave.start(15000)

    def clear_draft(self):
        self.autosave.stop()
        if self.draft:
            draft, self.draft = self.draft, None
            try:
                draft.close(True)
            except OSError as exc:
                self.statusBar().showMessage(f"Could not remove recovery draft. {exc}")

    def restore(self, old, new):
        if not old:
            return
        doc, path, crop = old[-1]
        try:
            source = (
                self.source
                if path == (self.source.path if self.source else None)
                else media.wallpaper(path)
                if path
                else None
            )
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            self.statusBar().showMessage(str(exc))
            return
        new.append(self.snapshot())
        old.pop()
        row = self.list.currentRow()
        self.replace_layout(doc, source, crop, row)
        self.schedule_draft()
        self.show_state()

    def replace_layout(self, doc, source, crop, row=0):
        self.motion.stop()
        if self.source and self.source is not source:
            self.source.close()
        self.source = None
        self.wall = self.last_frame = None
        self.crop = media.Crop()
        self.load_doc(doc, row)
        if source:
            self.set_wall(source, crop)

    def turn(self, rotation):
        """Switch orientation. Going straight back restores the exact layout."""
        if rotation == self.doc["rotation"]:
            return
        before = self.snapshot()
        doc, fresh = orient.pair(self.doc, rotation)
        source = self.source
        crop = self.crop
        if orient.landscape(rotation) != orient.landscape(self.doc["rotation"]):
            if "other" in doc:
                crop = media.Crop(**doc["other"])
            if self.source:
                from . import onboard
                for name in onboard.SCENES:
                    if self.source.path == onboard.artwork(name, self.doc["rotation"]):
                        try:
                            source = media.Background(onboard.artwork(name, rotation), still_only=True)
                        except (OSError, ValueError) as exc:
                            self.statusBar().showMessage(f"Could not switch wallpaper. {exc}")
                            return
                        if "other" not in doc:
                            crop = media.Crop()
                        break
                doc["other"] = dict(zoom=self.crop.zoom, x=self.crop.x, y=self.crop.y)
        crowded = grid.overlaps(self.doc["widgets"])
        self.replace_layout(doc, source, crop, set(self.rows))
        # Widgets added since then go where there is room, beside the ones already arranged.
        if fresh and len(fresh) < len(doc["widgets"]):
            for w in fresh:
                arranged = [v for v in doc["widgets"] if v is not w and v not in fresh[fresh.index(w):]]
                if not w.get("hidden") and "group" not in w and grid.overlaps([w, *(v for v in arranged if not v.get("hidden"))]) > grid.overlaps([v for v in arranged if not v.get("hidden")]):
                    others = [v for v in doc["widgets"] if v is not w]
                    self.doc = {**doc, "widgets": others}
                    self.place(w)
                    self.doc = doc
            self.load_doc(doc, set(self.rows))
        self.record(before)
        self.statusBar().showMessage(
            "Some widgets now overlap. Move them, or undo with Ctrl+Z."
            if grid.overlaps(doc["widgets"]) > crowded
            else f"{orient.NAMES[rotation]}. Choose Send to panel to show it."
        )

    def arrange_again(self):
        """Throw away this side's arrangement and derive it from the other one."""
        if not any("other" in w for w in self.doc["widgets"]):
            self.statusBar().showMessage("This is the only side you have arranged so far.")
            return
        before = self.snapshot()
        now = self.doc["rotation"]
        back = orient.turn(self.doc, (now + 90) % 180)
        for w in back["widgets"]:
            w.pop("other", None)
        doc, _ = orient.pair(back, now)
        self.replace_layout(doc, self.source, self.crop, set(self.rows))
        self.record(before)
        self.statusBar().showMessage("Arranged again. Ctrl+Z puts your own arrangement back.")

    def backups(self):
        from . import history

        root = backup.root_for(self.layout_path) if self.layout_path else None
        if root is None or not root.is_file():
            self.statusBar().showMessage("Save this dashboard first. Backups are made from saved files.")
            return
        history.Backups(self, root, self.on_restored or self.restored, self.sensors).exec()

    def restored(self, names):
        """Show files that were put back, unless there are edits to keep here."""
        if self.layout_path and Path(self.layout_path).name in names and self.original == self.snapshot():
            self.reload_file()
        else:
            self.stamp = None
            self.watch_file()

    def checkup(self):
        from . import history

        name = Path(self.layout_path).name if self.layout_path else "dashboard.yaml"
        root = backup.root_for(self.layout_path) if self.layout_path else Path(name)
        # Check what is open here, also when it is not saved yet.
        wall = media.packed(self.source.path, self.crop) if self.source else None
        links = {"wallpaper": wall, "clips": clips.packed(self.doc, self.players.paths)}
        whole = backup.current(root) if self.layout_path else None
        version = backup.Version(
            0, "", "", whole.root if whole else name,
            (whole.files if whole else {}) | {name: theme.encode(self.doc).decode()},
            (whole.links if whole else {}) | {name: {k: v.decode() for k, v in links.items() if v}},
        )
        history.Checkup(self, version, root, self.sensors.names, self.values, self.on_swapped or (lambda: None)).exec()

    def problems(self):
        """How many things in the open dashboard cannot work, without opening media."""
        return sum(i.level == "problem" for i in health.look("", self.doc, self.sensors.names, self.values))

    def themes(self):
        if self.on_themes:
            self.on_themes()
            return
        from .library import ThemeManager

        dialog = ThemeManager(self)
        dialog.exec()
        dialog.deleteLater()

    def undo(self):
        self.restore(self.undo_stack, self.redo_stack)

    def redo(self):
        self.restore(self.redo_stack, self.undo_stack)

    def load_doc(self, doc, row=0):
        self.size_px = theme.validate(doc)
        self.doc = doc
        side = "Landscape" if orient.landscape(doc["rotation"]) else "Portrait"
        self.facing.setProperty("full", side)
        self.facing.setAccessibleName(side + ". Change panel orientation")
        self.set_compact(self.small)
        self.facing.setIcon(ui.icon(side.lower()))
        self.angles[doc["rotation"]].setChecked(True)
        self.busy = True
        self.scene.clear()
        self.scene.setSceneRect(0, 0, *self.size_px)
        self.base = self.scene.addPixmap(
            pixmap(
                self.wall
                if self.wall is not None
                else Image.new("RGB", self.size_px, doc["background"])
            )
        )
        self.lines = grid.Lines(self)
        self.scene.addItem(self.lines)
        self.list.clear()
        self.tiles = []
        for w in doc["widgets"]:
            item = Tile(self, w)
            self.scene.addItem(item)
            self.tiles.append(item)
            item.setVisible(not w.get("hidden", False))
            self.list.addItem(self.caption(w))
        self.guides = []
        for i in range(2):
            pen = G.QPen(G.QColor("#ffbd63"), 0, C.Qt.PenStyle.DashLine)
            guide = self.scene.addLine(
                0, 0, self.size_px[0] if i else 0, 0 if i else self.size_px[1], pen
            )
            guide.hide()
            self.guides.append(guide)
        self.gaps = []
        for i in range(2):
            mark = self.scene.addPath(G.QPainterPath(), G.QPen(G.QColor("#ff7d9c"), 0))
            mark.setZValue(9)
            mark.hide()
            self.gaps.append(mark)
        self.grips = [
            arrange.Grip(self, (x, y)) for x in (True, False) for y in (True, False)
        ]
        for grip in self.grips:
            self.scene.addItem(grip)
        self.outline = self.scene.addRect(
            C.QRectF(), G.QPen(G.QColor("#ffbd63"), 0, C.Qt.PenStyle.DashLine)
        )
        self.outline.setAcceptedMouseButtons(C.Qt.MouseButton.NoButton)
        self.outline.hide()
        self.show_grid()
        self.sync_video()
        self.count.setText(str(len(self.tiles)))
        self.busy = False
        self.refresh()
        self.rows = set()
        self.fit()
        self.select(
            row if isinstance(row, set) else {max(0, min(row, len(self.tiles) - 1))}
        )
        self.hint()

    def hint(self):
        self.statusBar().showMessage(
            "%d × %d   •   %s   •   Ctrl-click to select more"
            % (
                *self.size_px,
                "Arrows move one grid step, Shift+arrows 1 px, hold Alt to drag freely"
                if self.canvas["mode"] == "grid"
                else "Arrows move 1 px, Shift+arrows 10 px",
            )
        )

    def show_grid(self, moving=False):
        """Also clears alignment guides, which only show during a drag."""
        for guide in (*self.guides, *self.gaps):
            guide.hide()
        self.lines.setVisible(self.canvas["mode"] == "grid")
        self.lines.setZValue(5 if moving else 0)
        self.lines.update()

    def placing(self, event):
        free = event.modifiers() & C.Qt.KeyboardModifier.AltModifier
        return "free" if free else self.canvas["mode"]

    def catch(self, axis, edges):
        """Offset to the nearest edge or center of another widget, with its guide."""
        p, d = arrange.AXES[axis]
        limit = self.size_px[axis]
        targets = [0, limit, limit / 2]
        for i, tile in enumerate(self.tiles):
            if i not in self.rows and tile.isVisible():
                w = tile.widget
                targets.extend((w[p], w[p] + w[d], w[p] + w[d] / 2))
        diff, goal = min(
            ((t - e, t) for t in targets for e in edges), key=lambda z: abs(z[0])
        )
        near = abs(diff) <= grid.REACH
        self.guides[axis].setVisible(near)
        if near:
            self.guides[axis].setPos(0 if axis else goal, goal if axis else 0)
        return diff if near else 0

    def beat(self, axis, pos, length, items):
        """Offset to where the gaps beside the dragged widgets are equal, with marks."""
        p, d = arrange.AXES[axis]
        q, e = arrange.AXES[1 - axis]
        low, tall = arrange.extent(items, 1 - axis)
        others = []
        for i, tile in enumerate(self.tiles):
            w = tile.widget
            if i not in self.rows and tile.isVisible() and (w["width"], w["height"]) != self.size_px:
                others.append((w[p], w[p] + w[d], w[q], w[q] + w[e]))
        found = grid.rhythm(axis, (pos, length, low, low + tall), others)
        if not found:
            return 0
        spot, gap, marks = min(found, key=lambda row: abs(row[0] - pos))
        if abs(spot - pos) > grid.REACH:
            return 0
        path = self.gaps[axis].path()
        path.clear()
        middle = low + tall / 2
        for a, b in marks:
            for x1, y1, x2, y2 in ((a, middle, b, middle), (a, middle - 8, a, middle + 8), (b, middle - 8, b, middle + 8)):
                path.moveTo(*((y1, x1) if axis else (x1, y1)))
                path.lineTo(*((y2, x2) if axis else (x2, y2)))
        self.gaps[axis].setPath(path)
        self.gaps[axis].show()
        self.statusBar().showMessage(f"Equal gaps of {gap} px")
        return spot - pos

    def drag(self, doc, delta, event):
        items = [doc["widgets"][i] for i in self.rows]
        offset = list(self.bounds(items, round(delta.x()), round(delta.y())))
        mode = self.placing(event)
        for guide in self.guides:
            guide.hide()
        for axis in range(2):
            start, length = arrange.extent(items, axis)
            pos = start + offset[axis]
            if mode == "grid":
                pos = grid.move(
                    pos,
                    length,
                    self.size_px[axis],
                    self.canvas["step"],
                    self.canvas["gap"],
                )
            elif mode == "guides":
                caught = self.catch(axis, (pos, pos + length / 2, pos + length))
                self.gaps[axis].hide()
                if not self.guides[axis].isVisible():
                    across = [{**w, "y" if axis == 0 else "x": w["y" if axis == 0 else "x"] + (offset[1] if axis == 0 else offset[0])} for w in items]
                    caught = self.beat(axis, pos, length, across)
                pos += caught
            offset[axis] = round(pos - start)
        self.translate(doc, *offset)

    def stretch(self, items, corner, delta, event):
        """Corner movement after snapping the edges being dragged."""
        offset = [round(delta.x()), round(delta.y())]
        mode = self.placing(event)
        for guide in self.guides:
            guide.hide()
        for axis in range(2):
            start, length = arrange.extent(items, axis)
            old, fixed = start + length, start
            if corner[axis]:
                old, fixed = fixed, old
            new = max(0, min(self.size_px[axis], old + offset[axis]))
            if mode == "grid":
                new = grid.edge(
                    new,
                    fixed,
                    self.size_px[axis],
                    self.canvas["step"],
                    self.canvas["gap"],
                    corner[axis],
                )
            elif mode == "guides":
                new += self.catch(axis, (new,))
            offset[axis] = round(new - old)
        return tuple(offset)

    def fit_to_grid(self):
        rows = self.rows if len(self.rows) > 1 else range(len(self.tiles))
        tiles = [
            self.tiles[i]
            for i in rows
            if not self.tiles[i].widget.get("locked")
            and not self.tiles[i].widget.get("hidden")
        ]
        if not tiles:
            return
        before = self.snapshot()
        shown = [w for w in self.doc["widgets"] if not w.get("hidden")]
        crowded = grid.overlaps(shown)
        for t in tiles:
            t.prepareGeometryChange()
            t.widget.update(
                grid.fit(
                    t.widget, self.size_px, self.canvas["step"], self.canvas["gap"]
                )
            )
            t.cache = t.key = None
            t.setPos(t.widget["x"], t.widget["y"])
            t.update()
        self.inspect()
        self.record(before)
        self.statusBar().showMessage(
            "Some widgets now overlap. Undo, then choose a smaller grid."
            if grid.overlaps(shown) > crowded
            else "Widgets fitted to the grid. Ctrl+Z puts them back."
        )

    def sync_video(self):
        self.players.sync(self.doc)
        self.values["_papers"] = self.players.papers
        self.video_tick()

    def video_tick(self):
        last = self.values.get("_clips", {})
        self.values["_clips"] = frames = self.players.frames()
        for tile in self.tiles:
            clip = tile.widget.get("clip")
            if clip and tile.isVisible() and frames.get(clip) is not last.get(clip):
                tile.cache = tile.key = None
                tile.update()
        typing = any(w["source"] == "terminal" for w in self.doc["widgets"])
        if typing:
            screen = self.sensors.terminal.read()
            if screen is not self.values.get("terminal"):
                self.values["terminal"] = screen
                for tile in self.tiles:
                    if tile.widget["source"] == "terminal":
                        tile.update()
        meters = {
            styles.DEFAULTS["meter"] if "meter" not in w["style"] else w["style"]["meter"]
            for w in self.doc["widgets"]
            if w["source"] == "levels" and not w.get("hidden")
        }
        if meters:
            found = self.sensors.levels.read(meters)
            if found != self.values.get("levels"):
                self.values["levels"] = found
                for tile in self.tiles:
                    if tile.widget["source"] == "levels":
                        tile.update()
        else:
            self.values.pop("levels", None)
        pace = (
            round(1000 / media.FPS)
            if self.players.animated or meters
            else 125
            if typing
            else 500
        )
        if not (self.players.animated or self.players.changing or typing or meters):
            self.video_timer.stop()
        elif not self.video_timer.isActive() or self.video_timer.interval() != pace:
            self.video_timer.start(pace)

    def known(self, fingerprint):
        """Remember what the open file holds, as last read or written here."""
        self.disk = fingerprint
        self.stamp = None
        self.outside = False

    def changed_outside(self):
        """True if the open file now holds something this editor never saw."""
        if not self.layout_path:
            return False
        now = store.fingerprint(self.layout_path)
        return now is not None and now != self.disk

    def watch_file(self):
        """Read the file again only when its date or size changes."""
        try:
            info = os.stat(self.layout_path) if self.layout_path else None
        except OSError:
            info = None
        stamp = info and (info.st_ino, info.st_mtime_ns, info.st_size)
        if stamp == self.stamp:
            return
        self.stamp = stamp
        outside = self.changed_outside()
        if outside != self.outside:
            self.outside = outside
            if outside:
                self.statusBar().showMessage(
                    "Another program changed this file. Save to choose which version to keep."
                )
            self.show_state()

    def settle(self, path):
        """Ask before replacing someone else's changes. True means go ahead."""
        if Path(path).resolve() != Path(self.layout_path or ".").resolve():
            return True
        if not self.changed_outside():
            return True
        answer = conflict(
            self, Path(path).name, "If you load it, Undo brings your version back."
        )
        if answer == "theirs":
            self.reload_file()
        return answer == "mine"

    def reload_file(self):
        """Take the file's contents as one step that Undo reverses."""
        path = self.layout_path
        found = store.fingerprint(path)
        doc = theme.read(path)
        file, crop = media.load_binding(path)
        source = self.source
        if not file:
            source = None
        elif not source or str(source.path) != file:
            source = media.wallpaper(file)
        before = self.snapshot()
        self.players.merge(path, doc)
        self.replace_layout(doc, source, crop)
        self.known(found)
        self.original = self.snapshot()
        self.record(before)
        self.statusBar().showMessage(
            "Loaded the changed file. Undo brings your version back."
        )

    def refresh(self):
        self.watch_file()
        if self.pending is not None:
            return
        wanted = (
            None
            if self.browsing
            else {w["source"] for w in self.doc["widgets"] if not w.get("hidden")}
            - set(styles.MEDIA)
        )
        if (
            wanted is not None
            and self.pending_source
            and self.pending_source not in styles.MEDIA
        ):
            wanted.add(self.pending_source)
        if self.browsing:
            self.pending = self.pool.submit(self.sensors.browser_sample)
        else:
            self.pending = self.pool.submit(self.sensors.sample, wanted)
        self.finish_sample()

    def finish_sample(self):
        if self._closed or self.pending is None:
            return
        if not self.pending.done():
            C.QTimer.singleShot(40, self.finish_sample)
            return
        try:
            values = self.pending.result()
        except (OSError, ValueError):
            values = {}
        self.pending = None
        last = self.values
        widgets = [w for w in self.doc["widgets"] if not w.get("hidden")]
        if self.draft_graph:
            widgets = widgets + [
                {"source": self.draft_graph, "style": {"kind": "graph"}}
            ]
        values["_history"] = self.history.update(widgets, values)
        # The video timer compares these to find new pictures.
        values["_clips"] = last.get("_clips", {})
        values["_papers"] = self.players.papers
        players = {w.get("player", "") for w in widgets if w["source"] == "playing"}
        if players:
            values["playing"] = self.sensors.playing.read(players)
        if "levels" in last:
            values["levels"] = last["levels"]
        self.values = values
        for item in self.tiles:
            key = item.widget["source"]
            if values.get(key) != last.get(key) or key in values["_history"]:
                item.update()

    def browser(self):
        self.browsing = True
        self.sensors = render.Sensors()
        self.refresh()
        dialog = Browser(self)
        result = dialog.exec()
        self.browsing = False
        row = dialog.table.currentItem()
        if result == Browser.OPEN_SWAPS and self.on_swaps:
            self.on_swaps()
        elif result and row and not row.isHidden():
            field = self.controls["source"]
            name = row.text(2)
            if field.findData(name) < 0:
                field.addItem(name, name)
            field.setCurrentIndex(field.findData(name))
        dialog.deleteLater()

    @staticmethod
    def caption(w):
        parts = [w["label"] or w["source"].capitalize()]
        if "group" in w:
            parts.append(f"G{w['group']}")
        if w.get("locked"):
            parts.append("Locked")
        if w.get("hidden"):
            parts.append("Hidden")
        elif "visible" in w:
            parts.append("Shows by itself")
        if w.get("private"):
            parts.append("Private")
        return "  ·  ".join(parts)

    def expand(self, rows):
        rows = set(rows).intersection(range(len(self.tiles)))
        groups = {self.tiles[i].widget.get("group") for i in rows} - {None}
        return rows | {
            i for i, t in enumerate(self.tiles) if t.widget.get("group") in groups
        }

    def list_changed(self):
        if self.busy:
            return
        rows = {self.list.row(x) for x in self.list.selectedItems()}
        if (
            rows < self.rows
            and W.QApplication.keyboardModifiers()
            & C.Qt.KeyboardModifier.ControlModifier
        ):
            rows -= self.expand(self.rows - rows)
        self.select(rows)

    def scene_changed(self):
        if not self.busy:
            self.select({i for i, t in enumerate(self.tiles) if t.isSelected()})

    def select(self, rows):
        if self.busy:
            return
        self.busy = True
        self.rows = self.expand({rows} if isinstance(rows, int) else rows)
        if self.list.currentRow() not in self.rows:
            self.list.setCurrentRow(
                min(self.rows, default=-1), C.QItemSelectionModel.SelectionFlag.NoUpdate
            )
        for i, t in enumerate(self.tiles):
            self.list.item(i).setSelected(i in self.rows)
            t.setSelected(i in self.rows and t.isVisible())
            t.update()
        self.busy = False
        self.inspect()

    def selected(self):
        return [self.tiles[i].widget for i in sorted(self.rows)]

    def editable(self):
        return bool(self.rows) and not any(w.get("locked") for w in self.selected())

    def movable(self):
        return self.editable() and not any(w.get("hidden") for w in self.selected())

    def current(self):
        if len(self.rows) == 1 and self.movable():
            return self.tiles[next(iter(self.rows))]

    def inspect(self):
        if self.busy:
            return
        item = self.current()
        self.busy = True
        selected = self.selected()
        self.update_grips()
        count = len(arrange.units(selected)) if self.movable() else 0
        for action, minimum in self.arrange_actions:
            action.setEnabled(count >= minimum)
        self.group_button.setEnabled(self.editable() and len(selected) > 1)
        self.ungroup_button.setEnabled(
            self.editable() and any("group" in w for w in selected)
        )
        for key, button, on, off in [
            ("locked", self.lock_button, "Unlock", "Lock"),
            ("hidden", self.hide_button, "Show", "Hide"),
        ]:
            button.setEnabled(bool(selected))
            active = any(w.get(key) for w in selected)
            for change in (button.setText, button.setToolTip, button.setAccessibleName):
                change(on if active else off)
            symbol = ("lock", "unlock") if key == "locked" else ("hide", "show")
            button.setIcon(ui.icon(symbol[not active], ui.AMBER if active else ui.INK))
        self.selection.setText(
            f"{len(selected)} widgets"
            if len(selected) > 1
            else (selected[0]["label"] or selected[0]["source"].capitalize())
            if selected
            else "Nothing selected"
        )
        self.empty.setVisible(not selected)
        self.several.setVisible(len(selected) > 1)
        self.tabs.setTabEnabled(1, len(selected) == 1)
        self.style_button.setVisible(len(selected) == 1)
        for swatch in self.swatches:
            swatch.setEnabled(self.editable())
        self.show_state()
        self.actions_by_name["Copy widgets"].setEnabled(self.editable())
        self.actions_by_name["Remove"].setEnabled(self.editable())
        self.actions_by_name["Duplicate"].setEnabled(
            self.editable()
        )
        self.lower_button.setEnabled(self.editable())
        self.raise_button.setEnabled(self.editable())
        self.aspect_lock.setEnabled(bool(item))
        self.aspect_lock.setChecked(bool(item and item.widget.get("lock_ratio")))
        self.color.setEnabled(self.editable())
        self.style_button.setEnabled(bool(item))
        source = item.widget["source"] if item else ""
        self.browse.setEnabled(bool(item))
        for field in (self.controls["source"], self.browse):
            self.data_form.setRowVisible(field, source not in ("text", *styles.SPECIAL))
        style = styles.DEFAULTS | (item.widget.get("style", {}) if item else {})
        parts = styles.parts(source, style["kind"])
        for key, field in self.shown.items():
            self.data_form.setRowVisible(field, key in parts)
            field.setText(parts.get(key, ""))
            field.setChecked(style[key])
            field.setEnabled(self.editable())
        self.data_form.setRowVisible(self.clock_align, source in (*units.TIMES, "date"))
        self.clock_align.setCurrentIndex(self.clock_align.findData(style["align"]))
        self.data_form.setRowVisible(self.clock_field, source in units.TIMES)
        if source in units.TIMES:
            self.clock_field.setCurrentIndex(
                self.clock_field.findData(item.widget.get("clock"))
            )
        self.data_form.setRowVisible(self.zone_field, source.startswith("zone."))
        if source.startswith("zone."):
            self.zone_field.setCurrentText(source[5:].replace(".", "/"))
        until = clocks.moment(source) if source.startswith("until.") else None
        self.data_form.setRowVisible(self.until_field, bool(until))
        if until:
            self.until_field.show_source(source)
        self.data_form.setRowVisible(self.timers_button, source in (*clocks.RUNNING, "reminders"))
        self.data_form.setRowVisible(self.player_field, source == "playing")
        self.data_form.setRowVisible(self.output_field, source == "levels")
        self.data_form.setRowVisible(self.meter_field, source == "levels")
        if source == "playing":
            self.player_field.show_choice(item.widget.get("player", ""))
        self.meter_field.setCurrentIndex(self.meter_field.findData(style["meter"]))
        self.data_form.setRowVisible(self.files_button, source in styles.MEDIA)
        self.files_button.setText(f"Choose {source}s…")
        self.data_form.setRowVisible(self.sound_field, source == "video")
        self.data_form.setRowVisible(self.volume_field, source == "video")
        self.volume_field.setEnabled(style["sound"])
        self.sound_field.setChecked(style["sound"])
        blocked = self.volume_field.blockSignals(True)
        self.volume_field.setValue(style["volume"])
        self.volume_field.setToolTip(f"{style['volume']}%")
        self.volume_field.blockSignals(blocked)
        self.data_form.setRowVisible(self.terminal_button, source == "terminal")
        self.terminal_button.setEnabled(bool(self.on_terminal))
        for key, field in self.controls.items():
            field.setEnabled(bool(item))
            if not item:
                if key == "source":
                    field.setCurrentIndex(-1)
                else:
                    field.clear()
                continue
            w = item.widget
            v = w[key]
            if key == "source":
                if v in styles.SPECIAL:
                    field.setEnabled(False)
                    field.setCurrentIndex(-1)
                    continue
                if field.findData(v) < 0:
                    field.addItem(v, v)
                field.setCurrentIndex(field.findData(v))
            elif key == "label":
                field.setText(v)
            elif "opacity" in key:
                field.setValue(round(v * 100))
            else:
                axis = 0 if key in ("x", "width") else 1
                pos, dim = [("x", "width"), ("y", "height")][axis]
                field.setRange(
                    0 if key == pos else 64,
                    self.size_px[axis] - w[dim if key == pos else pos],
                )
                field.setValue(v)
            if isinstance(field, W.QSpinBox):
                field.lineEdit().setText(
                    field.textFromValue(field.value()) + field.suffix()
                )
        self.busy = False

    def show_part(self, key, on):
        """Show or leave out the number, or the bar, gauge or graph."""
        if not self.editable() or not self.current():
            return
        before = self.snapshot()
        w = self.current().widget
        if not w.get("style"):
            # Widgets from older files have no style. Keep them looking the same.
            pad = max(5, min(w["width"], w["height"]) // 11)
            w["style"] = dict(
                kind="auto", fill="#0a1423", foreground="#f5f8ff", track="#324258",
                radius=pad, padding=min(96, pad),
            )
        if on:
            w["style"].pop(key, None)
        else:
            w["style"][key] = False
        self.current().update()
        self.record(before)

    def set_ratio_lock(self, checked):
        if self.current():
            before = self.snapshot()
            if checked:
                self.current().widget["lock_ratio"] = True
            else:
                self.current().widget.pop("lock_ratio", None)
            self.record(before)

    def dashboard_font(self):
        from .fontbox import Picker

        picker = Picker(self, self.doc.get("typeface"), dashboard=True)
        if picker.exec() and picker.choice != self.doc.get("typeface"):
            before = self.snapshot()
            if picker.choice:
                self.doc["typeface"] = picker.choice
            else:
                self.doc.pop("typeface", None)
            for item in self.tiles:
                item.cache = item.key = None
                item.update()
            self.record(before)
        picker.deleteLater()

    def set_clock_alignment(self, index):
        item = self.current()
        if not item or item.widget["source"] not in (*units.TIMES, "date"):
            return
        before = self.snapshot()
        item.widget.setdefault("style", {})["align"] = self.clock_align.itemData(index)
        item.update()
        self.record(before)

    def set_clock(self, index):
        item = self.current()
        if not item or item.widget["source"] not in units.TIMES:
            return
        before = self.snapshot()
        hours = self.clock_field.itemData(index)
        item.widget.pop("clock", None)
        if hours:
            item.widget["clock"] = hours
        item.update()
        self.record(before)

    def set_source(self, source):
        """Show something else in the selected widget, as if chosen from the list."""
        field = self.controls["source"]
        if not self.current() or self.current().widget["source"] == source:
            return
        if field.findData(source) < 0:
            field.addItem(self.sensors.names[source], source)
        field.setCurrentIndex(field.findData(source))

    def set_zone(self, name):
        if self.busy or not self.current() or not self.current().widget["source"].startswith("zone."):
            return
        if source := clocks.source_for(name):
            self.set_source(source)
        else:
            self.statusBar().showMessage(f"There is no time zone called {name}. Try one like Europe/Rome.")

    def set_until(self, source):
        if self.busy or not self.current() or not self.current().widget["source"].startswith("until."):
            return
        old, row, steps = self.current().widget["source"], self.list.currentRow(), self.undo_stack
        before = steps[-1] if steps else None
        self.set_source(source)
        steps = self.undo_stack
        # Typing a date is one step to undo, not one for each digit.
        if len(steps) > 1 and steps[-2] is before and self.dated and self.dated[0] is before and self.dated[1] == row:
            steps.pop()
        self.dated = steps[-1] if steps else None, row
        # The list keeps only countdowns in use.
        field = self.controls["source"]
        if not dict.__contains__(self.sensors.names, old) and field.currentData() != old:
            field.blockSignals(True)
            field.removeItem(field.findData(old))
            field.blockSignals(False)

    def open_timers(self):
        from . import reminding

        source = self.current().widget["source"] if self.current() else ""
        reminding.Timers(self, source).exec()

    def set_sound(self, key, value):
        item = self.current()
        if not item or item.widget["source"] != "video":
            return
        before = self.snapshot()
        if value == styles.DEFAULTS[key]:
            item.widget["style"].pop(key, None)
        else:
            item.widget["style"][key] = value
        self.players.preview_ids.add(item.widget["clip"])
        self.sync_video()
        self.record(before)
        self.volume_field.setEnabled(item.widget["style"].get("sound", False))
        self.volume_field.setToolTip(f"{self.volume_field.value()}%")

    def set_player(self, name):
        item = self.current()
        if not item or item.widget["source"] != "playing":
            return
        before = self.snapshot()
        item.widget.pop("player", None)
        if name:
            item.widget["player"] = name
        item.update()
        self.record(before)

    def set_meter(self, index):
        item = self.current()
        if not item or item.widget["source"] != "levels":
            return
        before = self.snapshot()
        item.widget["style"]["meter"] = self.meter_field.itemData(index)
        item.update()
        self.record(before)

    def update_item(self, val):
        if self.busy or not self.current():
            return
        before = self.snapshot()
        key = next(k for k, v in self.controls.items() if v is self.sender())
        if key == "source":
            val = self.controls[key].currentData()
            if val is None:
                return
        item = self.current()
        w = item.widget
        names = self.sensors.names
        if key == "source" and sensors.automatic(w["label"], w["source"], names):
            w["label"] = sensors.caption(val, names)
        item.prepareGeometryChange()
        if key in ("width", "height") and w.get("lock_ratio"):
            delta = val - w[key]
            (box,) = arrange.resized(
                [w],
                self.size_px,
                (False, False),
                (delta, 0) if key == "width" else (0, delta),
            )
            w.update(box)
        else:
            w[key] = val / 100 if "opacity" in key else val
        if key == "background_opacity" and "paper" in w:
            self.players.sync_papers(self.doc)
        if key == "source" and val not in units.TIMES:
            w.pop("clock", None)
        if key == "source" and "style" in w:
            kind = w["style"].get("kind", "auto")
            if val == "text":
                w["style"]["kind"] = "text"
            elif kind == "text" or (
                styles.wordy(val) and kind in {"gauge", "bar", "graph"}
            ):
                w["style"]["kind"] = "auto"
        item.setPos(w["x"], w["y"])
        item.update()
        self.list.currentItem().setText(self.caption(w))
        if key in ("source", "x", "y", "width", "height"):
            self.inspect()
        self.record(before)

    def set_compact(self, small):
        """In a narrow window, header menus show their icon only."""
        self.small = small
        for button in self.menus:
            full = button.property("full") or ""
            button.setText("" if small else full)
            if not button.toolTip():
                button.setToolTip(full)

    def pick(self):
        if not self.editable():
            return
        color = W.QColorDialog.getColor(
            G.QColor(self.selected()[0]["accent"]), self, "Accent color"
        )
        if color.isValid():
            self.set_accent(color.name())

    def set_accent(self, color):
        if not self.editable():
            return
        before = self.snapshot()
        for w in self.selected():
            style = w.get("style", {})
            # A border in the old accent color, as in Neon, follows along.
            if style.get("outline") == w["accent"]:
                w["style"] = {**style, "outline": color}
            w["accent"] = color
        for i in self.rows:
            self.tiles[i].update()
        self.record(before)

    def apply_look(self, name):
        everywhere = self.scope.checkedId() == 1
        rows = [
            i
            for i in (range(len(self.tiles)) if everywhere else sorted(self.rows))
            if not self.tiles[i].widget.get("locked")
        ]
        if not rows:
            self.statusBar().showMessage(
                "Select an unlocked widget first, or choose All widgets."
            )
            return
        before = self.snapshot()
        for n, i in enumerate(rows):
            styles.restyle(self.tiles[i].widget, name, n if everywhere else i)
            self.tiles[i].update()
        self.inspect()
        self.record(before)
        self.statusBar().showMessage(f"{name} look applied. Ctrl+Z puts it back.")

    def add_kind(self, kind, spot=None):
        """Add a gallery widget, centered on a drop position if there is one."""
        if kind in styles.MEDIA:
            self.widget_dialog(None, kind, spot)
            return
        w = panels.build(kind, self)
        self.put(w, spot)
        self.insert(w)
        self.tabs.setCurrentIndex(1)
        if kind == "terminal":
            self.statusBar().showMessage(
                "Choose Open terminal to type, then Show on dashboards to share it."
            )

    def open_terminal(self):
        if self.on_terminal:
            self.on_terminal()

    def put(self, w, spot=None):
        if spot is None:
            self.place(w)
            return
        snapped = self.canvas["mode"] == "grid"
        step, gap = self.canvas["step"], self.canvas["gap"]
        for (p, d), limit, at in zip(arrange.AXES, self.size_px, (spot.x(), spot.y())):
            w[p] = max(0, min(limit - w[d], round(at - w[d] / 2)))
        if snapped:
            w.update(grid.fit(w, self.size_px, step, gap))

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() == C.QEvent.Type.KeyPress and self.tiles:
            step = {C.Qt.Key.Key_PageUp: -1, C.Qt.Key.Key_PageDown: 1}.get(event.key())
            if step:
                now = self.list.currentRow() if self.rows else -1 if step > 0 else 0
                self.select((now + step) % len(self.tiles))
                self.view.centerOn(self.tiles[min(self.rows)])
                self.statusBar().showMessage(
                    "Selected " + self.list.item(min(self.rows)).text()
                )
                return True
        if (
            obj is self.view
            and event.type() == C.QEvent.Type.KeyPress
            and self.movable()
        ):
            key = C.Qt.Key
            if event.key() in (key.Key_Delete, key.Key_Backspace):
                self.remove()
                return True
            if event.key() in (key.Key_Left, key.Key_Right, key.Key_Up, key.Key_Down):
                self.keyPressEvent(event)
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        k = C.Qt.Key
        directions = {
            k.Key_Left: (-1, 0),
            k.Key_Right: (1, 0),
            k.Key_Up: (0, -1),
            k.Key_Down: (0, 1),
        }
        if self.movable() and event.key() in directions:
            before = self.snapshot()
            shift = event.modifiers() & C.Qt.KeyboardModifier.ShiftModifier
            way = directions[event.key()]
            if self.canvas["mode"] == "grid" and not shift:
                axis = 0 if way[0] else 1
                pos, length = arrange.extent(self.selected(), axis)
                offset = [0, 0]
                offset[axis] = (
                    grid.advance(
                        pos,
                        length,
                        self.size_px[axis],
                        self.canvas["step"],
                        self.canvas["gap"],
                        way[axis],
                    )
                    - pos
                )
            else:
                n = 10 if shift and self.canvas["mode"] != "grid" else 1
                offset = way[0] * n, way[1] * n
            self.translate(before[0], *offset)
            self.inspect()
            self.record(before)
        else:
            super().keyPressEvent(event)

    def translate(self, doc, dx, dy):
        if not self.movable():
            return
        src = [doc["widgets"][i] for i in self.rows]
        dx, dy = self.bounds(src, dx, dy)
        for i in self.rows:
            w = doc["widgets"][i]
            self.tiles[i].setPos(w["x"] + dx, w["y"] + dy)

        self.update_grips()

    def update_grips(self):
        show = len(self.rows) > 1 and self.movable()
        self.outline.setVisible(show)
        if show:
            items = self.selected()
            x, width = arrange.extent(items, 0)
            y, height = arrange.extent(items, 1)
            self.outline.setRect(x, y, width, height)
            side = min(30, 12 / max(0.1, self.view.transform().m11()))
        for grip in self.grips:
            grip.setVisible(show)
            if show:
                grip.setRect(0, 0, side, side)
                grip.setPos(
                    x if grip.corner[0] else x + width - side,
                    y if grip.corner[1] else y + height - side,
                )

    def align_display(self, axis, mode):
        if not self.movable():
            return
        before = self.snapshot()
        pos, length = arrange.extent(self.selected(), axis)
        offset = [0, 0]
        offset[axis] = round((self.size_px[axis] - length) * mode) - pos
        self.translate(before[0], *offset)
        self.inspect()
        self.record(before)

    def arrange(self, axis, mode):
        if not self.movable() or len(self.rows) < 2:
            return
        before = self.snapshot()
        try:
            arrange.arrange(self.selected(), axis, mode)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc))
            return
        for i in self.rows:
            t = self.tiles[i]
            t.setPos(t.widget["x"], t.widget["y"])
        self.inspect()
        self.record(before)

    def edit_selection(self, fn, least=1):
        """One undoable change to the selected widgets."""
        if not self.movable() or len(self.rows) < least:
            return
        before = self.snapshot()
        try:
            fn(self.selected())
        except ValueError as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.load_doc(self.doc, set(self.rows))
        self.record(before)

    def set_gaps(self):
        items = self.selected()
        starts = [{arrange.extent(u, a)[0] for u in arrange.units(items)} for a in range(2)]
        axis = int(max(starts[1]) - min(starts[1]) > max(starts[0]) - min(starts[0]))
        gap, ok = W.QInputDialog.getInt(
            self, "Set gaps", "Pixels between widgets, " + ("top to bottom" if axis else "left to right"), self.canvas["gap"], 0, 1000
        )
        if ok:
            self.edit_selection(lambda found: arrange.spread(found, axis, gap, self.size_px[axis]), 2)

    def same_size(self, side):
        self.edit_selection(lambda found: [matching.same(w, found[0], (side,), self.size_px) for w in found[1:]], 2)

    def same_padding(self):
        def fn(found):
            pad = (styles.DEFAULTS | found[0].get("style", {}))["padding"]
            for w in found[1:]:
                w.setdefault("style", {"kind": "text" if w["source"] == "text" else "auto"})["padding"] = pad

        self.edit_selection(fn, 2)

    def link_sizes(self):
        self.edit_selection(lambda found: matching.link(self.doc, found), 2)
        self.statusBar().showMessage("These widgets now keep the same size.")

    def unlink_sizes(self):
        self.edit_selection(lambda found: [w.pop("linked", None) for w in found])

    def copy_style(self):
        if self.rows:
            self.copied = matching.style_of(self.selected()[0])
            self.statusBar().showMessage("Style copied. Select other widgets and choose Paste style.")

    def paste_style(self):
        if self.copied:
            self.edit_selection(lambda found: [matching.dress(w, self.copied, self.doc.get("colors", {})) for w in found])
        else:
            self.statusBar().showMessage("Copy the style of a widget first.")

    def dashboard_colors(self):
        box = matching.Colors(self)
        box.exec()
        box.deleteLater()

    def repaint_all(self):
        for t in self.tiles:
            t.cache = t.key = None
            t.update()

    def bounds(self, widgets, dx, dy):
        for p, d, limit, delta in zip(
            ("x", "y"), ("width", "height"), self.size_px, (dx, dy)
        ):
            yield max(
                -min(w[p] for w in widgets),
                min(delta, limit - max(w[p] + w[d] for w in widgets)),
            )

    def apply_layers(self, before, rows):
        # Keep existing pixmaps for metadata changes. Rebuild only on structural edits.
        if len(self.tiles) == len(self.doc["widgets"]) and all(
            t.widget is w for t, w in zip(self.tiles, self.doc["widgets"])
        ):
            self.busy = True
            for i, t in enumerate(self.tiles):
                self.list.item(i).setText(self.caption(t.widget))
                t.setVisible(not t.widget.get("hidden", False))
                if not t.isVisible():
                    t.cache = t.key = None
            self.busy = False
            self.sync_video()
            self.select(rows)
        else:
            self.load_doc(self.doc, rows)
        self.record(before)

    def toggle(self, key):
        if not self.rows:
            return
        before = self.snapshot()
        clear = any(w.get(key) for w in self.selected())
        for w in self.selected():
            if clear:
                w.pop(key, None)
            else:
                w[key] = True
        self.apply_layers(before, self.rows)

    def free_groups(self):
        return iter(
            sorted(set(range(1, theme.GROUPS + 1)) - {w.get("group") for w in self.doc["widgets"]})
        )

    def group(self):
        if not self.editable() or len(self.rows) < 2:
            return
        before = self.snapshot()
        for w in self.selected():
            w.pop("group", None)
        number = next(self.free_groups())
        for w in self.selected():
            w["group"] = number
        self.apply_layers(before, self.rows)

    def ungroup(self):
        if not self.editable():
            return
        before = self.snapshot()
        for w in self.selected():
            w.pop("group", None)
        self.apply_layers(before, self.rows)

    def move_layer(self, step):
        if not self.editable():
            return
        before = self.snapshot()
        widgets = self.doc["widgets"]
        rows = self.rows.copy()
        for i in sorted(rows, reverse=step > 0):
            j = i + step
            if 0 <= j < len(widgets) and j not in rows and not widgets[j].get("locked"):
                widgets[i], widgets[j] = widgets[j], widgets[i]
                rows.remove(i)
                rows.add(j)
        self.apply_layers(before, rows)

    def room(self, extra):
        """Widgets are not counted, but the file must stay small enough to open."""
        doc = {**self.doc, "widgets": [*self.doc["widgets"], *extra]}
        theme.validate(doc)
        try:
            theme.encode(doc)
        except ValueError:
            self.statusBar().showMessage(
                "This dashboard file has reached its size limit. Remove a widget first."
            )
            return False
        return True

    def insert(self, w):
        if not self.room([w]):
            return
        before = self.snapshot()
        self.doc["widgets"].append(w)
        self.load_doc(self.doc, len(self.tiles))
        self.record(before)

    def duplicate(self):
        if not self.editable():
            return
        self.insert_copies(deepcopy(self.selected()))

    def copy_widgets(self):
        if self.editable():
            self.widget_clipboard = self.doc["rotation"], deepcopy(self.selected()), self.layout_path
            self.statusBar().showMessage("Widgets copied in this designer. Ctrl+V pastes a new selection.")

    def paste_widgets(self):
        if not self.widget_clipboard:
            self.statusBar().showMessage("Copy widgets with Ctrl+C first.")
            return
        rotation, widgets, source = self.widget_clipboard
        if source != self.layout_path and any("clip" in w or "paper" in w for w in widgets):
            self.statusBar().showMessage("Paste media into the original dashboard to keep its local files.")
            return
        copies = deepcopy(widgets)
        for w in copies:
            w.pop("linked", None)
            if source != self.layout_path:
                w.pop("uses", None)
        if orient.landscape(rotation) != orient.landscape(self.doc["rotation"]):
            doc = dict(rotation=rotation, widgets=copies)
            copies = orient.turn(doc, self.doc["rotation"])["widgets"]
        self.insert_copies(copies)

    def insert_copies(self, copies):
        n = len(self.tiles)
        before = self.snapshot()
        dx, dy = self.bounds(copies, 20, 20)
        ids = self.free_groups()
        remap = {}
        for w in copies:
            # A copy finds its own place on the other side.
            w.pop("other", None)
            w["x"] += dx
            w["y"] += dy
            if "group" in w:
                g = w["group"]
                if g not in remap:
                    remap[g] = next(ids, None)
                    if remap[g] is None:
                        self.statusBar().showMessage("No more widget groups available. Ungroup a selection first.")
                        return
                w["group"] = remap[g]
        try:
            if not self.room(copies):
                return
        except ValueError as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.doc["widgets"].extend(copies)
        self.apply_layers(before, set(range(n, n + len(copies))))

    def create_widget(self):
        self.widget_dialog(None)

    def edit_widget(self):
        if self.current():
            self.widget_dialog(self.current().widget)

    def place(self, w):
        # Prefer free space, then a visible centered overlay when no gap fits.
        width, height = self.size_px
        step, gap = self.canvas["step"], self.canvas["gap"]
        snapped = self.canvas["mode"] == "grid"
        if snapped:
            w.update(grid.fit(w, self.size_px, step, gap))
        a, b = w["width"], w["height"]
        xs = {
            0,
            max(0, width - a),
            *(v["x"] + v["width"] + 4 for v in self.doc["widgets"]),
        }
        ys = {
            0,
            max(0, height - b),
            *(v["y"] + v["height"] + 4 for v in self.doc["widgets"]),
        }
        if snapped:
            xs, ys = (range(gap // 2, n, step) for n in self.size_px)
        for y in sorted(ys):
            for x in sorted(xs):
                if (
                    x + a <= width
                    and y + b <= height
                    and all(
                        x + a <= v["x"]
                        or x >= v["x"] + v["width"]
                        or y + b <= v["y"]
                        or y >= v["y"] + v["height"]
                        for v in self.doc["widgets"]
                    )
                ):
                    w.update(x=x, y=y)
                    return
        w.update(x=(width - a) // 2, y=(height - b) // 2)

    def widget_dialog(self, w, kind=None, spot=None):
        # Only the options window may audition this clip while it is open.
        editing = w.get("clip") if w else None
        listening = editing in self.players.preview_ids
        if listening:
            self.players.preview_ids.remove(editing)
            self.players.sync(self.doc)
        dialog = Wizard(self, w, kind)
        while (answer := dialog.exec()) == wizard.AGAIN:
            again = Wizard(self, w, kind, dialog.other)
            if dialog.paper_image is not None and "paper" in again.draft:
                # Chosen in this window, so the dashboard does not have it yet.
                again.paper_image = dialog.paper_image
                again.paper_state()
            again.setGeometry(dialog.geometry())
            again.tabs.setCurrentIndex(dialog.tabs.currentIndex() if again.tabs.isTabVisible(dialog.tabs.currentIndex()) else 0)
            dialog.deleteLater()
            dialog = again
        if listening:
            self.players.preview_ids.add(editing)
        if answer:
            result = dialog.draft
            if "paper" in result and dialog.paper_image is not None:
                paper = result["paper"]
                self.players.paths[paper] = dialog.paper_image.path
                self.players.papers[paper] = dialog.paper_image
            if result["source"] == "video" and result.get("style", {}).get("sound"):
                self.players.preview_ids.add(result["clip"])
            if result["source"] in styles.MEDIA and dialog.clip_path:
                self.players.paths[result["clip"]] = dialog.clip_path
            if w is None:
                self.put(result, spot)
                self.insert(result)
            else:
                before = self.snapshot()
                row = self.list.currentRow()
                self.doc["widgets"][row] = result
                self.load_doc(self.doc, row)
                self.record(before)
        elif listening:
            self.sync_video()
        dialog.deleteLater()

    def stop_listening(self):
        if self.players.preview_ids:
            self.players.preview_ids.clear()
            self.players.sync(self.doc)

    def export_widget(self):
        if self.current():
            self.save_widget(self, self.current().widget)

    def save_widget(self, parent, w):
        try:
            text = widgetfile.dump(widgetfile.spec_of(typefaces.inherit(w, self.doc), self.sensors.names))
        except ValueError as e:
            W.QMessageBox.warning(parent, "Save widget file", str(e))
            return
        path = W.QFileDialog.getSaveFileName(
            parent, "Save widget file", "", f"Widget (*{widgetfile.SUFFIX})"
        )[0]
        if not path:
            return
        try:
            store.commit({named(path, widgetfile.SUFFIX): text.encode()})
        except (OSError, ValueError) as e:
            W.QMessageBox.warning(parent, "Save widget file", str(e))

    def import_widget(self):
        path = W.QFileDialog.getOpenFileName(
            self, "Open widget file", "", f"Widget (*{widgetfile.SUFFIX} *.yaml *.yml)"
        )[0]
        if not path:
            return
        try:
            w = self.old_widget(path) if Path(path).suffix != widgetfile.SUFFIX else widgetbox.adopt(self, widgetfile.read(path), self.sensors.names)
            if w is None:
                return
            for key, limit in zip(("width", "height"), self.size_px):
                w[key] = min(w[key], limit)
            self.place(w)
            self.insert(w)
        except safety.ERRORS as e:
            W.QMessageBox.warning(self, "Open widget file", str(e))

    @staticmethod
    def old_widget(path):
        """A dashboard file with one widget, as earlier versions saved them."""
        widgets = theme.read(path)["widgets"]
        if len(widgets) != 1:
            raise ValueError("Choose a dashboard file with exactly one widget.")
        w = widgets[0]
        if "clip" in w:
            w["clip"] = uuid4().hex
        w.pop("paper", None)
        w.pop("paper_crop", None)
        w.pop("group", None)
        return w

    def add(self):
        self.insert(
            dict(
                source="text",
                label="New widget",
                x=30,
                y=30,
                width=320,
                height=140,
                opacity=1,
                background_opacity=0.9,
                accent="#85efda",
            )
        )

    def remove(self):
        if not self.editable():
            return
        before = self.snapshot()
        for i in sorted(self.rows, reverse=True):
            self.doc["widgets"].pop(i)
        self.apply_layers(before, min(self.rows))

    def tick(self):
        if self.source.error:
            self.motion.stop()
            self.statusBar().showMessage(self.source.error)
            return
        frame = self.source.frame
        if self.last_frame is frame:
            return
        self.last_frame = frame
        self.wall = media.behind(frame, self.size_px, self.crop, self.doc)
        self.base.setPixmap(pixmap(self.wall))

    def set_wall(self, source, crop):
        self.motion.stop()
        if self.source and self.source is not source:
            self.source.close()
        self.source = source
        self.crop = crop
        self.last_frame = None
        if source and not source.missing:
            self.tick()
            if source.animated:
                self.motion.start(1000 // media.FPS)
        else:
            if source:
                self.statusBar().showMessage(f"{source.error} Its place is kept, so it returns when the file does.")
            self.wall = None
            self.base.setPixmap(
                pixmap(Image.new("RGB", self.size_px, self.doc["background"]))
            )

    def set_fade(self, percent):
        """Show a wallpaper opacity at once. finish_fade makes the whole change one undo step."""
        if not self.fading:
            self.fading = self.snapshot()
        self.doc.pop("wallpaper_opacity", None)
        if percent < 100:
            self.doc["wallpaper_opacity"] = percent / 100
        if self.source and not self.source.missing:
            self.last_frame = None
            self.tick()
        self.show_state()

    def finish_fade(self):
        if self.fading:
            before, self.fading = self.fading, None
            self.record(before)

    def clear(self):
        before = self.snapshot()
        self.doc.pop("wallpaper_opacity", None)
        self.set_wall(None, media.Crop())
        self.record(before)

    def reframe(self):
        if self.source and not self.source.missing:
            self.frame_dialog(self.source, self.crop)
        else:
            self.wallpaper()

    def frame_dialog(self, source, crop):
        before = self.snapshot()
        self.motion.stop()
        dialog = Framing(self, source, crop)
        if dialog.exec():
            self.set_wall(source, dialog.crop)
            self.record(before)
        else:
            if source is not self.source:
                source.close()
            if self.source and self.source.animated:
                self.motion.start(1000 // media.FPS)
        dialog.deleteLater()

    def action(self, mode, selected_path=None):
        """Return True only if it was done, not if it was cancelled or failed."""
        choose = (
            W.QFileDialog.getOpenFileName
            if mode in ("open", "wall")
            else W.QFileDialog.getSaveFileName
        )
        filt = {
            "wall": "Wallpaper (*.jpg *.jpeg *.webp *.png *.gif *.apng *.mp4 *.mov *.mkv *.m4v *.webm);;All files (*)",
            "export": "PNG (*.png)",
        }.get(mode, "Dashboard (*.yaml *.yml)")
        initial = self.layout_path if mode == "save" else ""
        title = {
            "open": "Open dashboard",
            "save": "Save dashboard",
            "wall": "Choose wallpaper",
            "export": "Save picture",
        }[mode]
        path = selected_path or choose(self, title, initial, filt)[0]
        if not path:
            return False
        done = False
        try:
            if mode == "open":
                found = store.fingerprint(path)
                doc = theme.read(path)
                file, crop = media.load_binding(path)
                self.set_wall(None, media.Crop())
                self.players.preview_ids.clear()
                self.players.close()
                self.players.paths = clips.load(path, doc)
                self.load_doc(doc)
                self.layout_path = path
                self.known(found)
                self.clear_draft()
                self.undo_stack.clear()
                self.redo_stack.clear()
                self.original = self.snapshot()
                if file:
                    self.set_wall(media.wallpaper(file), crop)
                    self.original = self.snapshot()
            elif mode == "wall":
                self.frame_dialog(media.Background(path), media.Crop())
            elif mode == "export":
                render.render(self.doc, self.values, self.wall).save(named(path, ".png"), "PNG")
            else:
                if not selected_path:
                    path = str(named(path, ".yaml", ".yml"))
                if not self.settle(path):
                    return False
                note = backup.before_saving(path)
                clips.save_all(
                    path,
                    self.doc,
                    self.players.paths,
                    self.source.path if self.source else None,
                    self.crop,
                )
                self.layout_path = path
                self.known(store.digest(theme.encode(self.doc)))
                self.original = self.snapshot()
                self.clear_draft()
                self.statusBar().showMessage(f"Saved. {note}".strip())
            done = True
        except (*safety.ERRORS, Image.DecompressionBombError) as e:
            text = str(e)
            if isinstance(e, store.RecoveryError):
                text += ".\n\nYour previous version could not be fully restored. Scry88 kept a copy and will try again when you next save or open it. Your edits are still here."
            elif mode == "save":
                text += "\n\nYour previous version was kept."
            W.QMessageBox.warning(
                self, "Not saved" if mode in ("save", "export") else "Scry88", text
            )
        self.show_state()
        return done

    def confirm(self):
        if self.original == self.snapshot():
            return True
        return (
            W.QMessageBox.question(
                self,
                "Scry88",
                "Discard unsaved edits?",
                W.QMessageBox.StandardButton.Discard
                | W.QMessageBox.StandardButton.Cancel,
                W.QMessageBox.StandardButton.Cancel,
            )
            == W.QMessageBox.StandardButton.Discard
        )

    def closeEvent(self, event):
        if not self.confirm():
            event.ignore()
            return
        self.clear_draft()
        self._closed = True
        self.video_timer.stop()
        self.players.close()
        self.timer.stop()
        self.motion.stop()
        if self.source:
            self.source.close()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def load(self):
        if self.confirm():
            self.action("open")

    def save(self):
        self.action("save")

    def save_now(self):
        """Save to the open file, or ask for a name. Return True if saved."""
        return self.action("save", self.layout_path or None)

    def allow_apply(self, fn):
        self.on_apply = fn
        self.send_button.show()
        self.try_button.show()

    def save_and_apply(self):
        if self.on_apply:
            self.on_apply()

    def export(self):
        self.action("export")

    def wallpaper(self):
        self.action("wall")
