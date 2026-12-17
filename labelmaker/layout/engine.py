"""레이아웃 엔진: 템플릿 + 상품 데이터 → mm 좌표 도형 목록(DisplayList) + 검사 결과.

미리보기(Qt)와 모든 출력 형식(PDF/SVG/EPS/PNG)은 이 도형 목록 하나만 그린다.
따라서 화면과 출력의 좌표 체계가 구조적으로 같다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..barcode import ean13
from ..data.products import format_price
from .fonts import PT_TO_MM, FontNotFound, LoadedFont, get_font, scaled
from .template import FIELD_RE, KNOWN_FIELDS, OPTIONAL_FIELDS, BarcodeElement, ImageElement, ShapeElement, Template, TextElement

EPS = 1e-6


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    def intersects(self, o: "Rect", tol: float = 0.0) -> bool:
        return self.x < o.x2 - tol and o.x < self.x2 - tol and self.y < o.y2 - tol and o.y < self.y2 - tol

    def inside(self, o: "Rect", tol: float = 1e-6) -> bool:
        return self.x >= o.x - tol and self.y >= o.y - tol and self.x2 <= o.x2 + tol and self.y2 <= o.y2 + tol

    @staticmethod
    def union(rs: list["Rect"]) -> "Rect | None":
        if not rs:
            return None
        x, y = min(r.x for r in rs), min(r.y for r in rs)
        return Rect(x, y, max(r.x2 for r in rs) - x, max(r.y2 for r in rs) - y)


@dataclass
class PathItem:
    ops: list[tuple]  # ('M',x,y) ('L',x,y) ('C',x1,y1,x2,y2,x,y) ('Z',) — mm, y 아래쪽
    color: str = "#000000"
    element_id: str = ""
    evenodd: bool = False  # 채우기 규칙(기본 nonzero). 벡터 로고에서 사용
    fill: bool = True  # False면 선만(벡터 로고의 선 경로)
    stroke_width: float = 0.0  # mm. >0이면 같은 색(stroke_color가 있으면 그 색)으로 외곽선(각진 이음, 평평한 끝)
    stroke_color: str = ""


@dataclass
class BarItem:
    """바코드 막대. PNG 출력 시 픽셀 정렬 대상."""
    x: float
    y: float
    w: float
    h: float
    color: str = "#000000"
    element_id: str = ""


@dataclass
class RectItem:
    x: float
    y: float
    w: float
    h: float
    fill: str | None = None
    stroke: str | None = None
    stroke_width: float = 0.0
    element_id: str = ""


@dataclass
class ImageItem:
    path: str
    x: float
    y: float
    w: float
    h: float
    element_id: str = ""


@dataclass
class ShapeItem:
    """도형(선/채움). role: print=인쇄, cut=재단선(별색 CutContour), guide=화면 안내선(파일에 출력 안 함)."""
    ops: list[tuple]
    fill: str = ""
    stroke: str = ""
    stroke_width: float = 0.0
    role: str = "print"
    element_id: str = ""
    dash: tuple = ()  # 점선(선 길이, 간격, …) mm. 빈 값이면 실선


@dataclass
class LabelIssue:
    level: str  # 오류 | 경고
    element_id: str
    message: str


@dataclass
class ElementLayout:
    element_id: str
    box: Rect  # 요소 영역(편집기 선택 상자)
    ink: list[Rect] = field(default_factory=list)  # 실제 그려진 영역(겹침 검사용)
    text_bottom: float = 0.0  # y_after 기준
    size_pt_used: float = 0.0
    letter_spacing_used: float = 0.0


@dataclass
class DisplayList:
    width_mm: float
    height_mm: float
    background: str
    items: list = field(default_factory=list)
    layouts: dict[str, ElementLayout] = field(default_factory=dict)
    issues: list[LabelIssue] = field(default_factory=list)
    barcode_value: str = ""  # 첫 번째 바코드(호환용)
    barcode_geometry: ean13.BarcodeGeometry | None = None
    barcodes: list = field(default_factory=list)  # [(요소 id, 번호, BarcodeGeometry)] 라벨 안 모든 바코드

    @property
    def barcode_values(self) -> list[str]:
        return [v for _i, v, _g in self.barcodes]

    @property
    def ok(self) -> bool:
        return not any(i.level == "오류" for i in self.issues)

    def errors(self) -> list[str]:
        return [i.message for i in self.issues if i.level == "오류"]


# ---------------------------------------------------------------- 텍스트

def substitute(content: str, values: dict[str, str]) -> tuple[str, list[str]]:
    """{필드} 치환. 비어 있는 필드 목록을 함께 돌려준다(빈 값으로 출력하지 않기 위해)."""
    missing: list[str] = []

    def rep(m):
        key = m.group(1)
        if key not in KNOWN_FIELDS:
            missing.append(f"알 수 없는 필드 {{{key}}}")
            return ""
        v = (values.get(key) or "").strip()
        if not v:
            if key not in OPTIONAL_FIELDS:
                missing.append(key)
            return ""
        if key == "판매가격":
            v = format_price(v)
        return v

    out = FIELD_RE.sub(rep, content)
    if any(f"{{{k}}}" in content for k in OPTIONAL_FIELDS):
        out = "\n".join(re.sub(r" {2,}", " ", line).strip() for line in out.split("\n"))
    return out, missing


def _break_long_word(word: str, font: LoadedFont, size: float, ls: float, width: float) -> list[str]:
    parts, cur = [], ""
    for ch in word:
        if cur and font.text_width_mm(cur + ch, size, ls) > width + EPS:
            parts.append(cur); cur = ch
        else:
            cur += ch
    if cur:
        parts.append(cur)
    return parts


ZWSP = "\u200b"  # 줄바꿈 가능 자리(폭 0)


def wrap_text(text: str, font: LoadedFont, size: float, ls: float, width: float, wrap: bool,
              first_indent: float = 0.0) -> list[str]:
    """공백에서 줄을 바꾼다. 보이지 않는 줄바꿈 자리(U+200B)는 넘칠 때만 그 자리에서 공백 없이 바꾼다."""
    import re as _re
    out: list[str] = []
    for para in text.split("\n"):
        if not wrap:
            out.append(para.replace(ZWSP, "")); continue
        toks = _re.split(f"([ {ZWSP}])", para)
        words, seps = toks[0::2], [""] + toks[1::2]
        line = ""
        for w, sep in zip(words, seps):
            cand = w if not line else f"{line}{' ' if sep == ' ' else ''}{w}"
            avail = width - (first_indent if not out else 0.0)
            if font.text_width_mm(cand, size, ls) <= avail + EPS:
                line = cand
                continue
            if line:
                out.append(line)
            if font.text_width_mm(w, size, ls) <= width + EPS:
                line = w
            else:  # 한 단어가 한 줄보다 길면 글자 단위로 나눈다
                pieces = _break_long_word(w, font, size, ls, width)
                out.extend(pieces[:-1]); line = pieces[-1]
        out.append(line)
    return out


def _glyph_ops(font: LoadedFont, ch: str, x0: float, baseline: float, size: float) -> list[tuple]:
    s = font.scale(size)
    ops = []
    for op in font.outline(ch):
        if op[0] == "Z":
            ops.append(op); continue
        pts = op[1:]
        conv = []
        for i in range(0, len(pts), 2):
            conv += [x0 + pts[i] * s, baseline - pts[i + 1] * s]
        ops.append((op[0], *conv))
    return ops


def _ops_bounds(ops: list[tuple]) -> Rect | None:
    xs, ys = [], []
    for op in ops:
        xs += [op[i] for i in range(1, len(op), 2)]
        ys += [op[i] for i in range(2, len(op), 2)]
    if not xs:
        return None
    return Rect(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def draw_line(font: LoadedFont, text: str, x: float, baseline: float, size: float, ls_pt: float,
              extra_gap: float = 0.0) -> tuple[list[tuple], Rect | None]:
    ops: list[tuple] = []
    cx = x
    s = font.scale(size)
    for ch in text:
        if not ch.isspace():
            ops += _glyph_ops(font, ch, cx, baseline, size)
        cx += font.advance(ch) * s + ls_pt * PT_TO_MM + extra_gap
    return ops, _ops_bounds(ops)


def layout_text(el: TextElement, values: dict[str, str], dl: DisplayList, y_override: float | None) -> None:
    y = el.y if y_override is None else y_override
    box = Rect(el.x, y, el.w, el.h)
    lay = ElementLayout(el.id, box, text_bottom=y, size_pt_used=el.size_pt)
    dl.layouts[el.id] = lay
    label = el.name or el.id
    text, missing = substitute(el.content, values)
    if missing:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 데이터 누락: {', '.join(missing)}"))
        return
    try:
        font = get_font(el.font)
    except FontNotFound:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 글꼴 '{el.font}'이(가) 이 PC에 없습니다. 대체하지 않고 출력을 막습니다."))
        return
    miss_ch = font.missing_chars(text.replace(ZWSP, ""))
    if miss_ch:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 글꼴에 없는 글자: {' '.join(miss_ch)}"))
    wp = getattr(el, "width_pct", 100.0) or 100.0
    if not 50.0 <= wp <= 200.0:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 장평 {wp}%는 허용 범위(50~200%) 밖입니다."))
        return
    font = scaled(font, wp)

    def attempt(sz: float, ls: float):
        ln = wrap_text(text, font, sz, ls, el.w, el.wrap, el.first_line_indent)
        lh_ = sz * PT_TO_MM * el.line_spacing
        wd = max(font.text_width_mm(l, sz, ls) + (el.first_line_indent if i == 0 else 0.0) for i, l in enumerate(ln))
        ok = len(ln) <= el.max_lines and len(ln) * lh_ <= el.h + 0.01 and wd <= el.w + 0.01
        return ok, ln, lh_, wd

    size, ls = el.size_pt, el.letter_spacing_pt
    fits, lines, lh, widest = attempt(size, ls)
    # 1) 자간 먼저(글자 크기 유지)
    if not fits and el.auto_tighten:
        t = ls
        while t - 0.05 >= el.min_letter_spacing_pt - EPS:
            t = round(t - 0.05, 2)
            ok, ln, l_h, wd = attempt(size, t)
            if ok:
                fits, lines, lh, widest, ls = ok, ln, l_h, wd, t
                break
        else:
            if el.auto_shrink:
                ls = el.min_letter_spacing_pt
    # 2) 그래도 넘치고 명시적으로 허용한 경우에만 크기 축소
    if not fits and el.auto_shrink:
        sz = size
        while sz - 0.25 >= el.min_size_pt - EPS:
            sz = round(sz - 0.25, 2)
            ok, ln, l_h, wd = attempt(sz, ls)
            if ok:
                fits, lines, lh, widest, size = ok, ln, l_h, wd, sz
                break
    lay.size_pt_used = size
    lay.letter_spacing_used = ls
    if ls != el.letter_spacing_pt and fits:
        dl.issues.append(LabelIssue("경고", el.id, f"[{label}] 자간 자동 조정: {el.letter_spacing_pt}pt → {ls}pt"))
    if size != el.size_pt:
        dl.issues.append(LabelIssue("경고", el.id, f"[{label}] 자동 축소 적용: {el.size_pt}pt → {size}pt"))
    if len(lines) > el.max_lines:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 텍스트 넘침: {len(lines)}줄 필요, 최대 {el.max_lines}줄 ('{text.replace(ZWSP, "")}')"))
    if widest > el.w + 0.01:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 텍스트 폭 초과: {widest:.2f}mm > 영역 {el.w:.2f}mm ('{text}')"))
    if len(lines) * lh > el.h + 0.01:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 텍스트 높이 초과: {len(lines) * lh:.2f}mm > 영역 {el.h:.2f}mm"))

    block_h = len(lines) * lh
    top = y if el.valign == "top" else (y + (el.h - block_h) / 2 if el.valign == "middle" else y + el.h - block_h)
    asc = font.ascent * font.scale(size)
    desc = -font.descent * font.scale(size)
    all_ops: list[tuple] = []
    for i, line in enumerate(lines):
        baseline = top + i * lh + (lh - (asc + desc)) / 2 + asc
        lw = font.text_width_mm(line, size, ls)
        if i == 0 and el.first_line_indent:
            lw += el.first_line_indent
        gap = 0.0
        if el.align == "center":
            x = el.x + (el.w - lw) / 2
        elif el.align == "right":
            x = el.x + el.w - lw
        elif el.align == "distribute" and len(line) > 1:
            x = el.x
            gap = max(0.0, (el.w - lw) / (len(line) - 1))
        else:
            x = el.x
        if i == 0 and el.first_line_indent and el.align in ("left", "distribute"):
            x += el.first_line_indent
        ops, bounds = draw_line(font, line, x, baseline, size, ls, gap)
        all_ops += ops
        if bounds:
            lay.ink.append(bounds)
    lay.text_bottom = top + block_h
    if all_ops:
        sw = max(0.0, el.stroke_pt) * PT_TO_MM
        if sw:
            lay.ink = [Rect(r.x - sw / 2, r.y - sw / 2, r.w + sw, r.h + sw) for r in lay.ink]
        dl.items.append(PathItem(all_ops, el.color, el.id, stroke_width=sw))


# ---------------------------------------------------------------- 바코드

def layout_barcode(el: BarcodeElement, values: dict[str, str], dl: DisplayList) -> None:
    label = el.name or el.id
    code, missing = substitute(el.content, values)
    total_h_guess = (el.bar_height_mm or ean13.standard_bar_height(el.width_mm)) * 1.15
    lay = ElementLayout(el.id, Rect(el.x, el.y, el.width_mm, total_h_guess))
    dl.layouts[el.id] = lay
    if missing:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 바코드 번호 누락"))
        return
    bar_h = el.bar_height_mm or None  # 0 또는 비움 = 표준 비율 높이
    h_errs, h_warns = ean13.check_bar_height(el.width_mm, bar_h)
    errs = ean13.validate(code) + ean13.check_size(el.width_mm) + h_errs
    if errs:
        for e in errs:
            dl.issues.append(LabelIssue("오류", el.id, f"[{label}] {e}"))
        return
    for w in h_warns:
        dl.issues.append(LabelIssue("경고", el.id, f"[{label}] {w}"))
    geo = ean13.build_geometry(code, el.width_mm, bar_h)
    if dl.barcode_geometry is None:
        dl.barcode_value = code
        dl.barcode_geometry = geo
    dl.barcodes.append((el.id, code, geo))
    for b in geo.bars:
        dl.items.append(BarItem(el.x + b.x_mm, el.y, b.width_mm, b.height_mm, el.color, el.id))
    try:
        font = get_font(el.digit_font)
    except FontNotFound:
        dl.issues.append(LabelIssue("오류", el.id, f"[{label}] 고유번호 글꼴 '{el.digit_font}'이(가) 없습니다."))
        return
    size = el.digit_size_pt
    cap = font.cap_height * font.scale(size)
    baseline = el.y + geo.digit_top_mm + cap
    ops_all: list[tuple] = []
    max_digit_w = 0.0
    for d in geo.digits:
        w = font.text_width_mm(d.char, size)
        max_digit_w = max(max_digit_w, w)
        ops, _ = draw_line(font, d.char, el.x + d.center_x_mm - w / 2, baseline, size, 0.0)
        ops_all += ops
    dl.items.append(PathItem(ops_all, el.color, el.id))
    # 숫자 배치 검사: 숫자 폭이 7X 칸을 넘으면 표준 배치와 충돌
    slot = geo.digits[0].slot_width_mm
    if max_digit_w > slot - geo.x_dim_mm * 0.5:
        dl.issues.append(LabelIssue("오류", el.id,
            f"[{label}] 고유번호 {size}pt가 숫자 칸({slot:.2f}mm)보다 넓어 표준 배치와 충돌합니다(숫자 폭 {max_digit_w:.2f}mm). 글자 크기를 임의로 바꾸지 않습니다."))
    # 일반 바 하단 아래 숫자 / 가드바 연장
    total_h = max(geo.guard_height_mm, geo.digit_top_mm + cap)
    lay.box = Rect(el.x, el.y, geo.width_mm, total_h)
    lay.ink = [lay.box]
    lay.text_bottom = el.y + total_h


def resolve_image_path(path: str) -> str:
    """절대 경로가 아니면 기본 템플릿 폴더 기준(동봉 로고 assets/…)으로 찾는다."""
    from pathlib import Path
    from .template import builtin_dir
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        q = builtin_dir() / p
        if q.exists():
            return str(q)
    return str(p)


def layout_image(el: ImageElement, dl: DisplayList) -> None:
    from pathlib import Path
    lay = ElementLayout(el.id, Rect(el.x, el.y, el.w, el.h))
    lay.ink = [lay.box]
    dl.layouts[el.id] = lay
    path = resolve_image_path(el.path)
    if not Path(path).exists():
        dl.issues.append(LabelIssue("오류", el.id, f"[{el.name}] 이미지 파일이 없습니다: {el.path}"))
        return
    if path.lower().endswith(".json"):  # 벡터 로고(AI·PDF에서 가져온 윤곽선): 비율 유지, 상자 가운데
        from ..data.logo_import import load_vector_logo
        try:
            v = load_vector_logo(path)
        except Exception as ex:  # noqa: BLE001
            dl.issues.append(LabelIssue("오류", el.id, f"[{el.name}] 벡터 로고를 읽을 수 없습니다: {ex}"))
            return
        sc = min(el.w / v["width_mm"], el.h / v["height_mm"])
        ox = el.x + (el.w - v["width_mm"] * sc) / 2
        oy = el.y + (el.h - v["height_mm"] * sc) / 2
        for pth in v["paths"]:
            ops = [op if op[0] == "Z" else (op[0], *[(ox + c * sc) if i % 2 == 0 else (oy + c * sc)
                                                    for i, c in enumerate(op[1:])]) for op in pth["ops"]]
            dl.items.append(PathItem(ops, pth["color"], el.id, pth.get("evenodd", False),
                                     fill=pth.get("fill", True), stroke_width=pth.get("stroke_mm", 0.0) * sc,
                                     stroke_color=pth.get("stroke", "")))
        return
    dl.items.append(ImageItem(path, el.x, el.y, el.w, el.h, el.id))


# ---------------------------------------------------------------- 도형

K_ARC = 0.5522847498


def rrect_ops(x: float, y: float, w: float, h: float, rtl: float, rtr: float, rbr: float, rbl: float) -> list[tuple]:
    """모서리마다 반지름이 다른 둥근 사각형(시계 방향, y 아래쪽)."""
    lim = min(w, h) / 2
    rtl, rtr, rbr, rbl = (max(0.0, min(r, lim)) for r in (rtl, rtr, rbr, rbl))
    k = K_ARC
    ops: list[tuple] = [("M", x + rtl, y), ("L", x + w - rtr, y)]
    if rtr:
        ops.append(("C", x + w - rtr + k * rtr, y, x + w, y + rtr - k * rtr, x + w, y + rtr))
    ops.append(("L", x + w, y + h - rbr))
    if rbr:
        ops.append(("C", x + w, y + h - rbr + k * rbr, x + w - rbr + k * rbr, y + h, x + w - rbr, y + h))
    ops.append(("L", x + rbl, y + h))
    if rbl:
        ops.append(("C", x + rbl - k * rbl, y + h, x, y + h - rbl + k * rbl, x, y + h - rbl))
    ops.append(("L", x, y + rtl))
    if rtl:
        ops.append(("C", x, y + rtl - k * rtl, x + rtl - k * rtl, y, x + rtl, y))
    ops.append(("Z",))
    return ops


def rrect_ops_xy(x: float, y: float, w: float, h: float, rx: float, ry: float) -> list[tuple]:
    """네 모서리가 같은 타원 모서리(가로 반지름 rx, 세로 반지름 ry)인 둥근 사각형."""
    rx, ry = max(0.0, min(rx, w / 2)), max(0.0, min(ry, h / 2))
    kx, ky = K_ARC * rx, K_ARC * ry
    return [("M", x + rx, y), ("L", x + w - rx, y),
            ("C", x + w - rx + kx, y, x + w, y + ry - ky, x + w, y + ry), ("L", x + w, y + h - ry),
            ("C", x + w, y + h - ry + ky, x + w - rx + kx, y + h, x + w - rx, y + h), ("L", x + rx, y + h),
            ("C", x + rx - kx, y + h, x, y + h - ry + ky, x, y + h - ry), ("L", x, y + ry),
            ("C", x, y + ry - ky, x + rx - kx, y, x + rx, y), ("Z",)]


def parse_dash(text: str) -> tuple[float, ...] | None:
    """'0.69 0.35' → (0.69, 0.35). 비우면 (). 잘못된 값이면 None."""
    parts = (text or "").replace(",", " ").split()
    if not parts:
        return ()
    try:
        vals = tuple(float(v) for v in parts)
    except ValueError:
        return None
    if any(v < 0 for v in vals) or not any(v > 0 for v in vals):
        return None
    return vals if len(vals) % 2 == 0 else vals * 2


def ellipse_ops(x: float, y: float, w: float, h: float) -> list[tuple]:
    rx, ry, cx, cy, k = w / 2, h / 2, x + w / 2, y + h / 2, K_ARC
    return [("M", cx + rx, cy),
            ("C", cx + rx, cy + k * ry, cx + k * rx, cy + ry, cx, cy + ry),
            ("C", cx - k * rx, cy + ry, cx - rx, cy + k * ry, cx - rx, cy),
            ("C", cx - rx, cy - k * ry, cx - k * rx, cy - ry, cx, cy - ry),
            ("C", cx + k * rx, cy - ry, cx + rx, cy - k * ry, cx + rx, cy), ("Z",)]


def shape_ops(el: ShapeElement) -> list[tuple]:
    x, y, w, h, r = el.x, el.y, el.w, el.h, el.radius
    if el.shape == "rounded":
        ry = getattr(el, "radius_y", 0.0) or 0.0
        if ry > 0 and abs(ry - r) > 1e-9:
            return rrect_ops_xy(x, y, w, h, r, ry)
        return rrect_ops(x, y, w, h, r, r, r, r)
    if el.shape == "arch":
        ra = r if r > 0 else w / 2
        return rrect_ops(x, y, w, h, ra, ra, 0, 0)
    if el.shape == "ellipse":
        return ellipse_ops(x, y, w, h)
    if el.shape == "line":
        return [("M", x, y), ("L", x + w, y + h)]
    return rrect_ops(x, y, w, h, 0, 0, 0, 0)


def _is_white(c: str) -> bool:
    return c.strip().upper() in ("#FFF", "#FFFFFF", "WHITE")


def layout_shape(el: ShapeElement, dl: DisplayList, label_w: float, label_h: float) -> None:
    name = el.name or el.id
    x2, y2 = el.x + el.w, el.y + el.h
    box = Rect(min(el.x, x2), min(el.y, y2), abs(el.w), abs(el.h))
    lay = ElementLayout(el.id, box)
    dl.layouts[el.id] = lay
    if el.shape not in ("rect", "rounded", "arch", "ellipse", "line"):
        dl.issues.append(LabelIssue("오류", el.id, f"[{name}] 알 수 없는 도형 종류: {el.shape}"))
        return
    fill = "" if el.shape == "line" else el.fill.strip()
    stroke = el.stroke.strip() if el.stroke_width > 0 else ""
    if not fill and not stroke:
        dl.issues.append(LabelIssue("경고", el.id, f"[{name}] 선과 채우기가 모두 없어 보이지 않습니다."))
    if el.role == "print" and fill and not _is_white(fill):
        lay.ink = [box]  # 채운 도형은 다른 요소(특히 바코드)와 겹치면 안 됨
    elif el.role != "guide" and not box.inside(Rect(0, 0, label_w, label_h), tol=1e-6):
        dl.issues.append(LabelIssue("오류", el.id, f"[{name}] 라벨 밖으로 나갑니다."))
    dash = parse_dash(getattr(el, "dash", ""))
    if dash is None:
        dl.issues.append(LabelIssue("오류", el.id, f"[{name}] 점선 값을 읽을 수 없습니다: '{el.dash}' (예: 0.7 0.35)"))
        dash = ()
    dl.items.append(ShapeItem(shape_ops(el), fill, stroke, el.stroke_width, el.role, el.id, dash))


# ---------------------------------------------------------------- 전체

def _order(elements: list) -> list:
    ids = {e.id for e in elements}
    done: list = []
    placed: set[str] = set()
    pending = list(elements)
    while pending:
        progressed = False
        for e in list(pending):
            ref = getattr(e, "y_after", None)
            if not ref or ref not in ids or ref in placed:
                done.append(e); placed.add(e.id); pending.remove(e); progressed = True
        if not progressed:  # 순환 참조
            done += pending
            break
    return done


def render_label(t: Template, values: dict[str, str]) -> DisplayList:
    dl = DisplayList(t.width_mm, t.height_mm, t.background)
    dl.items.append(RectItem(0, 0, t.width_mm, t.height_mm, fill=t.background, element_id="_background"))
    for el in _order([e for e in t.elements if e.visible]):
        if isinstance(el, TextElement):
            yo = None
            if el.y_after and el.y_after in dl.layouts:
                yo = dl.layouts[el.y_after].text_bottom + el.y_gap
            layout_text(el, values, dl, yo)
        elif isinstance(el, BarcodeElement):
            layout_barcode(el, values, dl)
        elif isinstance(el, ImageElement):
            layout_image(el, dl)
        elif isinstance(el, ShapeElement):
            layout_shape(el, dl, t.width_mm, t.height_mm)
    if t.border_show:
        hw = t.border_width_mm / 2
        dl.items.append(RectItem(hw, hw, t.width_mm - 2 * hw, t.height_mm - 2 * hw, stroke="#000000",
                                 stroke_width=t.border_width_mm, element_id="_border"))
    check_collisions(t, dl)
    return dl


def check_collisions(t: Template, dl: DisplayList) -> None:
    label = Rect(0, 0, t.width_mm, t.height_mm)
    m = t.safe_margin_mm
    safe = Rect(m, m, t.width_mm - 2 * m, t.height_mm - 2 * m)
    names = {e.id: (e.name or e.id) for e in t.elements}
    lays = list(dl.layouts.values())
    for lay in lays:
        for r in lay.ink:
            if not r.inside(label):
                dl.issues.append(LabelIssue("오류", lay.element_id, f"[{names.get(lay.element_id)}] 라벨 밖으로 나갑니다."))
                break
            if not r.inside(safe):
                dl.issues.append(LabelIssue("오류", lay.element_id, f"[{names.get(lay.element_id)}] 인쇄 안전영역({m}mm)을 침범합니다."))
                break
    for i, a in enumerate(lays):
        for b in lays[i + 1:]:
            hit = any(ra.intersects(rb) for ra in a.ink for rb in b.ink)
            if hit:
                is_bc = (dl.barcode_geometry is not None and
                         any(isinstance(e, BarcodeElement) and e.id in (a.element_id, b.element_id) for e in t.elements))
                what = "바코드(Quiet Zone 포함) 영역과" if is_bc else "다른 요소와"
                dl.issues.append(LabelIssue("오류", a.element_id,
                    f"[{names.get(a.element_id)}] {what} 겹칩니다: [{names.get(b.element_id)}]"))


PRINT_CUT_COLOR = "#A0A0A0"
PRINT_CUT_MM = 0.15


def cut_as_print(dl: DisplayList) -> DisplayList:
    """재단선(CutContour)을 실제로 인쇄되는 회색 선으로 바꾼 사본(택 모양을 종이에 찍어야 할 때)."""
    import copy
    out = copy.copy(dl)
    out.items = [ShapeItem(it.ops, "", PRINT_CUT_COLOR, PRINT_CUT_MM, "print", it.element_id)
                 if isinstance(it, ShapeItem) and it.role == "cut" else it for it in dl.items]
    return out

