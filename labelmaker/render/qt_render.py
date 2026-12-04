"""Qt 렌더러: 편집기 미리보기와 PNG 출력이 같은 함수로 그린다."""
from __future__ import annotations

import os
from pathlib import Path

from ..layout.engine import BarItem, DisplayList, ImageItem, PathItem, RectItem, ShapeItem


def _ensure_app():
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    if QGuiApplication.instance() is None:
        if not os.environ.get("DISPLAY") and os.name != "nt" and "QT_QPA_PLATFORM" not in os.environ:
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        QApplication([])


def build_path(it: PathItem, scale: float = 1.0, ox: float = 0.0, oy: float = 0.0):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainterPath

    p = QPainterPath()
    p.setFillRule(Qt.OddEvenFill if getattr(it, "evenodd", False) else Qt.WindingFill)
    for op in it.ops:
        k = op[0]
        if k == "M":
            p.moveTo(ox + op[1] * scale, oy + op[2] * scale)
        elif k == "L":
            p.lineTo(ox + op[1] * scale, oy + op[2] * scale)
        elif k == "C":
            p.cubicTo(ox + op[1] * scale, oy + op[2] * scale, ox + op[3] * scale, oy + op[4] * scale,
                      ox + op[5] * scale, oy + op[6] * scale)
        elif k == "Z":
            p.closeSubpath()
    return p


def paint(painter, dl: DisplayList, scale: float, pixel_snap_bars: bool = False, screen: bool = False) -> None:
    """painter 좌표계(px)에 scale(px/mm)로 그린다. pixel_snap_bars: 막대 경계를 픽셀에 맞춤(PNG).
    screen: 편집기 화면이면 재단선·안내선도 표시. PNG 파일에는 재단선·안내선을 넣지 않는다."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QImage, QPen

    for it in dl.items:
        if isinstance(it, RectItem):
            painter.setPen(QPen(QColor(it.stroke), it.stroke_width * scale) if it.stroke else Qt.NoPen)
            painter.setBrush(QBrush(QColor(it.fill)) if it.fill else Qt.NoBrush)
            painter.drawRect(QRectF(it.x * scale, it.y * scale, it.w * scale, it.h * scale))
        elif isinstance(it, BarItem):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(it.color)))
            if pixel_snap_bars:
                x1, x2 = round(it.x * scale), round((it.x + it.w) * scale)
                y1, y2 = round(it.y * scale), round((it.y + it.h) * scale)
                painter.save()
                painter.setRenderHint(painter.RenderHint.Antialiasing, False)
                painter.drawRect(QRectF(x1, y1, max(1, x2 - x1), y2 - y1))
                painter.restore()
            else:
                painter.drawRect(QRectF(it.x * scale, it.y * scale, it.w * scale, it.h * scale))
        elif isinstance(it, PathItem):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(it.color)))
            painter.drawPath(build_path(it, scale))
        elif isinstance(it, ShapeItem):
            if it.role in ("cut", "guide") and not screen:
                continue
            path = build_path(PathItem(it.ops), scale)
            if it.role == "cut":
                pen = QPen(QColor("#EC008C"), 0)  # 화면 1px 마젠타
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
            elif it.role == "guide":
                pen = QPen(QColor("#1E88E5"), 0, Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
            else:
                painter.setPen(QPen(QColor(it.stroke), it.stroke_width * scale) if it.stroke else Qt.NoPen)
                painter.setBrush(QBrush(QColor(it.fill)) if it.fill else Qt.NoBrush)
            painter.drawPath(path)
        elif isinstance(it, ImageItem):
            img = QImage(it.path)
            if not img.isNull():
                target = QRectF(it.x * scale, it.y * scale, it.w * scale, it.h * scale)
                sc = img.scaled(int(target.width()), int(target.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                painter.drawImage(QRectF(target.x() + (target.width() - sc.width()) / 2,
                                         target.y() + (target.height() - sc.height()) / 2,
                                         sc.width(), sc.height()), sc)


def render_image(dl: DisplayList, dpi: int = 600):
    _ensure_app()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter

    scale = dpi / 25.4
    w, h = round(dl.width_mm * scale), round(dl.height_mm * scale)
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(Qt.white)
    img.setDotsPerMeterX(round(dpi / 0.0254))
    img.setDotsPerMeterY(round(dpi / 0.0254))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    paint(p, dl, scale, pixel_snap_bars=True)
    p.end()
    return img


def write_png(dl: DisplayList, path: str | Path, dpi: int = 600) -> None:
    img = render_image(dl, dpi)
    if not img.save(str(path), "PNG"):
        raise IOError(f"PNG 저장 실패: {path}")


def image_to_numpy_gray(img):
    import numpy as np
    from PySide6.QtGui import QImage

    g = img.convertToFormat(QImage.Format_Grayscale8)
    w, h, bpl = g.width(), g.height(), g.bytesPerLine()
    arr = np.frombuffer(g.constBits(), dtype=np.uint8, count=bpl * h).reshape(h, bpl)[:, :w]
    return arr.copy()
