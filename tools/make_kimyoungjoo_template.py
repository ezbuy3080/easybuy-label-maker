"""김영주스포츠 상품택 기본 템플릿 생성기.

기준: 사용자 제공 '김영주스포츠 텍바코드 폰트 및 사이즈 참고.ai'(samples/reference, 2026-12-16).
AI 안의 실제 좌표(pt)를 택 외곽선 좌측 상단 기준 mm로 옮긴다. 다시 만들 때:
    python tools/make_kimyoungjoo_template.py
"""
from __future__ import annotations

import json
from pathlib import Path

K = 25.4 / 72.0
X0, Y0 = 370.653, 141.801  # AI 택 외곽선 좌측 상단(pt, 위에서 아래)
FONT = "Malgun Gothic Bold"  # 맑은 고딕 Bold(Windows 기본 글꼴, 프로그램에 포함하지 않음)
SIZE = 6.7
LS = 1.343  # 품명 두 줄 간격 9pt / 6.7pt
# 맑은 고딕 Bold: unitsPerEm 2048, hhea ascent 2229, descent -495 (AI 안 글꼴에서 확인)
ASC, DESC = 2229 / 2048, 495 / 2048


def top_from_baseline(baseline_mm: float, line_spacing: float = LS) -> float:
    s = SIZE * K
    lh = s * line_spacing
    return round(baseline_mm - ((lh - (ASC + DESC) * s) / 2 + ASC * s), 3)


def mm_x(pt: float) -> float:
    return round((pt - X0) * K, 3)


def mm_y(pt: float) -> float:
    return round((pt - Y0) * K, 3)


def text(eid, content, x, y, w, h, name, align="left", max_lines=1, line_spacing=LS, **kw):
    d = {"id": eid, "content": content, "x": x, "y": y, "w": w, "h": h, "font": FONT, "size_pt": SIZE,
         "color": "#000000", "align": align, "valign": "top", "line_spacing": line_spacing,
         "letter_spacing_pt": 0.0, "wrap": True, "max_lines": max_lines, "first_line_indent": 0.0,
         "auto_tighten": False, "min_letter_spacing_pt": -0.5, "auto_shrink": False, "min_size_pt": 6.0,
         "width_pct": 95.0, "stroke_pt": 0.0, "visible": True, "locked": False, "y_after": None, "y_gap": 0.0,
         "name": name, "type": "text"}
    d.update(kw)
    return d


# 참고 AI의 글자는 장평 95%(글자 행렬 6.365/6.7). 항목명(균등 배분) 영역은 참고 파일의 '판매가격' 폭에 맞춤
LABEL_X, LABEL_W = 2.2, 9.05
COLON_X = 11.86
VALUE_X = 13.48  # AI 값 글자 시작 408.87pt
VALUE_W = round(34.0 - VALUE_X, 2)  # 오른쪽 안전영역(1mm)까지
LINE_H = round(SIZE * K * LS, 3)

# (id, 항목명, 값, AI 기준선 mm, 최대 줄 수)
ROWS = [
    ("code", "품번", "{상품코드}", 25.184, 1),
    ("name", "품명", "{상품명}", 31.791, 2),
    ("color", "색상", "{한글색상}\u200b({영문색상})", 39.724, 2),
    ("size", "치수", "{사이즈}", 46.581, 1),
    ("price", "판매가격", "{판매가격}", 52.601, 1),
    ("code2", "품번", "{상품코드}", 85.049, 1),
    ("price2", "판매가격", "{판매가격}", 91.012, 1),
]
NAMES = {"code": "품번", "name": "품명", "color": "색상", "size": "치수", "price": "판매가격",
         "code2": "품번(절취부)", "price2": "판매가격(절취부)"}


def build() -> dict:
    els = [
        {"id": "outline", "shape": "rounded", "x": 0.0, "y": 0.0, "w": 35.0, "h": 110.0,
         "radius": round(mm_x(375.813), 2), "radius_y": round(mm_y(151.943), 2),
         "stroke": "#000000", "stroke_width": 0.2, "fill": "", "dash": "", "role": "cut",
         "visible": True, "locked": False, "name": "택 외곽선(재단선)", "type": "shape"},
        {"id": "hole", "shape": "ellipse", "x": 15.75, "y": 3.65, "w": 3.5, "h": 3.5, "radius": 0.0, "radius_y": 0.0,
         "stroke": "#000000", "stroke_width": 0.2, "fill": "", "dash": "", "role": "cut",
         "visible": True, "locked": False, "name": "끈 구멍(재단선)", "type": "shape"},
        # 로고: 사용자 원본 'kim.ai'(2026-12-17, 29.22×6.42mm 윤곽선). 참고 AI 로고와 같은 중심(17.79, 15.31mm)에 놓음
        {"id": "logo", "path": "assets/logo_kimyoungjoo.json", "x": 3.18, "y": 12.1, "w": 29.217, "h": 6.423,
         "visible": True, "locked": False, "name": "로고(KIM YOUNG JOO SPORTS)", "type": "image"},
    ]
    for rid, label, value, baseline, lines in ROWS:
        y = top_from_baseline(baseline)
        nm = NAMES[rid]
        els.append(text(f"{rid}_label", label, LABEL_X, y, LABEL_W, LINE_H, f"{nm} 항목", align="distribute",
                         stroke_pt=0.35))
        els.append(text(f"{rid}_colon", ":", COLON_X, y, 1.0, LINE_H, f"{nm} 쌍점", stroke_pt=0.35))
        extra = {}
        if rid == "name":
            extra = {"auto_tighten": True, "min_letter_spacing_pt": -0.3, "auto_shrink": True, "min_size_pt": 6.5}
        elif rid == "color":
            extra = {"auto_tighten": True, "min_letter_spacing_pt": -0.3}
        els.append(text(f"{rid}_value", value, VALUE_X, y, VALUE_W, round(LINE_H * lines, 3), nm,
                        max_lines=lines, **extra))
    els.append(text("company", "(주)이지바이\n소비자상담실 : 053-313-3080", 1.0, top_from_baseline(74.103, 1.2),
                    33.0, round(SIZE * K * 1.2 * 2, 3), "회사·상담실", align="center", max_lines=2, line_spacing=1.2))
    els.append({"id": "tear_line", "shape": "line", "x": mm_x(374.763), "y": mm_y(368.9348),
                "w": round((467.2791 - 374.763) * K, 3), "h": 0.0, "radius": 0.0, "radius_y": 0.0,
                "stroke": "#000000", "stroke_width": round(0.35 * K, 4), "fill": "",
                "dash": f"{1.968 * K:.3f} {0.984 * K:.3f}", "role": "print",
                "visible": True, "locked": False, "name": "절취선(점선)", "type": "shape"})
    width = 31.55
    bx = round(mm_x(384.137) - 11 * (width / 113), 3)
    for bid, top_pt, nm in (("barcode", 302.342, "바코드(위)"), ("barcode2", 408.995, "바코드(절취부)")):
        els.append({"id": bid, "x": bx, "y": mm_y(top_pt), "width_mm": width, "content": "{바코드번호}",
                    "digit_font": "NanumBarunGothic", "digit_size_pt": 7.7, "bar_height_mm": 10.0,
                    "color": "#000000", "visible": True, "locked": False, "name": nm, "type": "barcode"})
    return {
        "name": "김영주스포츠_상품택_35x110",
        "width_mm": 35.0, "height_mm": 110.0, "kind": "tag", "background": "#FFFFFF",
        "border_show": False, "border_width_mm": 0.2, "safe_margin_mm": 1.0, "version": 1,
        "is_default": True, "modified": "",
        "description": ("김영주스포츠 상품택 35×110mm. 사용자 제공 '김영주스포츠 텍바코드 폰트 및 사이즈 참고.ai'(2026-12-16) 좌표 그대로. "
                        "글꼴 맑은 고딕 Bold 6.7pt·장평 95%(Windows 기본 글꼴, 이 PC에 없으면 출력 차단). 항목명은 참고 파일처럼 0.35pt 외곽선으로 굵게. "
                        "바코드 2개(위·절취부), 너비 31.55mm(85%), 바 높이 10mm(가드바 제외) 단축 바코드: 사용자 확인 2026-12-17, 경고 표시. "
                        "고유번호 숫자는 참고 파일의 OCR-B 대신 나눔바른고딕(OCR-B가 설치되어 있으면 편집기에서 바꿀 수 있음). "
                        "로고는 사용자 원본 kim.ai(2026-12-17)의 벡터 윤곽선. 택 외곽선(모서리 가로 1.82·세로 3.58mm)·끈 구멍은 재단선."),
        "schema": 1,
        "elements": els,
    }


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "labelmaker" / "templates" / "김영주스포츠_상품택_35x110.json"
    out.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out)
