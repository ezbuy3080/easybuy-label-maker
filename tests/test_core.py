import random
from pathlib import Path

import numpy as np
import pytest

from labelmaker.barcode import ean13
from labelmaker.data.excel_io import load_workbook
from labelmaker.data.mapping import Mapping, auto_detect, split_detail_name
from labelmaker.data.products import (CHECK, ERROR, OK, Product, format_price, products_from_sheet,
                                      validate_products)

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "상품정보에어로나.xls"


# ------------------------------------------------------------ EAN-13

@pytest.mark.parametrize("code", ["8800428136648", "8800409591084", "8801234560016", "8800428137546", "0000000000000"])
def test_valid_numbers(code):
    assert ean13.validate(code) == []


def test_bad_check_digit_is_not_corrected():
    errs = ean13.validate("8800428136649")
    assert errs and "체크디지트" in errs[0]
    with pytest.raises(ean13.BarcodeError):
        ean13.encode_modules("8800428136649")


@pytest.mark.parametrize("code,word", [("880042813664", "13자리"), ("88004281366481", "13자리"),
                                       ("88004281366A8", "숫자"), ("", "비어"), (" 8800428136648", "공백")])
def test_format_errors(code, word):
    assert any(word in e for e in ean13.validate(code))


def test_encoding_matches_zxing_reference_for_every_first_digit():
    zxingcpp = pytest.importorskip("zxingcpp")
    rnd = random.Random(1)
    for first in "0123456789":
        for _ in range(20):
            c = first + "".join(rnd.choice("0123456789") for _ in range(11))
            c += str(ean13.compute_check_digit(c))
            ref = zxingcpp.create_barcode(c, zxingcpp.BarcodeFormat.EAN13)
            row = np.asarray(zxingcpp.write_barcode_to_image(ref, scale=1, add_quiet_zones=False, add_hrt=False))[0]
            assert "".join("1" if v < 128 else "0" for v in row) == ean13.encode_modules(c)
            assert ean13.decode_modules(ean13.encode_modules(c)) == c


def test_geometry_standard_100():
    g = ean13.build_geometry("8800428136648")
    assert g.width_mm == pytest.approx(37.29)
    assert g.x_dim_mm == pytest.approx(0.330)
    assert g.bar_height_mm == pytest.approx(22.85)
    assert g.left_qz_mm == pytest.approx(11 * 0.330)
    assert g.right_qz_mm == pytest.approx(7 * 0.330)
    assert g.guard_height_mm > g.bar_height_mm
    assert len(g.digits) == 14 and g.digits[-1].char == ">"
    # 막대 총 모듈 수 = 95 중 '1' 개수
    assert sum(round(b.width_mm / g.x_dim_mm) for b in g.bars) == ean13.encode_modules("8800428136648").count("1")


def test_geometry_tag_30_5mm():
    g = ean13.build_geometry("8800409591084", 30.5)
    assert g.magnification == pytest.approx(30.5 / 37.29)
    assert g.magnification >= 0.80
    assert g.x_dim_mm == pytest.approx(0.330 * 30.5 / 37.29)
    assert g.bar_height_mm == pytest.approx(22.85 * 30.5 / 37.29)  # 비율 고정


@pytest.mark.parametrize("w,ok", [(29.83, True), (29.8, False), (74.58, True), (74.7, False)])
def test_size_limits(w, ok):
    assert (ean13.check_size(w) == []) == ok


# ------------------------------------------------------------ 엑셀

def _sample_products():
    wb = load_workbook(SAMPLE)
    sh = wb.sheet()
    hr = sh.guess_header_row()
    m = auto_detect(sh.rows[hr], sh.rows[hr + 1:])
    m.header_row = hr
    return sh, m, products_from_sheet(sh, m)


def test_sample_excel_structure():
    sh, m, ps = _sample_products()
    assert sh.name == "Sheet이름" and m.header_row == 0
    assert len(ps) == 20
    assert m.fields["바코드번호"].column == "표준바코드번호"
    assert m.fields["영문색상"].after_delimiter == "||"
    assert m.fields["상품명"].split_from == "상세상품명"
    p = ps[0]
    assert p.row_number == 2
    assert p.get("바코드번호") == "8800428137546"
    # 엑셀 브랜드명 열(투엘라)과 같은 앞 글자는 브랜드 칸으로: 스티커는 '브랜드 상품명', 상품택은 상품명만
    assert (p.get("브랜드"), p.get("상품명")) == ("투엘라", "여성 에어로나 메쉬 라운드 반팔 티셔츠")
    assert p.get("상품코드") == "W8ST17"
    assert p.get("한글색상") == "네이비" and p.get("영문색상") == "NAVY" and p.get("사이즈") == "S"
    validate_products(ps)
    assert all(not any(i.level == ERROR for i in p.issues) for p in ps)
    assert all(any(i.field == "판매가격" for i in p.issues) for p in ps)  # 가격 열 없음


def test_mapping_roundtrip(tmp_path):
    _, m, _ = _sample_products()
    f = tmp_path / "map.json"
    m.save(f)
    m2 = Mapping.load(f)
    assert m2.fields["영문색상"].after_delimiter == "||" and m2.header_row == m.header_row


def test_split_detail_name():
    assert split_detail_name("투엘라 여성 에어로나 메쉬 라운드 반팔 티셔츠(W8ST17) 네온라임 XL") == {
        "name": "투엘라 여성 에어로나 메쉬 라운드 반팔 티셔츠", "code": "W8ST17", "color": "네온라임", "size": "XL"}
    assert split_detail_name("품번 없는 상품명 블랙 M") is None


def test_unparsable_detail_name_is_flagged_not_guessed(tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text("표준바코드번호,상세상품명,색상코드,사이즈코드\n8800428137546,이상한 형식 상품,영문색상코드||NAVY,여성상의||S\n",
                   encoding="utf-8")
    sh = load_workbook(csv).sheet()
    m = auto_detect(sh.rows[0], sh.rows[1:])
    ps = products_from_sheet(sh, m)
    validate_products(ps)
    assert ps[0].get("상품명") == "" and ps[0].status == CHECK


def test_csv_keeps_leading_zero(tmp_path):
    csv = tmp_path / "b.csv"
    csv.write_text("바코드번호,상품명\n0012345678905,테스트\n", encoding="cp949")
    sh = load_workbook(csv).sheet()
    assert sh.rows[1][0] == "0012345678905"


# ------------------------------------------------------------ 검증

def _p(row, code, opt=("A1", "블랙", "BLACK", "M"), price="10000"):
    return Product(row, {"상품명": "상품", "상품코드": opt[0], "한글색상": opt[1], "영문색상": opt[2],
                         "사이즈": opt[3], "판매가격": price, "바코드번호": code})


def test_duplicate_and_conflicts():
    ps = [_p(2, "8800428137546"), _p(3, "8800428137546", ("A1", "블랙", "BLACK", "L")), _p(4, "8800428137553")]
    validate_products(ps)
    assert ps[0].status == ERROR and ps[1].status == ERROR
    assert any("서로 다른 옵션에 같은 바코드" in i.message for i in ps[0].issues)
    assert any("같은 옵션" in i.message for i in ps[2].issues)  # 4행은 2행과 같은 옵션, 다른 바코드


def test_check_digit_error_row():
    ps = [_p(2, "8800428137547")]
    validate_products(ps)
    assert ps[0].status == ERROR
    assert ps[0].barcode == "8800428137547"  # 자동 보정하지 않음


def test_user_override_and_revert():
    p = _p(2, "8800428137546", price="")
    validate_products([p])
    assert p.status == CHECK
    p.set("판매가격", "39000")
    validate_products([p])
    assert p.status == OK and p.overrides == {"판매가격": "39000"}
    p.set("판매가격", "")
    assert p.overrides == {}


@pytest.mark.parametrize("raw,out", [("119000", "119,000"), ("119,000", "119,000"), ("119,000원", "119,000"), ("₩ 5000", "5,000")])
def test_price_format(raw, out):
    assert format_price(raw) == out


def test_english_color_auto():
    from labelmaker.data.colors import apply_english, to_english
    assert to_english("웜그레이") == "WARM GRAY"
    assert to_english("네온라임") == "NEON LIME"
    assert to_english("다크 네이비") == "DARK NAVY"
    assert to_english("블랙") == "BLACK"
    assert to_english("알수없는색") is None  # 추측하지 않음
    assert to_english("글로시블랙", {"글로시블랙": "G/BLACK"}) == "G/BLACK"  # 사용자 사전 우선
    from labelmaker.data.products import Product
    ps = [Product(2, {"한글색상": "웜그레이", "영문색상": "WARM GREY"}), Product(3, {"한글색상": "새색", "영문색상": "NEW"}),
          Product(4, {"한글색상": "블랙", "영문색상": "BLACK"})]
    n, unknown = apply_english(ps)
    assert n == 1 and unknown == ["새색"]
    assert ps[0].get("영문색상") == "WARM GRAY" and ps[0].original["영문색상"] == "WARM GREY"  # 원본 보존
    assert ps[1].get("영문색상") == "NEW"  # 사전에 없으면 그대로
