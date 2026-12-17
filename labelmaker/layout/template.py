"""디자인 템플릿 모델과 JSON 저장/불러오기, 템플릿 보관함 관리.

좌표는 라벨 좌측 상단 기준 mm, 글자 크기는 pt.
바코드 요소는 위치와 전체 너비(=확대율)만 가진다. 막대 구조는 바코드 엔진이 결정한다.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import re
import shutil
from dataclasses import dataclass, field, asdict, fields as dc_fields
from pathlib import Path

from ..barcode import ean13

FIELD_RE = re.compile(r"\{([^{}]+)\}")
# 비어 있어도 출력을 막지 않는 필드(빈 값이면 그 자리와 앞뒤 겹친 공백을 지움)
OPTIONAL_FIELDS = {"브랜드"}
KNOWN_FIELDS = {"브랜드", "상품명", "상품코드", "한글색상", "영문색상", "사이즈", "판매가격", "바코드번호"}
SCHEMA_VERSION = 1


@dataclass
class TextElement:
    id: str
    content: str  # 고정 문구 + {필드}
    x: float
    y: float
    w: float
    h: float
    font: str = "NanumBarunGothic Bold"
    size_pt: float = 8.0
    color: str = "#000000"
    align: str = "left"  # left | center | right | distribute(균등 배분)
    valign: str = "top"  # top | middle | bottom
    line_spacing: float = 1.2  # 글자 크기의 배수
    letter_spacing_pt: float = 0.0
    wrap: bool = True
    max_lines: int = 1
    first_line_indent: float = 0.0  # 첫 줄만 오른쪽으로 들여쓰기(mm). 둘째 줄부터 영역 전체 폭 사용
    auto_tighten: bool = False  # 넘치면 자간을 먼저 줄임(글자 크기 유지)
    min_letter_spacing_pt: float = -0.5
    auto_shrink: bool = False  # 사용자가 명시적으로 켠 경우에만 축소
    min_size_pt: float = 6.0
    width_pct: float = 100.0  # 장평(글자 가로 비율 %). 100 = 원래 폭
    stroke_pt: float = 0.0  # 글자 외곽선 굵기(같은 색, 0이면 없음). 항목명을 조금 더 굵게 보일 때 사용
    visible: bool = True
    locked: bool = False
    y_after: str | None = None  # 이 요소의 y = 참조 요소 실제 글줄 아래 + y_gap
    y_gap: float = 0.0
    name: str = ""
    type: str = "text"

    def fields_used(self) -> set[str]:
        return set(FIELD_RE.findall(self.content))


@dataclass
class BarcodeElement:
    id: str
    x: float
    y: float
    width_mm: float = ean13.STD_WIDTH_MM  # Quiet Zone 포함 전체 너비
    content: str = "{바코드번호}"
    digit_font: str = "NanumBarunGothic"
    digit_size_pt: float = 7.7
    # 바 높이(가드바 제외, mm). None이면 표준 비율 높이(22.85mm × 배율).
    # 표준보다 낮게 지정하면(단축 바코드) 경고를 표시한다. 막대 폭·간격·가드바·Quiet Zone은 그대로 표준.
    bar_height_mm: float | None = None
    color: str = "#000000"
    visible: bool = True
    locked: bool = False  # 위치 잠금(편집기). 막대 구조는 항상 엔진이 보호
    name: str = "바코드"
    type: str = "barcode"

    def fields_used(self) -> set[str]:
        return set(FIELD_RE.findall(self.content))


@dataclass
class ImageElement:
    id: str
    path: str
    x: float
    y: float
    w: float
    h: float
    visible: bool = True
    locked: bool = False
    name: str = "이미지"
    type: str = "image"

    def fields_used(self) -> set[str]:
        return set()


SHAPES = ("rect", "rounded", "arch", "ellipse", "line")
SHAPE_ROLES = ("print", "cut", "guide")  # 인쇄 | 재단선(CutContour, 인쇄 안 함) | 화면 안내선(출력 안 함)


@dataclass
class ShapeElement:
    """도형: 택 외곽선, 끈 구멍, 테두리, 구분선 등. 데이터 필드를 쓰지 않는다."""
    id: str
    shape: str = "rect"  # rect | rounded | arch(위가 둥근 택) | ellipse | line
    x: float = 0.0
    y: float = 0.0
    w: float = 10.0
    h: float = 10.0
    radius: float = 2.0  # rounded: 모서리 반지름, arch: 위쪽 반지름(0이면 폭의 절반 = 반원)
    radius_y: float = 0.0  # rounded: 모서리 세로 반지름(0이면 radius와 같음 = 원형 모서리)
    stroke: str = "#000000"  # 빈 값이면 선 없음
    stroke_width: float = 0.2  # mm
    fill: str = ""  # 빈 값이면 채우지 않음
    dash: str = ""  # 점선 '선 길이 간격'(mm, 예: "0.69 0.35"). 비우면 실선
    role: str = "print"
    visible: bool = True
    locked: bool = False
    name: str = "도형"
    type: str = "shape"

    def fields_used(self) -> set[str]:
        return set()


@dataclass
class Template:
    name: str
    width_mm: float
    height_mm: float
    elements: list = field(default_factory=list)
    kind: str = "sticker"  # sticker(바코드스티커) | tag(상품택)
    background: str = "#FFFFFF"
    border_show: bool = False  # 테두리 인쇄 여부
    border_width_mm: float = 0.2
    safe_margin_mm: float = 1.0  # 인쇄 안전영역(라벨 가장자리에서)
    version: int = 1
    is_default: bool = False  # 기본 템플릿: 삭제·덮어쓰기 금지
    modified: str = ""
    description: str = ""

    def element(self, eid: str):
        for e in self.elements:
            if e.id == eid:
                return e
        raise KeyError(eid)

    def fields_used(self) -> set[str]:
        out: set[str] = set()
        for e in self.elements:
            if e.visible:
                out |= e.fields_used()
        return out

    def to_dict(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if k != "elements"}
        d["schema"] = SCHEMA_VERSION
        d["elements"] = [asdict(e) for e in self.elements]
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def from_dict(cls, d: dict) -> "Template":
        d = dict(d)
        d.pop("schema", None)
        elems = []
        for e in d.pop("elements", []):
            t = e.get("type", "text")
            klass = {"text": TextElement, "barcode": BarcodeElement, "image": ImageElement, "shape": ShapeElement}[t]
            allowed = {f.name for f in dc_fields(klass)}
            elems.append(klass(**{k: v for k, v in e.items() if k in allowed}))
        allowed = {f.name for f in dc_fields(cls)}
        t = cls(**{k: v for k, v in d.items() if k in allowed})
        t.elements = elems
        return t

    @classmethod
    def from_json(cls, text: str) -> "Template":
        return cls.from_dict(json.loads(text))

    def clone(self, new_name: str) -> "Template":
        t = copy.deepcopy(self)
        t.name = new_name
        t.is_default = False
        t.version = 1
        return t


def builtin_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "templates"


def load_builtin(name: str) -> Template:
    return Template.from_json((builtin_dir() / f"{name}.json").read_text(encoding="utf-8"))


def builtin_names() -> list[str]:
    return sorted(p.stem for p in builtin_dir().glob("*.json"))


class TemplateStoreError(Exception):
    pass


_BAD_CHARS = re.compile(r'[\\/:*?"<>|]')


class TemplateStore:
    """사용자 템플릿 보관함(폴더 + JSON). 기본 템플릿은 읽기 전용으로 함께 보인다."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "_backup").mkdir(exist_ok=True)

    def _path(self, name: str) -> Path:
        if _BAD_CHARS.search(name) or not name.strip():
            raise TemplateStoreError(f"템플릿 이름에 사용할 수 없는 문자가 있습니다: {name}")
        return self.folder / f"{name}.json"

    def names(self) -> list[str]:
        user = sorted(p.stem for p in self.folder.glob("*.json"))
        return builtin_names() + [n for n in user if n not in builtin_names()]

    def is_builtin(self, name: str) -> bool:
        return name in builtin_names()

    def load(self, name: str) -> Template:
        if self.is_builtin(name):
            return load_builtin(name)
        return Template.from_json(self._path(name).read_text(encoding="utf-8"))

    def save(self, t: Template, overwrite: bool = False) -> Path:
        if self.is_builtin(t.name) or t.is_default:
            raise TemplateStoreError("기본 템플릿은 덮어쓸 수 없습니다. 복제한 뒤 새 이름으로 저장하세요.")
        p = self._path(t.name)
        if p.exists():
            if not overwrite:
                raise TemplateStoreError(f"같은 이름의 템플릿이 이미 있습니다: {t.name}")
            self._backup(p)
            old = Template.from_json(p.read_text(encoding="utf-8"))
            t.version = old.version + 1
        t.modified = _dt.datetime.now().isoformat(timespec="seconds")
        p.write_text(t.to_json(), encoding="utf-8")
        return p

    def _backup(self, p: Path) -> None:
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(p, self.folder / "_backup" / f"{p.stem}_{stamp}.json")

    def delete(self, name: str) -> None:
        if self.is_builtin(name):
            raise TemplateStoreError("기본 템플릿은 삭제할 수 없습니다.")
        p = self._path(name)
        self._backup(p)
        p.unlink()

    def rename(self, old: str, new: str) -> None:
        if self.is_builtin(old):
            raise TemplateStoreError("기본 템플릿은 이름을 바꿀 수 없습니다.")
        t = self.load(old)
        t.name = new
        self.save(t)
        self._path(old).unlink()

    def export(self, name: str, dest: str | Path) -> None:
        Path(dest).write_text(self.load(name).to_json(), encoding="utf-8")

    def import_file(self, src: str | Path) -> Template:
        t = Template.from_json(Path(src).read_text(encoding="utf-8"))
        t.is_default = False
        base, n = t.name, 2
        while t.name in self.names():
            t.name = f"{base}_{n}"; n += 1
        self.save(t)
        return t
