"""EPS 바코드 파일 불러오기와 상품 매칭(모드 A).

- 원본 EPS는 읽기만 한다. 임시 폴더에 복사한 뒤 Ghostscript -dSAFER(파일 접근 제한)로 렌더링한다.
- 바코드는 렌더링한 이미지를 실제로 판독(zxing-cpp)해 번호를 얻는다. 한 EPS에 여러 바코드가 있어도 된다.
- EPS 안의 문자열에 13자리 숫자가 있으면 함께 비교하고, 파일명 속 번호는 보조 확인으로만 쓴다.
- 매칭은 판독 번호 = 엑셀 바코드번호 일 때만 한다. 순서·상품명 유사도로 추정하지 않는다.
- 막대 폭으로 X-dimension·배율·Quiet Zone을 측정해 규격을 확인한다(측정값이므로 ±오차가 있다).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from ..barcode import ean13
from .products import CHECK, ERROR, Issue, Product

RENDER_DPI = 600
X_TOLERANCE = 0.06  # 측정 X-dimension 허용 오차(비율)
_NUM13 = re.compile(r"(?<!\d)(\d{13})(?!\d)")


class GhostscriptMissing(RuntimeError):
    pass


@dataclass
class EpsBarcode:
    code: str
    bbox_px: tuple[int, int, int, int]
    x_dim_mm: float | None = None
    magnification: float | None = None
    bar_height_mm: float | None = None
    quiet_zone_ok: bool | None = None
    problems: list[str] = field(default_factory=list)


@dataclass
class EpsScan:
    path: Path  # 원본 경로(ZIP 안의 파일이면 'zip경로!이름')
    display_name: str
    barcodes: list[EpsBarcode] = field(default_factory=list)
    text_numbers: list[str] = field(default_factory=list)
    filename_numbers: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duplicate_file_of: str = ""


def find_ghostscript() -> str | None:
    from ..verify.reread import find_ghostscript as f
    return f()


def collect_eps(paths: list[str | Path], work_dir: Path) -> list[tuple[Path, str, Path]]:
    """파일·폴더·ZIP에서 EPS를 모은다. (작업 복사본, 표시 이름, 원본 경로) 목록."""
    out: list[tuple[Path, str, Path]] = []
    n = 0

    def add_file(src: Path, display: str, origin: Path):
        nonlocal n
        n += 1
        dst = work_dir / f"{n:05d}.eps"
        shutil.copyfile(src, dst)
        out.append((dst, display, origin))

    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.suffix.lower() == ".eps" and f.is_file():
                    add_file(f, str(f.relative_to(p)), f)
        elif p.suffix.lower() == ".zip":
            with zipfile.ZipFile(p) as z:
                for info in z.infolist():
                    if info.is_dir() or not info.filename.lower().endswith(".eps"):
                        continue
                    if info.file_size > 200 * 1024 * 1024:
                        continue
                    n += 1
                    dst = work_dir / f"{n:05d}.eps"
                    with z.open(info) as src, open(dst, "wb") as d:  # 압축 경로를 그대로 쓰지 않는다
                        shutil.copyfileobj(src, d)
                    out.append((dst, f"{p.name}!{info.filename}", p))
        elif p.suffix.lower() == ".eps" and p.is_file():
            add_file(p, p.name, p)
    return out


def _render(gs: str, eps: Path, dpi: int, timeout: int = 120):
    import numpy as np
    from PIL import Image

    png = eps.with_suffix(".png")
    cmd = [gs, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-dEPSCrop", "-sDEVICE=pnggray",
           f"-r{dpi}", f"-sOutputFile={png}", str(eps)]
    subprocess.run(cmd, check=True, timeout=timeout, capture_output=True)
    Image.MAX_IMAGE_PIXELS = 400_000_000
    return np.asarray(Image.open(png).convert("L")).copy()


def _measure(img, bbox, dpi: int) -> EpsBarcode | None:
    """판독 위치 주변 막대를 스캔해 X-dimension, 바 높이, Quiet Zone을 잰다."""
    import numpy as np

    x1, y1, x2, y2 = bbox
    h, w = img.shape
    ymid = (y1 + y2) // 2
    row = img[ymid] < 128
    lo, hi = max(0, x1 - 40), min(w, x2 + 40)
    dark = np.nonzero(row[lo:hi])[0]
    if dark.size == 0:
        return None
    left, right = lo + dark[0], lo + dark[-1] + 1
    span_px = right - left
    px_mm = 25.4 / dpi
    x_mm = span_px * px_mm / ean13.SYMBOL_MODULES
    m = x_mm / ean13.STD_X_MM
    # 바 높이: 첫 막대(시작 가드바 바로 옆이 아닌 일반 막대를 찾기 어려우므로 가장 짧은 막대 높이)
    heights = []
    for x in range(left, right):
        col = img[:, x] < 128
        if not col[ymid]:
            continue
        top = ymid
        while top > 0 and col[top - 1]:
            top -= 1
        bot = ymid
        while bot < h - 1 and col[bot + 1]:
            bot += 1
        heights.append(bot - top + 1)
    bar_h = min(heights) * px_mm if heights else None
    qz_ok = None
    if heights:
        top = ymid - min(heights) // 3
        bot = ymid + min(heights) // 3
        lq = int(round(ean13.LEFT_QZ_MODULES * x_mm / px_mm))
        rq = int(round(ean13.RIGHT_QZ_MODULES * x_mm / px_mm))
        region_l = img[top:bot, max(0, left - lq):left] < 128
        region_r = img[top:bot, right:min(w, right + rq)] < 128
        qz_ok = not region_l.any() and not region_r.any() and left - lq >= 0 and right + rq <= w
    return EpsBarcode("", bbox, x_mm, m, bar_h, qz_ok)


def scan_file(gs: str, work: Path, display: str, origin: Path, dpi: int = RENDER_DPI) -> EpsScan:
    import numpy as np
    import zxingcpp

    s = EpsScan(origin, display)
    s.filename_numbers = _NUM13.findall(Path(display).name)
    try:
        raw = work.read_bytes()
        if not raw.lstrip()[:2] in (b"%!",) and raw[:4] != b"\xc5\xd0\xd3\xc6":
            s.errors.append("EPS(PostScript) 파일 형식이 아닙니다.")
            return s
        text = raw.decode("latin-1")
        s.text_numbers = sorted(set(m for m in re.findall(r"\((\d{13})\)", text)))
    except OSError as ex:
        s.errors.append(f"파일을 읽을 수 없습니다: {ex}")
        return s
    try:
        img = _render(gs, work, dpi)
    except subprocess.TimeoutExpired:
        s.errors.append("렌더링 시간이 초과되었습니다.")
        return s
    except subprocess.CalledProcessError as ex:
        s.errors.append(f"Ghostscript 렌더링 실패: {ex.stderr.decode(errors='replace')[:200]}")
        return s
    for r in zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.EAN13):
        p = r.position
        xs = [p.top_left.x, p.top_right.x, p.bottom_left.x, p.bottom_right.x]
        ys = [p.top_left.y, p.top_right.y, p.bottom_left.y, p.bottom_right.y]
        bbox = (min(xs), min(ys), max(xs), max(ys))
        b = _measure(img, bbox, dpi) or EpsBarcode("", bbox)
        b.code = r.text
        for e in ean13.validate(r.text):
            b.problems.append(e)
        if b.magnification is not None:
            if b.magnification < ean13.MIN_MAGNIFICATION * (1 - X_TOLERANCE):
                b.problems.append(f"측정 배율 {b.magnification * 100:.0f}%로 최소 80%보다 작습니다(X {b.x_dim_mm:.3f}mm).")
            if b.magnification > ean13.MAX_MAGNIFICATION * (1 + X_TOLERANCE):
                b.problems.append(f"측정 배율 {b.magnification * 100:.0f}%로 최대 200%보다 큽니다.")
            if b.bar_height_mm:
                expect = ean13.STD_BAR_HEIGHT_MM * b.magnification
                if b.bar_height_mm < expect * (1 - 0.15):
                    b.problems.append(f"바 높이 {b.bar_height_mm:.1f}mm가 배율 기준 {expect:.1f}mm보다 많이 낮습니다(높이 잘림 의심).")
        if b.quiet_zone_ok is False:
            b.problems.append("좌우 여백(Quiet Zone)에 다른 그림이 있거나 여백이 부족합니다.")
        s.barcodes.append(b)
    if not s.barcodes:
        s.errors.append("바코드를 판독하지 못했습니다.")
    for n in s.filename_numbers:
        if n not in {b.code for b in s.barcodes}:
            s.errors.append(f"파일명의 번호 {n}가 판독한 바코드와 다릅니다. 판독값 기준으로만 매칭합니다.")
    return s


def scan(paths: list[str | Path], progress=None, dpi: int = RENDER_DPI) -> list[EpsScan]:
    gs = find_ghostscript()
    if not gs:
        raise GhostscriptMissing("Ghostscript가 설치되어 있지 않아 EPS를 읽을 수 없습니다.")
    results: list[EpsScan] = []
    with tempfile.TemporaryDirectory(prefix="labelmaker_eps_") as tmp:
        files = collect_eps(paths, Path(tmp))
        seen: dict[bytes, str] = {}
        import hashlib
        for i, (work, display, origin) in enumerate(files):
            if progress and progress(i, len(files), display) is False:
                break
            digest = hashlib.sha256(work.read_bytes()).digest()
            s = scan_file(gs, work, display, origin, dpi)
            if digest in seen:
                s.duplicate_file_of = seen[digest]
            else:
                seen[digest] = display
            results.append(s)
    return results


@dataclass
class EpsMatchResult:
    matched: int = 0
    products_without_eps: list[Product] = field(default_factory=list)
    unmatched_codes: list[tuple[str, str]] = field(default_factory=list)  # (번호, 파일)
    duplicate_codes: list[tuple[str, list[str]]] = field(default_factory=list)


def match(products: list[Product], scans: list[EpsScan]) -> EpsMatchResult:
    """판독 번호와 엑셀 바코드번호가 같은 것만 연결한다."""
    res = EpsMatchResult()
    by_code: dict[str, list[tuple[EpsScan, EpsBarcode]]] = {}
    for s in scans:
        if s.duplicate_file_of:
            continue
        for b in s.barcodes:
            by_code.setdefault(b.code, []).append((s, b))
    for p in products:
        p.issues = [i for i in p.issues if i.source != "eps"]
        hits = by_code.get(p.barcode, [])
        p.eps_file = ", ".join(sorted({s.display_name for s, _ in hits}))
        if not hits:
            p.issues.append(Issue(CHECK, "바코드번호", "이 번호의 EPS 바코드가 없습니다.", "eps"))
            res.products_without_eps.append(p)
            continue
        res.matched += 1
        for s, b in hits:
            for prob in b.problems:
                p.issues.append(Issue(ERROR, "바코드번호", f"EPS '{s.display_name}' 규격: {prob}", "eps"))
        files_per_code = [s.display_name for s, _ in hits]
        if len(files_per_code) != len(set(files_per_code)):
            p.issues.append(Issue(CHECK, "바코드번호", "같은 EPS 파일 안에 같은 바코드가 여러 번 있습니다.", "eps"))
    known = {p.barcode for p in products}
    for code, hits in by_code.items():
        if code not in known:
            for s, _ in hits:
                res.unmatched_codes.append((code, s.display_name))
        files = sorted({s.display_name for s, _ in hits})
        if len(hits) > 1:
            res.duplicate_codes.append((code, files))
    return res
