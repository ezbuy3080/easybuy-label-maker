"""출력 검증: 막대 구조 역해석 + 결과 파일 재판독(zxing-cpp).

결과는 '통과' / '실패' / '미검증'으로 구분한다. 검사 도구가 없으면 통과로 표시하지 않는다.
소프트웨어 판독 성공은 실제 인쇄 품질 인증이 아니다.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..barcode import ean13
from ..layout.engine import BarItem, DisplayList

PASS, FAIL, UNVERIFIED = "통과", "실패", "미검증"


@dataclass
class CheckResult:
    name: str
    result: str
    detail: str = ""


def expected_values(dl: DisplayList) -> list[str]:
    """라벨에 그린 모든 바코드 번호(바코드가 2개인 상품택이면 2개)."""
    return list(dl.barcode_values) if dl.barcodes else ([dl.barcode_value] if dl.barcode_value else [])


def _same(found: list[str], expected) -> bool:
    exp = [expected] if isinstance(expected, str) else list(expected)
    return sorted(found) == sorted(exp)


def check_structure(dl: DisplayList) -> list[CheckResult]:
    """그려진 막대를 다시 모듈로 읽어 번호·X-dimension·높이·Quiet Zone을 확인한다(라벨 안 바코드마다)."""
    if dl.barcode_geometry is None:
        return [CheckResult("바코드 구조", FAIL, "바코드가 생성되지 않았습니다.")]
    entries = dl.barcodes or [("", dl.barcode_value, dl.barcode_geometry)]
    out: list[CheckResult] = []
    for n, (eid, value, geo) in enumerate(entries):
        bars = [b for b in dl.items if isinstance(b, BarItem) and (not eid or b.element_id == eid)]
        res = _check_one(bars, value, geo)
        if len(entries) > 1:
            for r in res:
                r.name = f"{r.name} [바코드 {n + 1}]"
        out += res
    return out


def _check_one(bars: list, value: str, geo) -> list[CheckResult]:
    if not bars:
        return [CheckResult("바코드 구조", FAIL, "막대가 없습니다.")]
    x = geo.x_dim_mm
    origin = min(b.x for b in bars)  # 시작 가드바 첫 막대 = 심볼 시작
    bits = ["0"] * ean13.SYMBOL_MODULES
    widths_ok = True
    for b in bars:
        start = (b.x - origin) / x
        n = b.w / x
        if abs(start - round(start)) > 1e-6 or abs(n - round(n)) > 1e-6:
            widths_ok = False
        for k in range(round(start), round(start) + round(n)):
            if 0 <= k < 95:
                bits[k] = "1"
    decoded = ean13.decode_modules("".join(bits))
    res = [
        CheckResult("막대 패턴 역해석", PASS if decoded == value else FAIL,
                    f"해석값 {decoded}, 기대값 {value}"),
        CheckResult("막대 폭·간격(모듈 정수배)", PASS if widths_ok else FAIL, f"X = {x:.4f}mm"),
        CheckResult("배율 범위(80~200%)", PASS if not ean13.check_size(geo.width_mm) else FAIL,
                    f"{geo.magnification * 100:.1f}%, 너비 {geo.width_mm:.2f}mm, 바 높이 {geo.bar_height_mm:.2f}mm"),
        CheckResult("가드바 연장", PASS if all(abs(b.h - geo.guard_height_mm) < 1e-9 for b in bars if b.h > geo.bar_height_mm + 1e-9) else FAIL),
    ]
    return res


def _zxing_read(gray_array) -> list[str]:
    import zxingcpp

    out = []
    for r in zxingcpp.read_barcodes(gray_array, formats=zxingcpp.BarcodeFormat.EAN13):
        out.append(r.text)
    return out


def reread_displaylist(dl: DisplayList, dpi: int = 600) -> CheckResult:
    from ..render.qt_render import image_to_numpy_gray, render_image

    arr = image_to_numpy_gray(render_image(dl, dpi))
    found = _zxing_read(arr)
    ok = _same(found, expected_values(dl))
    return CheckResult(f"재판독(렌더 {dpi}dpi)", PASS if ok else FAIL, f"판독값 {found}")


def reread_png(path: str | Path, expected: "str | list[str]") -> CheckResult:
    import numpy as np
    from PIL import Image

    arr = np.asarray(Image.open(path).convert("L"))
    found = _zxing_read(arr)
    return CheckResult("재판독(PNG 파일)", PASS if _same(found, expected) else FAIL, f"판독값 {found}")


def reread_pdf(path: str | Path, expected: "str | list[str]", dpi: int = 600) -> CheckResult:
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return CheckResult("재판독(PDF 파일)", UNVERIFIED, "pypdfium2 없음")
    import numpy as np

    pdf = pdfium.PdfDocument(str(path))
    img = pdf[0].render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
    pdf.close()
    found = _zxing_read(np.asarray(img))
    return CheckResult("재판독(PDF 파일)", PASS if _same(found, expected) else FAIL, f"판독값 {found}")


def reread_svg(path: str | Path, expected: "str | list[str]", dpi: int = 600) -> CheckResult:
    from ..render.qt_render import _ensure_app, image_to_numpy_gray

    _ensure_app()
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    r = QSvgRenderer(str(path))
    if not r.isValid():
        return CheckResult("재판독(SVG 파일)", FAIL, "SVG를 읽을 수 없습니다.")
    vb = r.viewBoxF()
    scale = dpi / 25.4
    img = QImage(round(vb.width() * scale), round(vb.height() * scale), QImage.Format_RGB32)
    img.fill(Qt.white)
    p = QPainter(img)
    r.render(p, QRectF(0, 0, img.width(), img.height()))
    p.end()
    found = _zxing_read(image_to_numpy_gray(img))
    return CheckResult("재판독(SVG 파일)", PASS if _same(found, expected) else FAIL, f"판독값 {found}")


GS_OVERRIDE: str | None = None  # 설정 화면에서 지정한 Ghostscript 실행 파일


def find_ghostscript() -> str | None:
    if GS_OVERRIDE and Path(GS_OVERRIDE).is_file():
        return GS_OVERRIDE
    for name in ("gswin64c", "gswin32c", "gs"):
        p = shutil.which(name)
        if p:
            return p
    for base in (Path(r"C:\Program Files\gs"), Path(r"C:\Program Files (x86)\gs")):
        if base.exists():
            for exe in sorted(base.glob("*/bin/gswin*c.exe"), reverse=True):
                return str(exe)
    return None


def render_eps_with_ghostscript(path: str | Path, dpi: int = 600, timeout: int = 60):
    """EPS를 Ghostscript -dSAFER 로 PNG 렌더링(임시 폴더). Ghostscript가 없으면 None."""
    gs = find_ghostscript()
    if not gs:
        return None
    from PIL import Image
    import numpy as np

    with tempfile.TemporaryDirectory(prefix="labelmaker_eps_") as tmp:
        src = Path(tmp) / "in.eps"
        shutil.copy2(path, src)  # 원본은 건드리지 않는다
        out = Path(tmp) / "out.png"
        cmd = [gs, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-dEPSCrop", "-sDEVICE=pnggray",
               f"-r{dpi}", f"-sOutputFile={out}", str(src)]
        subprocess.run(cmd, check=True, timeout=timeout, capture_output=True)
        return np.asarray(Image.open(out).convert("L")).copy()


def reread_eps(path: str | Path, expected: "str | list[str]") -> CheckResult:
    try:
        arr = render_eps_with_ghostscript(path)
    except Exception as e:  # noqa: BLE001
        return CheckResult("재판독(EPS 파일)", FAIL, f"Ghostscript 렌더링 실패: {e}")
    if arr is None:
        return CheckResult("재판독(EPS 파일)", UNVERIFIED, "Ghostscript가 설치되어 있지 않습니다.")
    found = _zxing_read(arr)
    return CheckResult("재판독(EPS 파일)", PASS if _same(found, expected) else FAIL, f"판독값 {found}")
