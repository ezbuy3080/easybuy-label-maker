"""디자인 작업 영역: 실제 비율(mm) 장면, 눈금자, 그리드, 가이드, 스냅, 드래그 이동.

장면 좌표 1 = 1mm. 라벨은 출력과 같은 DisplayList를 qt_render.paint로 그린다.
편집용 표시(그리드·가이드·선택 상자·Quiet Zone 표시)는 출력에 포함되지 않는다.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QWidget)

from ..layout.engine import DisplayList
from ..render.qt_render import paint

PASTEBOARD = QColor("#9A9A9A")
GRID = QColor(0, 120, 215, 40)
GUIDE = QColor("#E040FB")
SAFE = QColor("#FF9800")
QZ = QColor(0, 160, 255, 50)


class LabelItem(QGraphicsItem):
    def __init__(self):
        super().__init__()
        self.dl: DisplayList | None = None
        self.setZValue(0)

    def set_dl(self, dl: DisplayList):
        self.prepareGeometryChange()
        self.dl = dl
        self.update()

    def boundingRect(self):
        if not self.dl:
            return QRectF()
        return QRectF(-1, -1, self.dl.width_mm + 2, self.dl.height_mm + 2)

    def paint(self, painter: QPainter, option, widget=None):
        if not self.dl:
            return
        painter.setRenderHint(QPainter.Antialiasing, True)
        paint(painter, self.dl, 1.0, screen=True)


class HandleItem(QGraphicsRectItem):
    """요소 선택·이동 손잡이(투명 상자)."""

    def __init__(self, canvas: "Canvas", element_id: str, rect: QRectF, locked: bool):
        super().__init__(rect)
        self.canvas = canvas
        self.element_id = element_id
        self.locked = locked
        self.setZValue(10)
        self.setBrush(Qt.NoBrush)
        self.setPen(Qt.NoPen)
        flags = QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges
        if not locked:
            flags |= QGraphicsItem.ItemIsMovable
        self.setFlags(flags)
        self.setAcceptHoverEvents(True)
        self._hover = False

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()

    def paint(self, painter, option, widget=None):
        r = self.rect()
        if self.isSelected():
            pen = QPen(QColor("#1565C0"), 0)
            pen.setCosmetic(True)
            pen.setWidthF(1.5)
            painter.setPen(pen)
            painter.setBrush(QBrush(QColor(21, 101, 192, 25)))
            painter.drawRect(r)
            if self.locked:
                painter.setPen(QPen(QColor("#C62828"), 0))
                painter.drawText(QPointF(r.right() - 3, r.top() + 2.5), "🔒")
        elif self._hover or self.canvas.show_boxes:
            pen = QPen(QColor(21, 101, 192, 140), 0, Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(r)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.scene():
            return self.canvas.snap_offset(self, value)
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.canvas.handle_moving(self)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.canvas.handle_released(self)


class Canvas(QGraphicsView):
    moved = Signal(dict)  # {element_id: (dx, dy)} 드래그 완료
    moving = Signal(dict)  # 드래그 중(실시간 미리보기)
    selection_changed = Signal(list)
    zoom_changed = Signal()
    key_nudge = Signal(float, float)
    key_delete = Signal()

    def __init__(self):
        super().__init__()
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(PASTEBOARD))
        self.label = LabelItem()
        self.scene_.addItem(self.label)
        self.handles: dict[str, HandleItem] = {}
        self.dl: DisplayList | None = None
        self.show_grid = True
        self.grid_mm = 1.0
        self.snap = True
        self.snap_mm = 0.5
        self.show_center = True
        self.show_boxes = False
        self.show_safe = True
        self.guides_v: list[float] = []
        self.guides_h: list[float] = []
        self._drag_start: dict[str, QPointF] = {}
        self.scene_.selectionChanged.connect(self._sel)

    # 표시 ------------------------------------------------------------
    def set_display(self, dl: DisplayList, boxes: dict[str, tuple[QRectF, bool]], keep_selection=True):
        selected = set(self.selected_ids()) if keep_selection else set()
        first = self.dl is None or (self.dl.width_mm, self.dl.height_mm) != (dl.width_mm, dl.height_mm)
        self.dl = dl
        self.label.set_dl(dl)
        self.scene_.blockSignals(True)
        for h in self.handles.values():
            self.scene_.removeItem(h)
        self.handles = {}
        for eid, (rect, locked) in boxes.items():
            h = HandleItem(self, eid, rect, locked)
            self.scene_.addItem(h)
            h.setSelected(eid in selected)
            self.handles[eid] = h
        self.scene_.blockSignals(False)
        m = max(dl.width_mm, dl.height_mm) * 0.5
        self.scene_.setSceneRect(QRectF(-m, -m, dl.width_mm + 2 * m, dl.height_mm + 2 * m))
        if first:
            self.fit()
        self.viewport().update()

    def update_label_only(self, dl: DisplayList):
        self.dl = dl
        self.label.set_dl(dl)
        self.viewport().update()

    def selected_ids(self) -> list[str]:
        return [h.element_id for h in self.handles.values() if h.isSelected()]

    def select(self, ids: list[str]):
        self.scene_.blockSignals(True)
        for eid, h in self.handles.items():
            h.setSelected(eid in ids)
        self.scene_.blockSignals(False)
        self.selection_changed.emit(self.selected_ids())
        self.viewport().update()

    def _sel(self):
        self.selection_changed.emit(self.selected_ids())

    # 확대/축소 -----------------------------------------------------------
    def zoom_factor(self) -> float:
        return self.transform().m11()

    def fit(self):
        if not self.dl:
            return
        r = QRectF(-3, -3, self.dl.width_mm + 6, self.dl.height_mm + 6)
        self.fitInView(r, Qt.KeepAspectRatio)
        self.zoom_changed.emit()

    def actual_size(self):
        px_per_mm = self.logicalDpiX() / 25.4
        self.setTransform(self.transform().fromScale(px_per_mm, px_per_mm))
        self.zoom_changed.emit()

    def zoom(self, f: float):
        z = self.zoom_factor() * f
        if 0.5 <= z <= 400:
            self.scale(f, f)
            self.zoom_changed.emit()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.zoom(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)
        else:
            super().wheelEvent(e)
            self.zoom_changed.emit()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.zoom_changed.emit()

    def keyPressEvent(self, e):
        step = 1.0 if e.modifiers() & Qt.ShiftModifier else 0.1
        k = e.key()
        if self.selected_ids() and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            dx = -step if k == Qt.Key_Left else step if k == Qt.Key_Right else 0
            dy = -step if k == Qt.Key_Up else step if k == Qt.Key_Down else 0
            self.key_nudge.emit(dx, dy)
            return
        if self.selected_ids() and k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.key_delete.emit()
            return
        super().keyPressEvent(e)

    # 스냅·드래그 -----------------------------------------------------------
    def _snap_targets(self, moving_ids: set[str]):
        xs, ys = [], []
        if self.dl:
            xs += [0, self.dl.width_mm / 2, self.dl.width_mm]
            ys += [0, self.dl.height_mm / 2, self.dl.height_mm]
        xs += self.guides_v
        ys += self.guides_h
        for eid, h in self.handles.items():
            if eid in moving_ids:
                continue
            r = h.rect()
            xs += [r.left(), r.center().x(), r.right()]
            ys += [r.top(), r.center().y(), r.bottom()]
        return xs, ys

    def snap_offset(self, h: HandleItem, value: QPointF) -> QPointF:
        if not self.snap:
            return value
        ids = set(self.selected_ids())
        r = h.rect().translated(value)
        xs, ys = self._snap_targets(ids)
        tol = 4 / max(self.zoom_factor(), 0.01)  # 화면 4px 이내

        def best(cands, edges):
            bd, bv = None, None
            for e in edges:
                for c in cands:
                    d = c - e
                    if abs(d) <= tol and (bd is None or abs(d) < abs(bd)):
                        bd, bv = d, d
            return bv

        dx = best(xs, [r.left(), r.center().x(), r.right()])
        dy = best(ys, [r.top(), r.center().y(), r.bottom()])
        g = self.snap_mm
        nx = value.x() + dx if dx is not None else round(value.x() / g) * g
        ny = value.y() + dy if dy is not None else round(value.y() / g) * g
        return QPointF(nx, ny)

    def handle_moving(self, h: HandleItem):
        self.moving.emit({eid: (hh.pos().x(), hh.pos().y()) for eid, hh in self.handles.items() if hh.pos() != QPointF(0, 0)})

    def handle_released(self, h: HandleItem):
        offs = {eid: (hh.pos().x(), hh.pos().y()) for eid, hh in self.handles.items()
                if abs(hh.pos().x()) > 1e-9 or abs(hh.pos().y()) > 1e-9}
        if offs:
            self.moved.emit(offs)

    # 편집 표시(출력 제외) -----------------------------------------------------
    def drawForeground(self, painter: QPainter, rect: QRectF):
        if not self.dl:
            return
        W, H = self.dl.width_mm, self.dl.height_mm
        label = QRectF(0, 0, W, H)
        if self.show_grid and self.zoom_factor() * self.grid_mm >= 4:
            pen = QPen(GRID, 0)
            painter.setPen(pen)
            x = 0.0
            while x <= W + 1e-9:
                painter.drawLine(QPointF(x, 0), QPointF(x, H))
                x += self.grid_mm
            y = 0.0
            while y <= H + 1e-9:
                painter.drawLine(QPointF(0, y), QPointF(W, y))
                y += self.grid_mm
        for eid, _v, geo in (self.dl.barcodes or ([("", "", self.dl.barcode_geometry)] if self.dl.barcode_geometry else [])):
            bars = [it for it in self.dl.items if type(it).__name__ == "BarItem" and (not eid or it.element_id == eid)]
            if bars:
                x0 = min(b.x for b in bars)
                y0 = min(b.y for b in bars)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QZ))
                painter.drawRect(QRectF(x0 - geo.left_qz_mm, y0, geo.left_qz_mm, geo.bar_height_mm))
                painter.drawRect(QRectF(x0 + 95 * geo.x_dim_mm, y0, geo.right_qz_mm, geo.bar_height_mm))
        if self.show_safe:
            m = getattr(self, "safe_margin", 1.0)
            pen = QPen(SAFE, 0, Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(QRectF(m, m, W - 2 * m, H - 2 * m))
        if self.show_center:
            pen = QPen(QColor(0, 150, 136, 150), 0, Qt.DotLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLine(QPointF(W / 2, -2), QPointF(W / 2, H + 2))
            painter.drawLine(QPointF(-2, H / 2), QPointF(W + 2, H / 2))
        pen = QPen(GUIDE, 0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        for gx in self.guides_v:
            painter.drawLine(QPointF(gx, rect.top()), QPointF(gx, rect.bottom()))
        for gy in self.guides_h:
            painter.drawLine(QPointF(rect.left(), gy), QPointF(rect.right(), gy))
        pen = QPen(QColor(0, 0, 0, 90), 0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(label)


class Ruler(QWidget):
    """mm 눈금자. 클릭하면 그 위치에 가이드선을 추가한다(오른쪽 클릭: 가이드 모두 지우기)."""
    guide_added = Signal()

    def __init__(self, canvas: Canvas, horizontal: bool):
        super().__init__()
        self.canvas = canvas
        self.horizontal = horizontal
        self.setFixedHeight(22) if horizontal else self.setFixedWidth(28)
        canvas.zoom_changed.connect(self.update)
        self.setToolTip("클릭: 가이드선 추가 · 오른쪽 클릭: 이 방향 가이드선 모두 지우기")

    def _to_scene(self, v: float) -> float:
        vp = self.canvas.viewport()
        off = vp.mapTo(self.canvas.parentWidget(), vp.rect().topLeft())
        me = self.mapTo(self.canvas.parentWidget(), self.rect().topLeft())
        if self.horizontal:
            return self.canvas.mapToScene(int(v + me.x() - off.x()), 0).x()
        return self.canvas.mapToScene(0, int(v + me.y() - off.y())).y()

    def _from_scene(self, s: float) -> float:
        vp = self.canvas.viewport()
        off = vp.mapTo(self.canvas.parentWidget(), vp.rect().topLeft())
        me = self.mapTo(self.canvas.parentWidget(), self.rect().topLeft())
        p = self.canvas.mapFromScene(QPointF(s, s))
        return (p.x() + off.x() - me.x()) if self.horizontal else (p.y() + off.y() - me.y())

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#F2F2F2"))
        p.setPen(QColor("#555"))
        p.setFont(QFont(self.font().family(), 7))
        z = max(self.canvas.zoom_factor(), 0.01)
        step = 1.0
        while step * z < 6:
            step *= 2 if str(step)[0] == "1" else 2.5
        length = self.width() if self.horizontal else self.height()
        s0, s1 = self._to_scene(0), self._to_scene(length)
        v = (int(s0 / step) - 1) * step
        while v <= s1:
            pos = self._from_scene(v)
            major = abs(round(v / (step * 10)) * step * 10 - v) < 1e-6
            mid = abs(round(v / (step * 5)) * step * 5 - v) < 1e-6
            size = 10 if major else 6 if mid else 3
            if self.horizontal:
                p.drawLine(int(pos), self.height() - size, int(pos), self.height())
                if major:
                    p.drawText(int(pos) + 2, 9, f"{v:g}")
            else:
                p.drawLine(self.width() - size, int(pos), self.width(), int(pos))
                if major:
                    p.save()
                    p.translate(9, int(pos) - 2)
                    p.rotate(-90)
                    p.drawText(0, 0, f"{v:g}")
                    p.restore()
            v += step
        p.end()

    def mousePressEvent(self, e):
        coord = e.position().x() if self.horizontal else e.position().y()
        if e.button() == Qt.RightButton:
            if self.horizontal:
                self.canvas.guides_v.clear()
            else:
                self.canvas.guides_h.clear()
        else:
            v = round(self._to_scene(coord) * 2) / 2
            (self.canvas.guides_v if self.horizontal else self.canvas.guides_h).append(v)
        self.canvas.viewport().update()
        self.guide_added.emit()
