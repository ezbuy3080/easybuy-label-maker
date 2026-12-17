"""전체 모음 페이지(인쇄용 배열). 라벨을 원래 크기 그대로 용지에 배열한다(축소·용지 맞춤 없음)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..data.products import Product
from ..layout.engine import BarItem, DisplayList, ImageItem, PathItem, RectItem, ShapeItem
from ..render.vector import MM_TO_PT, draw_on_reportlab

PAPERS = {"A4": (210.0, 297.0), "A3": (297.0, 420.0)}
SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "XXXL", "3XL", "4XL", "FREE", "F"]


class SheetError(ValueError):
    pass


@dataclass
class SheetOptions:
    paper: str = "FIT"  # FIT(기본) | A4 | A3 | custom; FIT(실제 크기: 색상마다 한 줄, 용지 크기를 내용에 맞춤)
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
    formats: tuple = ("pdf",)  # pdf(여러 쪽 1개 파일) | eps | svg | png(쪽마다 파일 1개)
    png_dpi: int = 600
    png_cut_lines: bool = True  # PNG에 택 모양·펀칭(재단선)을 회색 선으로 표시
    cut_style: str = "spot"  # spot=별색 CutContour(인쇄 안 됨) | print=회색 인쇄선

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
    if opts.paper == "FIT":
        return _layout_fit(items, opts, w, h)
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


def _layout_fit(items, opts: SheetOptions, w: float, h: float) -> SheetLayout:
    """실제 크기 배치: 품번+색상마다 한 줄, 사이즈 순서대로 옆으로 나열(개수 제한 없음). 용지는 내용 크기에 맞춘 한 장."""
    rows: list[list] = []
    prev = None
    for p, d in items:
        key = (p.get("상품코드"), p.get("한글색상"), p.get("영문색상"))
        if key != prev:
            rows.append([])
            prev = key
        rows[-1].append(d)
    cols = max(len(r) for r in rows)
    pw = opts.margin_left + opts.margin_right + cols * w + (cols - 1) * opts.gap_x
    ph = opts.margin_top + opts.margin_bottom + len(rows) * h + (len(rows) - 1) * opts.gap_y
    lay = SheetLayout(pw, ph, cols, len(rows))
    page = [Placement(d, opts.margin_left + c * (w + opts.gap_x), opts.margin_top + r * (h + opts.gap_y))
            for r, row in enumerate(rows) for c, d in enumerate(row)]
    lay.pages.append(page)
    return lay


def _crop_len(lay: "SheetLayout", opts: SheetOptions) -> float:
    # 재단선이 옆 라벨을 침범하지 않도록 간격 안에서만 그린다
    return max(0.0, min(3.0, min(opts.gap_x, opts.gap_y) - 1.0)) if (lay.cols > 1 or lay.rows > 1) else 3.0


def _shift_ops(ops, dx: float, dy: float):
    out = []
    for op in ops:
        if op[0] == "Z":
            out.append(op)
        else:
            v = list(op[1:])
            out.append((op[0], *[v[i] + (dx if i % 2 == 0 else dy) for i in range(len(v))]))
    return out


def page_displaylist(lay: "SheetLayout", page: list[Placement], opts: SheetOptions) -> DisplayList:
    """한 쪽을 하나의 DisplayList(용지 크기, mm)로 합친다. EPS·SVG·PNG 출력과 재판독에 쓴다(좌표 이동만, 크기 변경 없음)."""
    out = DisplayList(lay.page_w, lay.page_h, "#FFFFFF")
    out.items.append(RectItem(0, 0, lay.page_w, lay.page_h, fill="#FFFFFF", element_id="_page"))
    clen = _crop_len(lay, opts)
    for pl in page:
        dx, dy = pl.x, pl.y
        for it in pl.dl.items:
            if isinstance(it, (RectItem, BarItem, ImageItem)):
                d = dict(it.__dict__)
                d["x"], d["y"] = it.x + dx, it.y + dy
                out.items.append(type(it)(**d))
            elif isinstance(it, PathItem):
                out.items.append(PathItem(_shift_ops(it.ops, dx, dy), it.color, it.element_id, it.evenodd))
            elif isinstance(it, ShapeItem):
                out.items.append(ShapeItem(_shift_ops(it.ops, dx, dy), it.fill, it.stroke, it.stroke_width, it.role, it.element_id))
        if opts.outline:
            out.items.append(RectItem(dx, dy, pl.dl.width_mm, pl.dl.height_mm, stroke="#999999", stroke_width=0.07))
        if opts.crop_marks and clen > 0:
            x0, y0, x1, y1 = dx, dy, dx + pl.dl.width_mm, dy + pl.dl.height_mm
            segs = []
            for x in (x0, x1):
                segs += [(x, y0 - 1, x, y0 - 1 - clen), (x, y1 + 1, x, y1 + 1 + clen)]
            for y in (y0, y1):
                segs += [(x0 - 1, y, x0 - 1 - clen, y), (x1 + 1, y, x1 + 1 + clen, y)]
            for ax, ay, bx, by in segs:
                out.items.append(ShapeItem([("M", ax, ay), ("L", bx, by)], "", "#000000", 0.25 * 25.4 / 72, "print", "_crop"))
    return out


VERIFY_CHUNK_MM = 600.0


def verify_page(lay: "SheetLayout", page: list[Placement], opts: SheetOptions, dpi: int = 600) -> tuple[bool, str]:
    """쪽 전체를 렌더링해 모든 바코드를 다시 읽고, 배치한 번호 목록과 정확히 같은지 확인한다."""
    from collections import Counter

    from ..render.qt_render import image_to_numpy_gray, render_image
    from ..verify.reread import _zxing_read

    from ..verify.reread import expected_values

    want = Counter(v for pl in page for v in expected_values(pl.dl))
    got: Counter = Counter()
    # 줄(같은 y)마다 잘라서 읽는다: 큰 실제 크기 용지도 메모리를 적게 쓰고, 좌표는 그대로(이동만)
    for y in sorted({pl.y for pl in page}):
        row = sorted((pl for pl in page if pl.y == y), key=lambda pl: pl.x)
        top = max(0.0, y - opts.gap_y)
        hh = max(pl.dl.height_mm for pl in row) + 2 * opts.gap_y
        # 한 줄이 아주 길면(색상별 한 줄에 사이즈·수량이 많을 때) 가로로도 나눠 읽는다. 라벨은 자르지 않는다.
        chunks: list[list[Placement]] = [[]]
        for pl in row:
            if chunks[-1] and pl.x + pl.dl.width_mm - chunks[-1][0].x > VERIFY_CHUNK_MM:
                chunks.append([])
            chunks[-1].append(pl)
        for chunk in chunks:
            left = max(0.0, chunk[0].x - opts.gap_x)
            ww = max(pl.x + pl.dl.width_mm for pl in chunk) - left + opts.gap_x
            strip = SheetLayout(ww, hh, lay.cols, lay.rows)
            moved = [Placement(pl.dl, pl.x - left, pl.y - top) for pl in chunk]
            got += Counter(_zxing_read(image_to_numpy_gray(render_image(page_displaylist(strip, moved, opts), dpi))))
    if got == want:
        return True, f"{sum(want.values())}개 모두 판독"
    return False, f"판독 불일치: 배치 {sum(want.values())}개, 판독 {sum(got.values())}개, 누락 {dict(want - got)}, 초과 {dict(got - want)}"


def write_sheet_files(lay: "SheetLayout", base: Path, opts: SheetOptions, title: str = "") -> list[Path]:
    """선택한 형식으로 저장. PDF는 여러 쪽 1개 파일, EPS·SVG·PNG는 쪽마다 파일 1개(_1쪽, _2쪽…)."""
    from ..render.qt_render import write_png
    from ..render.vector import write_eps, write_svg

    for i, page in enumerate(lay.pages, 1):
        ok, msg = verify_page(lay, page, opts)
        if not ok:
            raise SheetError(f"{i}쪽 재판독 실패로 전체 모음을 저장하지 않았습니다. {msg}")
    paths: list[Path] = []
    if "pdf" in opts.formats:
        paths.append(write_sheet_pdf(lay, _unique(base.with_suffix(".pdf")), opts, title))
    n = len(lay.pages)
    for fmt in ("eps", "svg", "png"):
        if fmt not in opts.formats:
            continue
        for i, page in enumerate(lay.pages, 1):
            dl = page_displaylist(lay, page, opts)
            stem = base.name + (f"_{i}쪽" if n > 1 else "")
            p = _unique(base.parent / f"{stem}.{fmt}")
            p.parent.mkdir(parents=True, exist_ok=True)
            if fmt == "eps":
                write_eps(dl, p, title)
            elif fmt == "svg":
                write_svg(dl, p, title)
            else:
                dpi = opts.png_dpi
                while ((dl.width_mm * dl.height_mm) * (dpi / 25.4) ** 2 > 150e6
                       or max(dl.width_mm, dl.height_mm) * dpi / 25.4 > 65000) and dpi > 150:
                    dpi //= 2  # 아주 큰 실제 크기 용지: 메모리 한도(약 1.5억 화소) 안으로 해상도를 낮춤
                if dpi != opts.png_dpi:
                    p = _unique(p.with_name(f"{p.stem}_{dpi}dpi{p.suffix}"))
                write_png(dl, p, dpi, opts.png_cut_lines)
            paths.append(p)
    return paths


def _unique(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem}_{i}{p.suffix}")
        if not q.exists():
            return q
        i += 1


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
                length = _crop_len(lay, opts)
                if length > 0:
                    _crop_marks(c, pl, lay.page_h, length=length)
        c.showPage()
    c.save()
    return p
