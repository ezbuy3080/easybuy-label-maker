"""EAN-13 표준 바코드 엔진.

이 모듈은 디자인 템플릿과 독립적이다. 템플릿은 위치와 허용 너비만 지정하고,
막대 패턴·폭·간격·가드바·Quiet Zone·숫자 배치는 이 모듈만 결정한다.

기준 (02_바코드_표준규격.md, GS1 Korea 2024 자료):
  - 표준(100%) 37.29mm × 22.85mm(바 높이), X-dimension 0.330mm
  - 너비 37.29mm = (좌측 Quiet Zone 11X + 심볼 95X + 우측 Quiet Zone 7X) = 113X
  - 배율 80% ~ 200% (최소 29.83mm, 최대 74.58mm), 가로·세로 비율 고정
"""
from __future__ import annotations

from dataclasses import dataclass, field

STD_X_MM = 0.330
STD_BAR_HEIGHT_MM = 22.85
LEFT_QZ_MODULES = 11
RIGHT_QZ_MODULES = 7
SYMBOL_MODULES = 95
TOTAL_MODULES = LEFT_QZ_MODULES + SYMBOL_MODULES + RIGHT_QZ_MODULES  # 113
STD_WIDTH_MM = round(TOTAL_MODULES * STD_X_MM, 2)  # 37.29
MIN_MAGNIFICATION = 0.80
MAX_MAGNIFICATION = 2.00
GUARD_EXTENSION_MODULES = 5  # 가드바는 일반 바보다 5X 아래로 연장
DIGIT_GAP_MODULES = 1  # 일반 바 하단과 숫자 윗선 사이 간격

# 좌측 6자리 인코딩 패턴(첫 자리 숫자로 결정)
PARITY = {
    "0": "LLLLLL", "1": "LLGLGG", "2": "LLGGLG", "3": "LLGGGL", "4": "LGLLGG",
    "5": "LGGLLG", "6": "LGGGLL", "7": "LGLGLG", "8": "LGLGGL", "9": "LGGLGL",
}
L_CODE = {
    "0": "0001101", "1": "0011001", "2": "0010011", "3": "0111101", "4": "0100011",
    "5": "0110001", "6": "0101111", "7": "0111011", "8": "0110111", "9": "0001011",
}
R_CODE = {d: "".join("1" if b == "0" else "0" for b in c) for d, c in L_CODE.items()}
G_CODE = {d: c[::-1] for d, c in R_CODE.items()}

START_GUARD = "101"
CENTER_GUARD = "01010"
END_GUARD = "101"


class BarcodeError(ValueError):
    """번호 또는 규격 오류. 자동 보정하지 않는다."""


def compute_check_digit(first12: str) -> int:
    """첫 12자리로 체크디지트를 계산한다(검증용). 홀수 위치 합 + 짝수 위치 합×3."""
    if len(first12) != 12 or not first12.isdigit():
        raise BarcodeError("체크디지트 계산에는 숫자 12자리가 필요합니다.")
    digits = [int(c) for c in first12]
    total = sum(digits[0::2]) + 3 * sum(digits[1::2])
    return (10 - total % 10) % 10


def validate(code: str) -> list[str]:
    """번호 검증. 오류 메시지 목록을 돌려준다(빈 목록 = 정상). 번호를 고치지 않는다."""
    errors: list[str] = []
    if code is None or code == "":
        return ["바코드 번호가 비어 있습니다."]
    if code != code.strip():
        errors.append("바코드 번호 앞뒤에 공백이 있습니다.")
        code = code.strip()
    if not code.isdigit():
        errors.append(f"바코드 번호에 숫자가 아닌 문자가 있습니다: '{code}'")
        return errors
    if len(code) != 13:
        errors.append(f"EAN-13은 13자리여야 합니다. 현재 {len(code)}자리입니다.")
        return errors
    expected = compute_check_digit(code[:12])
    if int(code[12]) != expected:
        errors.append(
            f"체크디지트 오류: 마지막 자리 {code[12]}, 계산값 {expected}. 번호를 자동으로 고치지 않습니다."
        )
    return errors


def is_valid(code: str) -> bool:
    return not validate(code)


def encode_modules(code: str) -> str:
    """95모듈 비트 문자열('1' = 막대)."""
    errs = validate(code)
    if errs:
        raise BarcodeError(" / ".join(errs))
    first, left, right = code[0], code[1:7], code[7:]
    parity = PARITY[first]
    bits = START_GUARD
    for d, p in zip(left, parity):
        bits += L_CODE[d] if p == "L" else G_CODE[d]
    bits += CENTER_GUARD
    for d in right:
        bits += R_CODE[d]
    bits += END_GUARD
    assert len(bits) == SYMBOL_MODULES
    return bits


def guard_module_indices() -> set[int]:
    idx = set(range(0, 3)) | set(range(45, 50)) | set(range(92, 95))
    return idx


@dataclass
class Bar:
    x_mm: float  # 심볼 원점(좌측 Quiet Zone 시작) 기준
    width_mm: float
    height_mm: float
    is_guard: bool


@dataclass
class DigitSlot:
    char: str
    center_x_mm: float
    slot_width_mm: float
    kind: str  # "first", "left", "right", "indicator"


@dataclass
class BarcodeGeometry:
    code: str
    magnification: float
    x_dim_mm: float
    bar_height_mm: float
    guard_height_mm: float
    width_mm: float  # Quiet Zone 포함 전체 너비
    left_qz_mm: float
    right_qz_mm: float
    bars: list[Bar] = field(default_factory=list)
    digits: list[DigitSlot] = field(default_factory=list)
    digit_top_mm: float = 0.0

    @property
    def symbol_left_mm(self) -> float:
        return self.left_qz_mm

    @property
    def symbol_right_mm(self) -> float:
        return self.left_qz_mm + SYMBOL_MODULES * self.x_dim_mm


def magnification_for_width(width_mm: float) -> float:
    return width_mm / STD_WIDTH_MM


def check_size(width_mm: float) -> list[str]:
    # GS1 표기값(29.83mm / 74.58mm)은 소수 둘째 자리 반올림 값이므로 같은 정밀도로 비교한다.
    w = round(width_mm, 2)
    errs = []
    if w < round(STD_WIDTH_MM * MIN_MAGNIFICATION, 2):
        errs.append(
            f"바코드 너비 {width_mm:.2f}mm는 최소 규격(80%, {STD_WIDTH_MM * MIN_MAGNIFICATION:.2f}mm)보다 작습니다."
        )
    if w > round(STD_WIDTH_MM * MAX_MAGNIFICATION, 2):
        errs.append(
            f"바코드 너비 {width_mm:.2f}mm는 최대 규격(200%, {STD_WIDTH_MM * MAX_MAGNIFICATION:.2f}mm)보다 큽니다."
        )
    return errs


def standard_bar_height(width_mm: float) -> float:
    return STD_BAR_HEIGHT_MM * magnification_for_width(width_mm)


MIN_BAR_HEIGHT_MM = 5.0  # 단축 바코드 하한(이보다 낮으면 판독 위험이 커 출력을 막는다)


def check_bar_height(width_mm: float, bar_height_mm: float | None) -> tuple[list[str], list[str]]:
    """(오류, 경고). 바 높이를 지정하지 않으면 표준 비율 높이이므로 문제 없음."""
    if bar_height_mm is None:
        return [], []
    std = standard_bar_height(width_mm)
    if bar_height_mm < MIN_BAR_HEIGHT_MM - 1e-9:
        return [f"바 높이 {bar_height_mm:.2f}mm는 허용 하한 {MIN_BAR_HEIGHT_MM:.1f}mm보다 낮습니다."], []
    if bar_height_mm > std * 1.5 + 1e-9:
        return [f"바 높이 {bar_height_mm:.2f}mm가 표준 비율 높이({std:.2f}mm)보다 지나치게 높습니다."], []
    if bar_height_mm < std - 0.005:
        return [], [f"단축 바코드: 바 높이 {bar_height_mm:.2f}mm(표준 비율 {std:.2f}mm의 {bar_height_mm / std * 100:.0f}%). "
                    "시험 인쇄 후 실제 스캐너 판독을 확인하세요."]
    return [], []


def build_geometry(code: str, width_mm: float = STD_WIDTH_MM, bar_height_mm: float | None = None) -> BarcodeGeometry:
    """번호와 전체 너비(Quiet Zone 포함)로 표준 기하 구조를 만든다.
    높이는 기본적으로 비율로 고정. bar_height_mm를 주면(템플릿에서 사용자 확인한 단축 높이) 바 높이만 바꾸고
    막대 폭·간격·가드바 연장(5X)·Quiet Zone·숫자 배치는 그대로 표준을 따른다."""
    size_errs = check_size(width_mm)
    if size_errs:
        raise BarcodeError(" / ".join(size_errs))
    h_errs, _w = check_bar_height(width_mm, bar_height_mm)
    if h_errs:
        raise BarcodeError(" / ".join(h_errs))
    bits = encode_modules(code)
    m = magnification_for_width(width_mm)
    x = STD_X_MM * m
    bar_h = STD_BAR_HEIGHT_MM * m if bar_height_mm is None else float(bar_height_mm)
    guard_h = bar_h + GUARD_EXTENSION_MODULES * x
    geo = BarcodeGeometry(
        code=code, magnification=m, x_dim_mm=x, bar_height_mm=bar_h, guard_height_mm=guard_h,
        width_mm=TOTAL_MODULES * x, left_qz_mm=LEFT_QZ_MODULES * x, right_qz_mm=RIGHT_QZ_MODULES * x,
        digit_top_mm=bar_h + DIGIT_GAP_MODULES * x,
    )
    guards = guard_module_indices()
    i = 0
    while i < SYMBOL_MODULES:
        if bits[i] == "1":
            j = i
            while j < SYMBOL_MODULES and bits[j] == "1":
                j += 1
            is_guard = i in guards
            geo.bars.append(Bar(
                x_mm=(LEFT_QZ_MODULES + i) * x, width_mm=(j - i) * x,
                height_mm=guard_h if is_guard else bar_h, is_guard=is_guard,
            ))
            i = j
        else:
            i += 1
    slot = 7 * x
    # 첫 자리: 좌측 Quiet Zone 안, 시작 가드바 바로 왼쪽 7X 칸
    geo.digits.append(DigitSlot(code[0], (LEFT_QZ_MODULES - 3.5 - 0.5) * x, slot, "first"))
    for k in range(6):
        cx = (LEFT_QZ_MODULES + 3 + 7 * k + 3.5) * x
        geo.digits.append(DigitSlot(code[1 + k], cx, slot, "left"))
    for k in range(6):
        cx = (LEFT_QZ_MODULES + 3 + 42 + 5 + 7 * k + 3.5) * x
        geo.digits.append(DigitSlot(code[7 + k], cx, slot, "right"))
    # 여백지시자 '>' : 우측 Quiet Zone 안
    geo.digits.append(DigitSlot(">", (LEFT_QZ_MODULES + SYMBOL_MODULES + 3.5) * x, slot, "indicator"))
    return geo


def decode_modules(bits: str) -> str | None:
    """95모듈 비트열을 번호로 되돌린다(자체 검증용)."""
    if len(bits) != 95 or bits[:3] != START_GUARD or bits[45:50] != CENTER_GUARD or bits[92:] != END_GUARD:
        return None
    inv_l = {v: k for k, v in L_CODE.items()}
    inv_g = {v: k for k, v in G_CODE.items()}
    inv_r = {v: k for k, v in R_CODE.items()}
    left, parity = "", ""
    for k in range(6):
        c = bits[3 + 7 * k: 10 + 7 * k]
        if c in inv_l:
            left += inv_l[c]; parity += "L"
        elif c in inv_g:
            left += inv_g[c]; parity += "G"
        else:
            return None
    right = ""
    for k in range(6):
        c = bits[50 + 7 * k: 57 + 7 * k]
        if c not in inv_r:
            return None
        right += inv_r[c]
    first = {v: k for k, v in PARITY.items()}.get(parity)
    if first is None:
        return None
    return first + left + right
