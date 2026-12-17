"""김영주스포츠 상품택 템플릿, 단축 바 높이, 바코드 2개, 글자 외곽선·점선·벡터 로고 선, 상세상품명 사이즈."""
import json
from pathlib import Path

import pytest

from labelmaker.barcode import ean13
from labelmaker.data.excel_io import load_workbook
from labelmaker.data.mapping import auto_detect
from labelmaker.data.products import CHECK, products_from_sheet, validate_products
from labelmaker.layout.engine import PathItem, ShapeItem, parse_dash, render_label, rrect_ops_xy
from labelmaker.layout.fonts import FontNotFound, get_font
from labelmaker.layout.template import Template, load_builtin
from labelmaker.output.batch import BatchOptions, generate
from labelmaker.render import vector
from labelmaker.verify import reread

ROOT = Path(__file__).resolve().parents[1]
KYJ = "김영주스포츠_상품택_35x110"
VALUES = {"상품명": "남성 에어터치 냉감 반팔 라운드 티셔츠", "상품코드": "M8ST25", "한글색상": "네이비", "영문색상": "NAVY",
          "사이즈": "110", "판매가격": "79000", "바코드번호": "8800428132503", "브랜드": ""}


def _has_malgun() -> bool:
    try:
        get_font("Malgun Gothic Bold")
        return True
    except FontNotFound:
        return False


def _kyj(substitute_font: bool) -> Template:
    t = load_builtin(KYJ)
    if substitute_font:  # 맑은 고딕이 없는 PC(리눅스 CI)에서 배치·바코드만 검사
        for e in t.elements:
            if getattr(e, "font", None) == "Malgun Gothic Bold":
                e.font = "NanumBarunGothic Bold"
    return t


# ------------------------------------------------------------ 바코드 엔진

def test_bar_height_override_keeps_standard_structure():
    std = ean13.build_geometry("8800428132503", 31.55)
    short = ean13.build_geometry("8800428132503", 31.55, 10.0)
    assert short.bar_height_mm == 10.0
    assert short.guard_height_mm == pytest.approx(10.0 + 5 * short.x_dim_mm)
    assert short.x_dim_mm == pytest.approx(std.x_dim_mm)
    assert [(b.x_mm, b.width_mm) for b in short.bars] == [(b.x_mm, b.width_mm) for b in std.bars]
    errs, warns = ean13.check_bar_height(31.55, 10.0)
    assert errs == [] and warns and "단축" in warns[0]
    assert ean13.check_bar_height(31.55, None) == ([], [])
    assert ean13.check_bar_height(31.55, 4.0)[0]  # 하한 5mm 미만 차단
    with pytest.raises(ean13.BarcodeError):
        ean13.build_geometry("8800428132503", 31.55, 4.0)


def test_parse_dash_and_elliptic_corner():
    assert parse_dash("0.69 0.35") == (0.69, 0.35)
    assert parse_dash("") == ()
    assert parse_dash("0.5") == (0.5, 0.5)
    assert parse_dash("a b") is None and parse_dash("0 0") is None
    ops = rrect_ops_xy(0, 0, 35, 110, 1.82, 3.58)
    assert ops[0] == ("M", 1.82, 0) and ops[2][-2:] == (35, 3.58) and ops[3] == ("L", 35, 110 - 3.58)


# ------------------------------------------------------------ 템플릿

def test_kyj_template_spec():
    t = load_builtin(KYJ)
    assert (t.width_mm, t.height_mm, t.kind, t.is_default) == (35.0, 110.0, "tag", True)
    bcs = [e for e in t.elements if e.type == "barcode"]
    assert len(bcs) == 2
    for b in bcs:
        assert b.width_mm == 31.55 and b.bar_height_mm == 10.0 and b.digit_size_pt == 7.7
    texts = [e for e in t.elements if e.type == "text"]
    assert {e.font for e in texts} == {"Malgun Gothic Bold"} and {e.size_pt for e in texts} == {6.7}
    labels = {e.content for e in texts if e.id.endswith("_label")}
    assert labels == {"품번", "품명", "색상", "치수", "판매가격"}
    assert t.element("name_value").max_lines == 2
    assert t.element("tear_line").dash
    assert t.element("outline").role == "cut" and t.element("hole").role == "cut"


def test_kyj_render_two_barcodes_and_reread(tmp_path):
    t = _kyj(substitute_font=not _has_malgun())
    dl = render_label(t, VALUES)
    errors = [i.message for i in dl.issues if i.level == "오류"]
    assert errors == []
    warns = [i.message for i in dl.issues if i.level == "경고"]
    assert sum("단축 바코드" in w for w in warns) == 2
    assert dl.barcode_values == ["8800428132503", "8800428132503"]
    checks = reread.check_structure(dl)
    assert len(checks) == 8 and all(c.result == reread.PASS for c in checks)
    assert reread.reread_displaylist(dl).result == reread.PASS
    pdf, svg = tmp_path / "t.pdf", tmp_path / "t.svg"
    vector.write_pdf(dl, pdf)
    vector.write_svg(dl, svg)
    exp = reread.expected_values(dl)
    assert reread.reread_pdf(pdf, exp).result == reread.PASS
    assert reread.reread_svg(svg, exp).result == reread.PASS
    # 바코드가 하나만 읽히면 실패해야 한다
    assert reread.reread_pdf(pdf, ["8800428132503"]).result == reread.FAIL
    eps = vector.to_eps(dl)
    assert "setdash" in eps and "setlinejoin" in eps
    s = svg.read_text(encoding="utf-8")
    assert "stroke-dasharray" in s and "stroke-miterlimit" in s


@pytest.mark.skipif(not _has_malgun(), reason="맑은 고딕(Windows 글꼴)이 없는 PC")
def test_kyj_real_font_layout():
    dl = render_label(load_builtin(KYJ), VALUES)
    assert [i.message for i in dl.issues if i.level == "오류"] == []
    # 참고 파일처럼 품명은 두 줄
    lay = dl.layouts["name_value"]
    assert len(lay.ink) == 2


def test_kyj_missing_font_blocks_output():
    if _has_malgun():
        pytest.skip("맑은 고딕이 있는 PC")
    dl = render_label(load_builtin(KYJ), VALUES)
    assert any("Malgun Gothic Bold" in m for m in dl.errors())


def test_text_stroke_and_vector_logo_stroke():
    t = _kyj(substitute_font=True)
    dl = render_label(t, VALUES)
    label = [it for it in dl.items if isinstance(it, PathItem) and it.element_id == "code_label"][0]
    assert label.stroke_width == pytest.approx(0.35 * 25.4 / 72)
    value = [it for it in dl.items if isinstance(it, PathItem) and it.element_id == "code_value"][0]
    assert value.stroke_width == 0
    logo = [it for it in dl.items if isinstance(it, PathItem) and it.element_id == "logo"]
    assert len(logo) == 17 and all(it.fill for it in logo)
    line = [it for it in dl.items if isinstance(it, ShapeItem) and it.element_id == "tear_line"][0]
    assert line.dash and line.role == "print"


def test_logo_asset_from_user_original():
    """로고는 사용자 원본 kim.ai(2026-12-17)의 채운 윤곽선 그대로."""
    from labelmaker.data.logo_import import extract_vector
    v = extract_vector(ROOT / "samples" / "logos" / "김영주스포츠 로고(kim).ai")
    saved = json.loads((ROOT / "labelmaker" / "templates" / "assets" / "logo_kimyoungjoo.json").read_text(encoding="utf-8"))
    assert v["width_mm"] == saved["width_mm"] and v["height_mm"] == saved["height_mm"]
    assert len(v["paths"]) == len(saved["paths"]) == 17
    e = load_builtin(KYJ).element("logo")
    assert e.w / e.h == pytest.approx(saved["width_mm"] / saved["height_mm"], rel=1e-3)


def test_reference_region_extract_with_stroke():
    """참고 AI에서 영역만 떼어 내기(채우기+선)."""
    from labelmaker.data.logo_import import extract_vector
    src = ROOT / "samples" / "reference" / "김영주스포츠 텍바코드 폰트 및 사이즈 참고.ai"
    H = 595.276
    v = extract_vector(src, (375, H - 200, 466, H - 170))
    assert len(v["paths"]) == 34 and sum("stroke_mm" in p for p in v["paths"]) == 17
    assert extract_vector(src) is None  # 전체 쪽(글자가 섞임)은 벡터로 꺼내지 않는다


def test_kyj_batch_generate(tmp_path):
    from labelmaker.data.products import Product
    p = Product(row_number=2, original=dict(VALUES))
    validate_products([p])
    recs = generate([p], {"tag": _kyj(substitute_font=not _has_malgun())}, tmp_path,
                    BatchOptions(formats=("pdf", "svg", "png"), png_dpi=600))
    assert recs[0].status == "출력 완료", recs[0].errors
    assert all(c.result != reread.FAIL for c in recs[0].checks)


# ------------------------------------------------------------ 상세상품명 사이즈

SAMPLE = ROOT / "samples" / "상품정보에어로나.xls"


def test_size_from_detail_name():
    sh = load_workbook(SAMPLE).sheet()
    hr = sh.guess_header_row()
    m = auto_detect(sh.rows[hr], sh.rows[hr + 1:], size_from_detail=True)
    m.header_row = hr
    src = m.fields["사이즈"]
    assert src.split_from == "상세상품명" and src.part == "size"
    assert src.column  # 사이즈 열은 비교용으로 남김
    ps = products_from_sheet(sh, m)
    validate_products(ps)
    assert ps[0].get("사이즈") == "S"
    assert not any(i.field == "사이즈" for p in ps for i in p.issues)
    # 사이즈 열과 다르면 '확인 필요'(출력은 막지 않음)
    p = ps[0]
    p.original["_사이즈열"] = "XL"
    validate_products([p])
    assert any(i.field == "사이즈" and i.level == CHECK for i in p.issues)
    # 기본(열에서 읽기)도 그대로
    m2 = auto_detect(sh.rows[hr], sh.rows[hr + 1:])
    assert m2.fields["사이즈"].split_from is None


def test_cli_tag_template_and_size_from(tmp_path, capsys):
    from labelmaker.cli import main
    rc = main(["check", str(SAMPLE), "--size-from", "detail"])
    assert rc == 0
    assert "분리(size" in capsys.readouterr().out


def test_width_pct_scales_advance_and_outline():
    from labelmaker.layout.fonts import scaled
    f = get_font("NanumBarunGothic Bold")
    s = scaled(f, 95)
    assert s.text_width_mm("판매가격", 6.7) == pytest.approx(f.text_width_mm("판매가격", 6.7) * 0.95)
    assert scaled(f, 100) is f
    t = Template.from_dict(load_builtin(KYJ).to_dict())
    assert all(e.width_pct == 95.0 for e in t.elements if e.type == "text")
    e = t.element("code_value")
    e.font, e.width_pct = "NanumBarunGothic Bold", 300
    dl = render_label(t, VALUES)
    assert any("장평" in m for m in dl.errors())


KYJ_XLS = ROOT / "samples" / "ProductExcel_필드노트.xls"


def _kyj_products(size_from_detail: bool):
    sh = load_workbook(KYJ_XLS).sheet()
    hr = sh.guess_header_row()
    m = auto_detect(sh.rows[hr], sh.rows[hr + 1:], size_from_detail=size_from_detail)
    m.header_row = hr
    ps = products_from_sheet(sh, m)
    validate_products(ps)
    return ps


def test_kyj_excel_size_default_column_95():
    """사용자 선택(2026-12-17): 기본은 사이즈코드 열 → 95. 상세상품명 방식이면 095 + 확인 필요."""
    ps = _kyj_products(False)
    assert len(ps) == 25
    assert sorted({p.get("사이즈") for p in ps}) == ["100", "105", "110", "115", "95"]
    p = ps[0]
    assert (p.get("브랜드"), p.get("상품명"), p.get("상품코드")) == ("김영주스포츠", "남성 필드노트 PK 카라 긴팔 티셔츠", "M8ST19")
    assert (p.get("한글색상"), p.get("영문색상")) == ("그린", "GREEN")
    d = _kyj_products(True)
    assert d[0].get("사이즈") == "095"
    assert any(i.field == "사이즈" and i.level == CHECK for i in d[0].issues)


def test_kyj_excel_all_tags_render():
    t = _kyj(substitute_font=not _has_malgun())
    for p in _kyj_products(False):
        v = p.values()
        v["판매가격"] = "59000"
        dl = render_label(t, v)
        assert dl.errors() == [], (p.row_number, dl.errors())
        assert dl.barcode_values == [p.barcode, p.barcode]
