"""전체 모음 페이지(인쇄용 배열). 라벨을 원래 크기 그대로 용지에 배열한다(축소·용지 맞춤 없음)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..data.products import Product
from ..layout.engine import DisplayList
from ..render.vector import MM_TO_PT, draw_on_reportlab

PAPERS = {"A4": (210.0, 297.0), "A3": (297.0, 420.0)}
SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "XXXL", "3XL", "4XL", "FREE", "F"]


class SheetError(ValueError):
    pass


@dataclass
class SheetOptions:
    paper: str = "A4"  # A4 | A3 | custom
    custom_w: float = 210.0
    custom_h: float = 297.0
    landscape: bool = False
    margin_top: float = 10.0
    margin_bottom: float = 10.0
    margin_left: float = 10.0
    margin_right: float = 10.0
    gap_x: float = 3.0
    gap_y: float = 3.0
    crop_marks: bool = True
    outline: bool = False  # 라벨 외곽선(확인용)
    group_by_code: bool = True  # 품번이 바뀌면 새 줄에서 시작
    color_break: str = "none"  # none | row(색상이 바뀌면 새 줄) | page(색상이 바뀌면 새 페이지)

    def page_size(self) -> tuple[float, float]:
        w, h = PAPERS.get(self.paper, (self.custom_w, self.custom_h))
        return (h, w) if self.landscape else (w, h)


def size_key(s: str):
    u = s.upper().strip()
    if u in SIZE_ORDER:
        return (0, SIZE_ORDER.index(u), "")
    m = re.match(r"^(\d+(?:\.\d+)?)", u)
    if m:
        return (1, float(m.group(1)), u)
    return (2, 0, u)


def sort_products(ps: list[Product]) -> list[Product]:
    return sorted(ps, key=lambda p: (p.get("상품코드"), p.get("한글색상"), size_key(p.get("사이즈"))))


@dataclass
class Placement:
    dl: DisplayList
    x: float
    y: float  # 페이지 좌측 상단 기준 mm


@dataclass
class SheetLayout:
    page_w: float
    page_h: float
    cols: int
    rows: int
    pages: list[list[Placement]] = field(default_factory=list)


def layout_sheet(items: list[tuple[Product, DisplayList]], opts: SheetOptions) -> SheetLayout:
    """items는 이미 출력수량만큼 반복된 목록. 같은 크기 라벨만 배열한다."""
    if not items:
        raise SheetError("배열할 라벨이 없습니다.")
    w, h = items[0][1].width_mm, items[0][1].height_mm
    if any((d.width_mm, d.height_mm) != (w, h) for _, d in items):
        raise SheetError("크기가 다른 라벨은 한 모음 페이지에 함께 배열할 수 없습니다.")
    pw, ph = opts.page_size()
    aw = pw - opts.margin_left - opts.margin_right
    ah = ph - opts.margin_top - opts.margin_bottom
    cols = int((aw + opts.gap_x + 1e-9) // (w + opts.gap_x))
    rows = int((ah + opts.gap_y + 1e-9) // (h + opts.gap_y))
    if cols < 1 or rows < 1:
        raise SheetError(f"라벨({w}×{h}mm)이 용지 인쇄 영역({aw:.1f}×{ah:.1f}mm)보다 큽니다. 축소하지 않습니다.")
    lay = SheetLayout(pw, ph, cols, rows)
    page: list[Placement] = []
    r = c = 0
    prev_code = prev_color = None
    for p, d in items:
        code = p.get("상품코드")
        color = (code, p.get("한글색상"), p.get("영문색상"))
        if prev_code is not None:
            code_changed = code != prev_code
            color_changed = color != prev_color
            to_page = opts.color_break == "page" and (color_changed or code_changed)
            to_row = (opts.group_by_code and code_changed) or (opts.color_break == "row" and color_changed)
            if to_page and (r, c) != (0, 0):
                lay.pages.append(page)
                page, r, c = [], 0, 0
            elif to_row and c != 0:
                r, c = r + 1, 0
        if r >= rows:
            lay.pages.append(page)
            page, r, c = [], 0, 0
        page.append(Placement(d, opts.margin_left + c * (w + opts.gap_x), opts.margin_top + r * (h + opts.gap_y)))
        prev_code, prev_color = code, color
        c += 1
        if c >= cols:
            r, c = r + 1, 0
    if page:
        lay.pages.append(page)
    return lay


def _crop_marks(c, pl: Placement, page_h: float, length: float = 3.0, offset: float = 1.0):
    c.setLineWidth(0.25)
    c.setStrokeColorRGB(0, 0, 0)
    x0, y0, x1, y1 = pl.x, pl.y, pl.x + pl.dl.width_mm, pl.y + pl.dl.height_mm

    def line(ax, ay, bx, by):
        c.line(ax * MM_TO_PT, (page_h - ay) * MM_TO_PT, bx * MM_TO_PT, (page_h - by) * MM_TO_PT)

    for x in (x0, x1):
        line(x, y0 - offset, x, y0 - offset - length)
        line(x, y1 + offset, x, y1 + offset + length)
    for y in (y0, y1):
        line(x0 - offset, y, x0 - offset - length, y)
        line(x1 + offset, y, x1 + offset + length, y)


def write_sheet_pdf(lay: SheetLayout, path: str | Path, opts: SheetOptions, title: str = "") -> Path:
    from reportlab.pdfgen import canvas

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(p), pagesize=(lay.page_w * MM_TO_PT, lay.page_h * MM_TO_PT), pageCompression=1)
    c.setTitle(title or p.stem)
    c.setCreator("EASYBUY LABEL MAKER")
    for page in lay.pages:
        for pl in page:
            ox = pl.x * MM_TO_PT
            oy = (lay.page_h - pl.y - pl.dl.height_mm) * MM_TO_PT
            draw_on_reportlab(c, pl.dl, ox, oy)
            if opts.outline:
                c.setLineWidth(0.2)
                c.setStrokeColorRGB(0.6, 0.6, 0.6)
                c.rect(ox, oy, pl.dl.width_mm * MM_TO_PT, pl.dl.height_mm * MM_TO_PT, fill=0, stroke=1)
            if opts.crop_marks:
                # 재단선이 옆 라벨을 침범하지 않도록 간격 안에서만 그린다
                length = max(0.0, min(3.0, min(opts.gap_x, opts.gap_y) - 1.0)) if (lay.cols > 1 or lay.rows > 1) else 3.0
                if length > 0:
                    _crop_marks(c, pl, lay.page_h, length=length)
        c.showPage()
    c.save()
    return p
