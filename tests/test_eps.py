"""EPS 모드 A: 사용자 제공 EPS 샘플(cairo로 만든 4종 묶음 2개)로 판독·측정·매칭 검사."""
from pathlib import Path

import pytest

from labelmaker.data import eps_import
from labelmaker.data.excel_io import load_workbook
from labelmaker.data.mapping import auto_detect
from labelmaker.data.products import products_from_sheet, validate_products

ROOT = Path(__file__).resolve().parents[1] / "samples"
pytestmark = pytest.mark.skipif(eps_import.find_ghostscript() is None, reason="Ghostscript 없음(미검증)")
LIME = ["8800428137584", "8800428137591", "8800428137607", "8800428137614"]


@pytest.fixture(scope="module")
def scans():
    return eps_import.scan([ROOT / "eps"])


def test_reads_all_barcodes_and_measures(scans):
    by = {s.display_name: s for s in scans}
    h, v = by["W8ST17_가로라벨_4종.eps"], by["W8ST17_세로라벨_4종.eps"]
    assert [b.code for b in h.barcodes] == LIME and [b.code for b in v.barcodes] == LIME
    for b in h.barcodes:
        assert b.magnification == pytest.approx(1.0, abs=0.02)
        assert b.bar_height_mm == pytest.approx(22.85, abs=0.3)
        assert b.quiet_zone_ok and not b.problems
    for b in v.barcodes:
        assert b.magnification == pytest.approx(30.5 / 37.29, abs=0.02)
        assert not b.problems


def test_original_eps_untouched(scans):
    for s in scans:
        assert s.path.exists()
    before = {p: p.read_bytes() for p in (ROOT / "eps").glob("*.eps")}
    eps_import.scan([ROOT / "eps"])
    assert before == {p: p.read_bytes() for p in (ROOT / "eps").glob("*.eps")}


def test_match_by_number_only(scans):
    sh = load_workbook(ROOT / "상품정보에어로나.xls").sheet()
    m = auto_detect(sh.rows[0], sh.rows[1:])
    ps = products_from_sheet(sh, m)
    res = eps_import.match(ps, scans)
    validate_products(ps)  # EPS 결과가 지워지지 않아야 함
    assert res.matched == 4 and len(res.products_without_eps) == 16 and not res.unmatched_codes
    lime = [p for p in ps if p.barcode in LIME]
    assert all("가로라벨" in p.eps_file and "세로라벨" in p.eps_file for p in lime)
    assert all(any("EPS 바코드가 없습니다" in i.message for i in p.issues) for p in ps if p.barcode not in LIME)


def test_eps_not_in_excel_reported(scans):
    from labelmaker.data.products import Product
    ps = [Product(2, {"바코드번호": "8800428137546"})]
    res = eps_import.match(ps, scans)
    assert {c for c, _ in res.unmatched_codes} == set(LIME)


def test_zip_input(tmp_path):
    import zipfile
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(ROOT / "eps" / "W8ST17_가로라벨_4종.eps", "sub/가로.eps")
    sc = eps_import.scan([z])
    assert [b.code for b in sc[0].barcodes] == LIME
