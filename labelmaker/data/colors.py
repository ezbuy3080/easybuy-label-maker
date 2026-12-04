"""한글 색상명 → 기본 영문 색상명 자동 변환(내장 사전 + 사용자 사전).

사전에 있는 낱말로만 조합한다(예: 웜+그레이 → WARM GRAY, 네온+라임 → NEON LIME).
사전 낱말로 전부 나눌 수 없으면 추측하지 않고 None을 돌려준다(사용자가 사전에 추가하거나 직접 입력).
"""
from __future__ import annotations

import json
from pathlib import Path

# 색 이름
BASE = {
    "블랙": "BLACK", "검정": "BLACK", "화이트": "WHITE", "흰색": "WHITE", "오프화이트": "OFF WHITE",
    "아이보리": "IVORY", "크림": "CREAM", "베이지": "BEIGE", "오트밀": "OATMEAL", "샌드": "SAND", "스톤": "STONE",
    "토프": "TAUPE", "그레이": "GRAY", "회색": "GRAY", "차콜": "CHARCOAL", "멜란지": "MELANGE",
    "네이비": "NAVY", "블루": "BLUE", "스카이블루": "SKY BLUE", "스카이": "SKY", "소라": "SKY BLUE", "코발트": "COBALT",
    "인디고": "INDIGO", "데님": "DENIM", "민트": "MINT", "그린": "GREEN", "카키": "KHAKI", "올리브": "OLIVE",
    "레드": "RED", "와인": "WINE", "버건디": "BURGUNDY", "핑크": "PINK", "코랄": "CORAL", "오렌지": "ORANGE",
    "옐로우": "YELLOW", "옐로": "YELLOW", "머스타드": "MUSTARD", "라임": "LIME", "퍼플": "PURPLE",
    "라벤더": "LAVENDER", "바이올렛": "VIOLET", "브라운": "BROWN", "카멜": "CAMEL", "모카": "MOCHA",
    "실버": "SILVER", "골드": "GOLD", "청록": "TEAL", "틸": "TEAL", "피치": "PEACH", "살구": "APRICOT",
    "로즈": "ROSE", "블러쉬": "BLUSH", "에메랄드": "EMERALD", "터콰이즈": "TURQUOISE", "아쿠아": "AQUA",
}
# 꾸밈말
MODIFIERS = {
    "네온": "NEON", "라이트": "LIGHT", "다크": "DARK", "딥": "DEEP", "웜": "WARM", "쿨": "COOL", "페일": "PALE",
    "파스텔": "PASTEL", "더스티": "DUSTY", "소프트": "SOFT", "미디엄": "MEDIUM", "미드": "MID", "글로시": "GLOSSY",
    "매트": "MATTE", "메탈릭": "METALLIC", "빈티지": "VINTAGE", "연": "LIGHT", "진": "DARK", "애쉬": "ASH",
}
DEFAULT = {**MODIFIERS, **BASE}


def user_dict_path(data_dir: Path) -> Path:
    return Path(data_dir) / "색상사전.json"


def load_user_dict(path: Path) -> dict[str, str]:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return {str(k).strip(): str(v).strip().upper() for k, v in d.items() if str(k).strip() and str(v).strip()}
    except (OSError, ValueError):
        return {}


def save_user_dict(path: Path, d: dict[str, str]) -> None:
    Path(path).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def to_english(korean: str, user: dict[str, str] | None = None) -> str | None:
    """사용자 사전(통째 일치 우선) → 내장 사전 낱말 조합. 못 나누면 None."""
    s = (korean or "").strip()
    if not s:
        return None
    user = user or {}
    if s in user:
        return user[s]
    words = {**DEFAULT, **user}
    key = s.replace(" ", "")
    if key in words:
        return words[key]
    # 가장 적은 낱말 수로 전부 나누기(동적 계획법)
    n = len(key)
    best: list[list[str] | None] = [None] * (n + 1)
    best[0] = []
    for i in range(n):
        if best[i] is None:
            continue
        for j in range(i + 1, n + 1):
            w = key[i:j]
            if w in words and (best[j] is None or len(best[i]) + 1 < len(best[j])):
                best[j] = best[i] + [words[w]]
    return " ".join(best[n]) if best[n] else None


def apply_english(products, user: dict[str, str] | None = None) -> tuple[int, list[str]]:
    """각 상품의 영문색상을 한글색상에서 자동으로 채운다(엑셀 원래 값은 보존, 수정값으로 기록).
    돌려주는 값: (바뀐 상품 수, 사전에 없어 바꾸지 못한 한글 색상 목록)."""
    changed, unknown = 0, []
    for p in products:
        ko = p.get("한글색상")
        en = to_english(ko, user)
        if en is None:
            if ko and ko not in unknown:
                unknown.append(ko)
            continue
        if p.get("영문색상") != en:
            p.set("영문색상", en)
            changed += 1
    return changed, unknown
