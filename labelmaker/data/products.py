"""상품 데이터 모델, 엑셀 → 상품 목록 변환, 매칭·오류 검출."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from ..barcode import ean13
from .excel_io import Sheet
from .mapping import FIELDS, Mapping, apply_delimiter, split_detail_name

OK, CHECK, ERROR = "정상", "확인 필요", "오류"
_RANK = {OK: 0, CHECK: 1, ERROR: 2}


@dataclass
class Issue:
    level: str  # 확인 필요 | 오류
    field: str  # 관련 필드('' = 전체)
    message: str
    source: str = "validate"  # parse = 엑셀 구조 문제(불러올 때 확정), validate = 검증 결과(다시 계산)


@dataclass
class Product:
    row_number: int  # 원본 엑셀 행 번호(1부터)
    original: dict[str, str]  # 엑셀에서 읽은 값
    overrides: dict[str, str] = field(default_factory=dict)  # 사용자 수정값
    eps_file: str = ""
    issues: list[Issue] = field(default_factory=list)
    selected: bool = True

    def get(self, name: str) -> str:
        if name in self.overrides:
            return self.overrides[name]
        return self.original.get(name, "")

    def set(self, name: str, value: str) -> None:
        """사용자 수정. 원본과 같으면 수정 기록을 지운다."""
        if value == self.original.get(name, ""):
            self.overrides.pop(name, None)
        else:
            self.overrides[name] = value

    @property
    def barcode(self) -> str:
        return self.get("바코드번호")

    @property
    def quantity(self) -> int:
        q = self.get("출력수량").strip()
        if not q:
            return 1
        try:
            return max(0, int(float(q)))
        except ValueError:
            return 1

    @property
    def status(self) -> str:
        worst = OK
        for i in self.issues:
            if _RANK[i.level] > _RANK[worst]:
                worst = i.level
        return worst

    def values(self) -> dict[str, str]:
        return {f: self.get(f) for f in FIELDS}


def products_from_sheet(sheet: Sheet, mapping: Mapping) -> list[Product]:
    header = sheet.rows[mapping.header_row]
    col_index = {h.strip(): i for i, h in enumerate(header) if h.strip()}
    products = []
    for r in range(mapping.header_row + 1, len(sheet.rows)):
        row = sheet.rows[r]
        if not any(c.strip() for c in row):
            continue  # 빈 행
        original: dict[str, str] = {}
        issues: list[Issue] = []
        split_cache: dict[str, dict | None] = {}
        for f, src in mapping.fields.items():
            if src.split_from:
                if src.split_from not in col_index:
                    issues.append(Issue(ERROR, f, f"열 '{src.split_from}'을(를) 찾을 수 없습니다.", "parse"))
                    continue
                if src.split_from not in split_cache:
                    raw = row[col_index[src.split_from]]
                    parts = split_detail_name(raw)
                    split_cache[src.split_from] = parts
                    if parts is None and raw.strip():
                        issues.append(Issue(CHECK, "", f"'{src.split_from}' 값이 '상품명(품번) 색상 사이즈' 형식이 아니어서 분리하지 않았습니다: {raw}", "parse"))
                parts = split_cache[src.split_from]
                original[f] = parts[src.part] if parts else ""
                if f == "사이즈" and src.column and src.column in col_index:
                    # 상세상품명에서 사이즈를 꺼낼 때 사이즈 열은 비교용으로만 보관
                    original["_사이즈열"] = apply_delimiter(row[col_index[src.column]], src.after_delimiter)
                if parts is not None and src.part == "name":
                    original["_분리사이즈"] = parts["size"]
            elif src.column:
                if src.column not in col_index:
                    issues.append(Issue(ERROR, f, f"열 '{src.column}'을(를) 찾을 수 없습니다.", "parse"))
                    continue
                original[f] = apply_delimiter(row[col_index[src.column]], src.after_delimiter)
        brand, name = original.get("브랜드", "").strip(), original.get("상품명", "").strip()
        if brand and name.startswith(brand + " ") and name[len(brand):].strip():
            # 엑셀 브랜드 열 값과 글자가 정확히 같을 때만 상품명 앞에서 뺀다(스티커는 '브랜드 상품명'으로 다시 합쳐 출력)
            original["상품명"] = name[len(brand):].strip()
            original["_브랜드포함상품명"] = name
        p = Product(row_number=r + 1, original=original, issues=issues)
        products.append(p)
    return products


def _price_issue(value: str) -> str | None:
    if not value.strip():
        return None
    digits = re.sub(r"[,\s원₩]", "", value)
    if not digits.isdigit():
        return f"판매가격 형식을 인식할 수 없습니다: '{value}'"
    return None


def format_price(value: str) -> str:
    """'119000', '119,000', '119,000원' → '119,000'. 인식 불가 시 원본 그대로."""
    digits = re.sub(r"[,\s원₩]", "", value)
    if digits.isdigit():
        return f"{int(digits):,}"
    return value


def validate_products(products: list[Product]) -> None:
    """데이터·번호 오류를 검출해 각 상품의 issues를 갱신한다. 값을 고치지 않는다.

    파싱 단계 issue(엑셀 구조 문제)는 유지하고, 검증 issue는 다시 계산한다.
    필수 필드 누락은 출력 유형별로 template 검사에서 판단한다(여기서는 '확인 필요'로 표시).
    """
    for p in products:
        p.issues = [i for i in p.issues if i.source in ("parse", "eps")]
        bc = p.barcode
        for e in ean13.validate(bc):
            p.issues.append(Issue(ERROR, "바코드번호", e))
        for f in ("상품명", "상품코드", "한글색상", "영문색상", "사이즈"):
            if not p.get(f).strip():
                p.issues.append(Issue(CHECK, f, f"{f} 값이 비어 있습니다."))
        if not p.get("판매가격").strip():
            p.issues.append(Issue(CHECK, "판매가격", "판매가격이 비어 있습니다(상품택 출력 불가)."))
        else:
            pe = _price_issue(p.get("판매가격"))
            if pe:
                p.issues.append(Issue(ERROR, "판매가격", pe))
        split_size = p.original.get("_분리사이즈")
        if split_size and p.get("사이즈") and split_size != p.get("사이즈") and "사이즈" not in p.overrides:
            p.issues.append(Issue(CHECK, "사이즈", f"상세상품명의 사이즈({split_size})와 사이즈 열({p.get('사이즈')})이 다릅니다."))
        col_size = p.original.get("_사이즈열")
        if col_size and p.get("사이즈") and col_size != p.get("사이즈") and "사이즈" not in p.overrides:
            p.issues.append(Issue(CHECK, "사이즈", f"상세상품명에서 꺼낸 사이즈({p.get('사이즈')})를 씁니다. 사이즈 열 값({col_size})과 다릅니다."))

    by_code: dict[str, list[Product]] = defaultdict(list)
    for p in products:
        if p.barcode:
            by_code[p.barcode].append(p)
    for code, ps in by_code.items():
        if len(ps) > 1:
            rows = ", ".join(str(x.row_number) for x in ps)
            for p in ps:
                p.issues.append(Issue(ERROR, "바코드번호", f"바코드 번호 중복({rows}행)"))
            opts = {(x.get("상품코드"), x.get("한글색상"), x.get("영문색상"), x.get("사이즈")) for x in ps}
            if len(opts) > 1:
                for p in ps:
                    p.issues.append(Issue(ERROR, "바코드번호", f"서로 다른 옵션에 같은 바코드({rows}행)"))

    by_option: dict[tuple, list[Product]] = defaultdict(list)
    for p in products:
        key = (p.get("상품코드"), p.get("한글색상"), p.get("영문색상"), p.get("사이즈"))
        if all(key):
            by_option[key].append(p)
    for key, ps in by_option.items():
        codes = {p.barcode for p in ps}
        if len(codes) > 1:
            rows = ", ".join(str(x.row_number) for x in ps)
            for p in ps:
                p.issues.append(Issue(ERROR, "바코드번호", f"같은 옵션({'/'.join(key)})에 서로 다른 바코드({rows}행)"))


def summary(products: list[Product]) -> dict[str, int]:
    s = {"전체": len(products), OK: 0, CHECK: 0, ERROR: 0, "출력수량": 0}
    for p in products:
        s[p.status] += 1
        s["출력수량"] += p.quantity
    return s


def split_brand(products: list[Product], brand: str) -> int:
    """상품명이 '브랜드 '로 시작하는 상품만 브랜드 칸으로 옮긴다(사용자가 적은 브랜드 글자와 정확히 같을 때만).
    추정하지 않으며 원래 값은 보존되어 되돌릴 수 있다. 바뀐 상품 수를 돌려준다."""
    brand = brand.strip()
    if not brand:
        return 0
    n = 0
    for p in products:
        name = p.get("상품명").strip()
        if name.startswith(brand + " ") and name[len(brand):].strip():
            p.set("브랜드", brand)
            p.set("상품명", name[len(brand):].strip())
            n += 1
    return n


def replace_text(products: list[Product], field: str, find: str, repl: str) -> int:
    """체크한 상품들의 한 항목에서 글자를 찾아 바꾼다(예: 상품명에서 '투엘라 ' 빼기). 바뀐 상품 수를 돌려준다.
    바코드번호는 대상이 아니다(번호 임의 변경 금지). 원래 값은 보존되어 언제든 되돌릴 수 있다."""
    if field == "바코드번호":
        raise ValueError("바코드번호는 찾아 바꾸기로 바꿀 수 없습니다.")
    if not find:
        return 0
    n = 0
    for p in products:
        cur = p.get(field)
        if find in cur:
            new = " ".join(cur.replace(find, repl).split())  # 빠진 자리의 겹친 공백 정리
            p.set(field, new)
            n += 1
    return n

