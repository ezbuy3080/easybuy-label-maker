"""로고 파일 가져오기: AI(PDF 호환 저장)·PDF·PNG·JPG → 투명 배경 PNG.

AI/PDF는 pypdfium2로 그림이 있는 영역만 고해상도(기본 1200dpi)로 렌더링한다. 외부 전송 없음.
벡터 로고는 선명하게, 이미지(래스터) 로고는 원본 해상도 한계가 있으므로 native_ppi로 알려 준다.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class LogoError(ValueError):
    pass


@dataclass
class LogoInfo:
    png: Path  # 미리보기·래스터용 PNG(벡터 로고도 함께 만든다)
    width_mm: float  # 원본 파일의 그림 크기
    height_mm: float
    is_vector: bool  # 경로(벡터)만으로 되어 있는지
    raster_px: tuple[int, int] | None  # 이미지 로고면 원본 픽셀 크기
    vector: Path | None = None  # 벡터 로고 JSON(윤곽선 그대로 출력). 템플릿에는 이것을 쓴다


_VCACHE: dict = {}


def load_vector_logo(path: str | Path) -> dict:
    import json
    p = Path(path)
    key = (str(p), p.stat().st_mtime)
    if key not in _VCACHE:
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("kind") != "vector_logo":
            raise LogoError("벡터 로고 파일 형식이 아닙니다.")
        _VCACHE[key] = d
    return _VCACHE[key]


def extract_vector(src: str | Path, region_pt: tuple[float, float, float, float] | None = None) -> dict | None:
    """PDF 호환 AI·PDF의 첫 쪽이 경로(벡터)로만 되어 있으면 윤곽선을 mm 좌표(그림 영역 좌측 상단 원점, y 아래쪽)로 꺼낸다.
    채우기와 선(stroke, 각진 이음·평평한 끝)을 모두 지원한다. 글자·이미지가 섞여 있으면 None(고해상도 PNG로 처리).
    region_pt=(왼, 아래, 오른, 위) PDF 좌표(pt)를 주면 그 안에 완전히 들어가는 경로만 꺼낸다(참고 파일에서 로고만 떼어 낼 때)."""
    import ctypes as C
    import math

    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    PT = 25.4 / 72.0
    doc = pdfium.PdfDocument(str(src))
    try:
        page = doc[0]
        objs = list(page.get_objects(max_depth=10))
        if region_pt is not None:
            rl, rb, rr, rt = region_pt

            def inside(o):
                l_, b_, r_, t_ = o.get_bounds()
                return l_ >= rl and b_ >= rb and r_ <= rr and t_ <= rt
            objs = [o for o in objs if o.type != raw.FPDF_PAGEOBJ_FORM and inside(o)]
        if not objs or any(o.type != raw.FPDF_PAGEOBJ_PATH for o in objs):
            return None
        if any(o.level > 0 for o in objs):  # 폼 안의 경로는 부모 변환까지 계산해야 하므로 PNG로 처리
            return None
        boxes = [o.get_bounds() for o in objs]  # 선 굵기 포함
        l, b = min(x[0] for x in boxes), min(x[1] for x in boxes)
        r, t = max(x[2] for x in boxes), max(x[3] for x in boxes)
        paths = []
        for o in objs:
            h = o.raw
            fm, st = C.c_int(), C.c_int()
            raw.FPDFPath_GetDrawMode(h, C.byref(fm), C.byref(st))
            stroke_w = 0.0
            stroke_col = ""
            if st.value:
                if raw.FPDFPageObj_GetLineJoin(h) != 0 or raw.FPDFPageObj_GetLineCap(h) != 0:
                    return None  # 둥근 이음·끝은 그대로 옮기지 않고 PNG로 처리
                w = C.c_float()
                raw.FPDFPageObj_GetStrokeWidth(h, C.byref(w))
                R, G, B, A = (C.c_uint() for _ in range(4))
                raw.FPDFPageObj_GetStrokeColor(h, C.byref(R), C.byref(G), C.byref(B), C.byref(A))
                if A.value and w.value > 0:
                    a, bb, c, d, _e, _f = o.get_matrix().get()
                    stroke_w = w.value * math.sqrt(abs(a * d - bb * c)) * PT
                    stroke_col = "#%02X%02X%02X" % (R.value, G.value, B.value)
            fill_on = fm.value != 0
            fill_col = ""
            if fill_on:
                R, G, B, A = (C.c_uint() for _ in range(4))
                raw.FPDFPageObj_GetFillColor(h, C.byref(R), C.byref(G), C.byref(B), C.byref(A))
                if A.value == 0:
                    fill_on = False
                fill_col = "#%02X%02X%02X" % (R.value, G.value, B.value)
            if not fill_on and not stroke_w:
                continue  # 보이지 않는 경로(클리핑 등)
            a, bb, c, d, e, f = o.get_matrix().get()

            def tr(x, y):
                X, Y = a * x + c * y + e, bb * x + d * y + f
                return round((X - l) * PT, 4), round((t - Y) * PT, 4)

            ops, pend = [], []
            for i in range(raw.FPDFPath_CountSegments(h)):
                seg = raw.FPDFPath_GetPathSegment(h, i)
                x, y = C.c_float(), C.c_float()
                raw.FPDFPathSegment_GetPoint(seg, C.byref(x), C.byref(y))
                kind = raw.FPDFPathSegment_GetType(seg)
                pt = tr(x.value, y.value)
                if kind == raw.FPDF_SEGMENT_MOVETO:
                    ops.append(("M", *pt))
                elif kind == raw.FPDF_SEGMENT_LINETO:
                    ops.append(("L", *pt))
                elif kind == raw.FPDF_SEGMENT_BEZIERTO:
                    pend += pt
                    if len(pend) == 6:
                        ops.append(("C", *pend))
                        pend = []
                else:
                    return None
                if raw.FPDFPathSegment_GetClose(seg):
                    ops.append(("Z",))
            if ops:
                item = {"ops": ops, "color": fill_col or stroke_col,
                        "evenodd": fm.value == raw.FPDF_FILLMODE_ALTERNATE}
                if not fill_on:
                    item["fill"] = False
                if stroke_w:
                    item["stroke_mm"] = round(stroke_w, 4)
                    item["stroke"] = stroke_col
                paths.append(item)
        if not paths:
            return None
        return {"kind": "vector_logo", "source": Path(src).name, "width_mm": round((r - l) * PT, 4),
                "height_mm": round((t - b) * PT, 4), "paths": paths}
    finally:
        doc.close()


def import_logo(src: str | Path, out_png: str | Path, dpi: int = 1200) -> LogoInfo:
    src, out_png = Path(src), Path(out_png)
    ext = src.suffix.lower()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    if ext in (".png", ".jpg", ".jpeg"):
        from PIL import Image
        im = Image.open(src)
        im.save(out_png)
        dpi_x = (im.info.get("dpi") or (300, 300))[0] or 300
        return LogoInfo(out_png, im.width / dpi_x * 25.4, im.height / dpi_x * 25.4, False, im.size)
    if ext not in (".ai", ".pdf"):
        raise LogoError("로고는 AI, PDF, PNG, JPG 파일만 쓸 수 있습니다.")
    head = src.read_bytes()[:1024]
    if b"%PDF" not in head:
        raise LogoError("이 AI 파일은 PDF 호환 형식이 아닙니다. Illustrator에서 'PDF 호환 파일 만들기'를 켜고 저장하거나 PDF로 저장해 주세요.")
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    doc = pdfium.PdfDocument(str(src))
    try:
        page = doc[0]
        objs = list(page.get_objects(max_depth=10))
        if not objs:
            raise LogoError("파일에 그림이 없습니다.")
        boxes = [o.get_bounds() for o in objs]
        l, b = min(x[0] for x in boxes), min(x[1] for x in boxes)
        r, t = max(x[2] for x in boxes), max(x[3] for x in boxes)
        pw, ph = page.get_size()
        scale = dpi / 72.0
        crop = (max(0.0, l), max(0.0, b), max(0.0, pw - r), max(0.0, ph - t))  # 왼, 아래, 오른, 위 여백(pt)
        bmp = page.render(scale=scale, crop=crop, fill_color=(255, 255, 255, 0), may_draw_forms=True)
        im = bmp.to_pil().convert("RGBA")
        im.save(out_png, dpi=(dpi, dpi))
        types = {o.type for o in objs}
        imgs = [o for o in objs if o.type == raw.FPDF_PAGEOBJ_IMAGE]
        rp = imgs[0].get_px_size() if len(imgs) == 1 else None
        is_vec = types <= {raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_FORM}
    finally:
        doc.close()
    vec_path = None
    if is_vec:
        v = extract_vector(src)
        if v is not None:
            import json
            vec_path = out_png.with_suffix(".json")
            vec_path.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    return LogoInfo(out_png, (r - l) / 72 * 25.4, (t - b) / 72 * 25.4, is_vec, rp, vec_path)
