"""글꼴 검색·측정·윤곽선 변환.

텍스트는 글꼴 윤곽선(벡터 패스)으로 변환해 출력한다. 그래서
  - 미리보기와 PDF/SVG/EPS/PNG 출력이 같은 도형을 그리고,
  - 결과 파일을 다른 PC나 Illustrator에서 글꼴 없이 열어도 모양이 같다.
템플릿에 지정된 글꼴이 없으면 다른 글꼴로 대체하지 않고 오류로 처리한다.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

PT_TO_MM = 25.4 / 72.0


def app_root() -> Path:
    if getattr(sys, "frozen", False):  # PyInstaller
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def font_dirs() -> list[Path]:
    dirs = [app_root() / "assets" / "fonts"]
    extra = os.environ.get("LABELMAKER_FONT_DIRS")
    if extra:
        dirs += [Path(p) for p in extra.split(os.pathsep)]
    if sys.platform.startswith("win"):
        windir = os.environ.get("WINDIR", r"C:\Windows")
        dirs.append(Path(windir) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    else:
        dirs += [Path("/usr/share/fonts"), Path.home() / ".fonts", Path("/Library/Fonts")]
    return [d for d in dirs if d.exists()]


class FontNotFound(KeyError):
    pass


@dataclass
class FontInfo:
    name: str  # 전체 이름(name ID 4), 템플릿에 저장되는 값
    family: str
    style: str
    path: Path
    font_number: int = 0


_registry: dict[str, FontInfo] | None = None


def _scan() -> dict[str, FontInfo]:
    reg: dict[str, FontInfo] = {}
    for d in font_dirs():
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                count = 1
                if p.suffix.lower() == ".ttc":
                    from fontTools.ttLib import TTCollection
                    count = len(TTCollection(str(p), lazy=True).fonts)
                for n in range(count):
                    f = TTFont(str(p), fontNumber=n, lazy=True)
                    nm = f["name"]
                    full = nm.getDebugName(4) or p.stem
                    fam = nm.getDebugName(16) or nm.getDebugName(1) or full
                    sty = nm.getDebugName(17) or nm.getDebugName(2) or ""
                    info = FontInfo(full, fam, sty, p, n)
                    reg.setdefault(full, info)
                    f.close()
            except Exception:
                continue
    return reg


def registry(refresh: bool = False) -> dict[str, FontInfo]:
    global _registry
    if _registry is None or refresh:
        _registry = _scan()
    return _registry


def available_fonts() -> list[str]:
    return sorted(registry())


class _OutlinePen(BasePen):
    """글리프 윤곽 → ('M'|'L'|'C'|'Z', 좌표...) 목록(글꼴 단위, y 위쪽)."""

    def __init__(self, glyphset):
        super().__init__(glyphset)
        self.ops: list[tuple] = []
        self._cur = (0.0, 0.0)

    def _moveTo(self, pt):
        self.ops.append(("M", *pt)); self._cur = pt

    def _lineTo(self, pt):
        self.ops.append(("L", *pt)); self._cur = pt

    def _curveToOne(self, p1, p2, p3):
        self.ops.append(("C", *p1, *p2, *p3)); self._cur = p3

    def _qCurveToOne(self, p1, p2):
        # 2차 베지어 → 3차 베지어 (정확한 변환)
        p0 = self._cur
        c1 = (p0[0] + 2 / 3 * (p1[0] - p0[0]), p0[1] + 2 / 3 * (p1[1] - p0[1]))
        c2 = (p2[0] + 2 / 3 * (p1[0] - p2[0]), p2[1] + 2 / 3 * (p1[1] - p2[1]))
        self.ops.append(("C", *c1, *c2, *p2)); self._cur = p2

    def _closePath(self):
        self.ops.append(("Z",))

    def _endPath(self):
        pass


class LoadedFont:
    def __init__(self, info: FontInfo):
        self.info = info
        self.tt = TTFont(str(info.path), fontNumber=info.font_number, lazy=True)
        self.upm = self.tt["head"].unitsPerEm
        self.cmap = self.tt.getBestCmap() or {}
        self.hmtx = self.tt["hmtx"]
        self.glyphset = self.tt.getGlyphSet()
        hhea = self.tt["hhea"]
        self.ascent = hhea.ascent
        self.descent = -abs(hhea.descent)
        os2 = self.tt["OS/2"] if "OS/2" in self.tt else None
        self.cap_height = getattr(os2, "sCapHeight", 0) or int(self.upm * 0.7)
        self.fs_type = getattr(os2, "fsType", 0) if os2 else 0
        self._outline_cache: dict[str, list[tuple]] = {}

    def has_char(self, ch: str) -> bool:
        return ord(ch) in self.cmap

    def glyph_name(self, ch: str) -> str:
        return self.cmap.get(ord(ch), ".notdef")

    def advance(self, ch: str) -> int:
        return self.hmtx[self.glyph_name(ch)][0]

    def outline(self, ch: str) -> list[tuple]:
        g = self.glyph_name(ch)
        if g not in self._outline_cache:
            pen = _OutlinePen(self.glyphset)
            self.glyphset[g].draw(pen)
            self._outline_cache[g] = pen.ops
        return self._outline_cache[g]

    def missing_chars(self, text: str) -> list[str]:
        return sorted({c for c in text if not c.isspace() and not self.has_char(c)})

    # mm 단위 도우미
    def scale(self, size_pt: float) -> float:
        return size_pt * PT_TO_MM / self.upm

    def text_width_mm(self, text: str, size_pt: float, letter_spacing_pt: float = 0.0) -> float:
        if not text:
            return 0.0
        w = sum(self.advance(c) for c in text) * self.scale(size_pt)
        return w + letter_spacing_pt * PT_TO_MM * (len(text) - 1)


class ScaledFont:
    """장평(가로 비율)을 적용한 글꼴: 글자 폭과 윤곽선의 x만 k배. 높이·기준선은 그대로."""

    def __init__(self, base: LoadedFont, k: float):
        self.base, self.k = base, k
        self.info, self.upm = base.info, base.upm
        self.ascent, self.descent, self.cap_height = base.ascent, base.descent, base.cap_height
        self._cache: dict[str, list[tuple]] = {}

    def has_char(self, ch: str) -> bool:
        return self.base.has_char(ch)

    def missing_chars(self, text: str) -> list[str]:
        return self.base.missing_chars(text)

    def advance(self, ch: str) -> float:
        return self.base.advance(ch) * self.k

    def outline(self, ch: str) -> list[tuple]:
        if ch not in self._cache:
            out = []
            for op in self.base.outline(ch):
                if op[0] == "Z":
                    out.append(op)
                else:
                    pts = list(op[1:])
                    for i in range(0, len(pts), 2):
                        pts[i] *= self.k
                    out.append((op[0], *pts))
            self._cache[ch] = out
        return self._cache[ch]

    def scale(self, size_pt: float) -> float:
        return self.base.scale(size_pt)

    def text_width_mm(self, text: str, size_pt: float, letter_spacing_pt: float = 0.0) -> float:
        if not text:
            return 0.0
        w = sum(self.advance(c) for c in text) * self.scale(size_pt)
        return w + letter_spacing_pt * PT_TO_MM * (len(text) - 1)


def scaled(font: LoadedFont, width_pct: float):
    """장평이 100%면 원래 글꼴, 아니면 ScaledFont."""
    if abs(width_pct - 100.0) < 1e-9:
        return font
    return ScaledFont(font, width_pct / 100.0)


@lru_cache(maxsize=32)
def _load(name: str) -> LoadedFont:
    reg = registry()
    if name not in reg:
        raise FontNotFound(name)
    return LoadedFont(reg[name])


def get_font(name: str) -> LoadedFont:
    """이름으로 글꼴을 불러온다. 없으면 FontNotFound(대체 글꼴 사용 안 함)."""
    return _load(name)
