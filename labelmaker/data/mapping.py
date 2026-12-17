"""엑셀 열 → 표준 데이터 필드 매핑.

- 열 이름 자동 인식(동의어), 수동 연결, 매핑 설정 JSON 저장·재사용
- '영문색상코드||NAVY' 같은 값은 구분자 뒤만 사용(after_delimiter)
- 상품명·품번·한글색상이 한 칸에 합쳐진 경우 '상세상품명 분리 규칙' 사용
  패턴: '<상품명>(<품번>) <한글색상> <사이즈>'. 패턴에 맞지 않으면 추정하지 않고 '확인 필요'.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

FIELDS = ["브랜드", "상품명", "상품코드", "한글색상", "영문색상", "사이즈", "판매가격", "바코드번호", "출력수량"]

SYNONYMS: dict[str, list[str]] = {
    "브랜드": ["브랜드", "브랜드명", "brand"],
    "상품명": ["상품명", "제품명", "품명", "제품이름", "상품이름"],
    "상품코드": ["상품코드", "품번", "제품코드", "스타일코드", "style", "item code"],
    "한글색상": ["한글색상", "색상", "컬러", "색상명", "한글컬러"],
    "영문색상": ["영문색상", "영문컬러", "color", "colour", "색상코드", "영문색상코드"],
    "사이즈": ["사이즈", "size", "치수", "사이즈코드"],
    "판매가격": ["판매가격", "판매가", "가격", "소비자가", "정가", "price", "tag가"],
    "바코드번호": ["바코드번호", "바코드", "표준바코드번호", "ean", "ean13", "gtin", "barcode", "고유번호"],
    "출력수량": ["출력수량", "수량", "인쇄수량", "qty", "quantity"],
}

DETAIL_NAME_COLUMNS = ["상세상품명", "상품상세명", "전체상품명"]
DETAIL_PATTERN = re.compile(r"^(?P<name>.+?)\s*\((?P<code>[^()\s]+)\)\s+(?P<color>.+?)\s+(?P<size>\S+)$")


@dataclass
class FieldSource:
    column: str | None = None  # 열 이름
    after_delimiter: str | None = None  # 예: "||"
    split_from: str | None = None  # 상세상품명 열 이름
    part: str | None = None  # name | code | color | size

    def describe(self) -> str:
        if self.split_from:
            extra = f", '{self.column}' 열과 비교" if self.column else ""
            return f"'{self.split_from}' 분리({self.part}{extra})"
        if self.column:
            d = f" ('{self.after_delimiter}' 뒤)" if self.after_delimiter else ""
            return f"'{self.column}'{d}"
        return "(연결 안 됨)"


@dataclass
class Mapping:
    sheet: str | None = None
    header_row: int = 0  # 0부터
    fields: dict[str, FieldSource] = field(default_factory=dict)
    preset: str = ""

    def to_json(self) -> str:
        d = {"sheet": self.sheet, "header_row": self.header_row, "preset": self.preset,
             "fields": {k: asdict(v) for k, v in self.fields.items()}}
        return json.dumps(d, ensure_ascii=False, indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Mapping":
        d = json.loads(text)
        return cls(sheet=d.get("sheet"), header_row=d.get("header_row", 0), preset=d.get("preset", ""),
                   fields={k: FieldSource(**v) for k, v in d.get("fields", {}).items()})

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_json(), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Mapping":
        return cls.from_json(Path(path).read_text(encoding="utf-8"))


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-()]", "", s).lower()


def auto_detect(headers: list[str], sample_rows: list[list[str]] | None = None,
                size_from_detail: bool = False) -> Mapping:
    """헤더 이름(과 일부 데이터 행)으로 매핑을 추정한다. 결과는 화면에서 사용자가 확인·수정한다.

    size_from_detail: 상세상품명 열이 있으면 사이즈를 사이즈(코드) 열이 아니라 상세상품명 끝에서 꺼낸다.
    이때 사이즈 열은 비교용으로만 남겨, 값이 다르면 '확인 필요'로 알려 준다."""
    normed = {_norm(h): h for h in headers if h.strip()}
    m = Mapping()
    detail = next((normed[_norm(c)] for c in DETAIL_NAME_COLUMNS if _norm(c) in normed), None)

    def find(field_name: str) -> str | None:
        for syn in SYNONYMS[field_name]:
            if _norm(syn) in normed:
                return normed[_norm(syn)]
        return None

    for f in FIELDS:
        col = find(f)
        if col:
            m.fields[f] = FieldSource(column=col)
    # 영문색상: '색상'이 한글색상으로 잡힌 열과 겹치지 않게
    if "한글색상" in m.fields and "영문색상" in m.fields and m.fields["한글색상"].column == m.fields["영문색상"].column:
        del m.fields["한글색상"]
    if detail:
        for f, part in (("상품명", "name"), ("상품코드", "code"), ("한글색상", "color")):
            if f not in m.fields:
                m.fields[f] = FieldSource(split_from=detail, part=part)
        m.preset = "상세상품명 분리"
    if sample_rows:
        idx = {h: i for i, h in enumerate(headers)}
        for src in m.fields.values():
            if not src.column or src.column not in idx:
                continue
            vals = [r[idx[src.column]] for r in sample_rows if idx[src.column] < len(r) and r[idx[src.column]].strip()]
            for delim in ("||", "|", "::"):
                if vals and all(delim in v for v in vals):
                    src.after_delimiter = delim
                    break
    if size_from_detail and detail:
        old = m.fields.get("사이즈")
        m.fields["사이즈"] = FieldSource(column=old.column if old else None,
                                       after_delimiter=old.after_delimiter if old else None,
                                       split_from=detail, part="size")
    return m


def apply_delimiter(value: str, delim: str | None) -> str:
    if delim and delim in value:
        return value.split(delim)[-1].strip()
    return value.strip()


def split_detail_name(value: str) -> dict[str, str] | None:
    """'투엘라 여성 … 티셔츠(W8ST17) 네이비 S' → name/code/color/size. 맞지 않으면 None."""
    mt = DETAIL_PATTERN.match(value.strip())
    if not mt:
        return None
    return {k: v.strip() for k, v in mt.groupdict().items()}
