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
    png: Path
    width_mm: float  # 원본 파일의 그림 크기
    height_mm: float
    is_vector: bool  # 경로(벡터)만으로 되어 있는지
    raster_px: tuple[int, int] | None  # 이미지 로고면 원본 픽셀 크기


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
        return LogoInfo(out_png, (r - l) / 72 * 25.4, (t - b) / 72 * 25.4,
                        types <= {raw.FPDF_PAGEOBJ_PATH, raw.FPDF_PAGEOBJ_FORM}, rp)
    finally:
        doc.close()
