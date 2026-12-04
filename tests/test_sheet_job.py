import pytest

from labelmaker.data.job import Job
from labelmaker.data.mapping import Mapping, FieldSource
from labelmaker.data.products import Product
from labelmaker.layout.engine import render_label
from labelmaker.layout.template import load_builtin
from labelmaker.output.batch import BatchOptions, generate, write_collections
from labelmaker.output.sheet import SheetError, SheetOptions, layout_sheet, size_key, sort_products

V = {"상품명": "투엘라 여성 반팔", "상품코드": "W8ST17", "한글색상": "블랙", "영문색상": "BLACK",
     "판매가격": "39000"}
CODES = ["8800428137669", "8800428137676", "8800428137683", "8800428137690"]


def _ps():
    return [Product(i + 2, dict(V, 사이즈=s, 바코드번호=c)) for i, (s, c) in enumerate(zip(["XL", "S", "L", "M"], CODES))]


def test_size_sort():
    assert [p.get("사이즈") for p in sort_products(_ps())] == ["S", "M", "L", "XL"]
    assert size_key("95") < size_key("100")


def test_sheet_keeps_original_size_and_repeats_quantity():
    t = load_builtin("기본_가로형_바코드스티커_80x40")
    ps = _ps()
    ps[0].set("출력수량", "3")
    items = []
    for p in sort_products(ps):
        items += [(p, render_label(t, p.values()))] * p.quantity
    lay = layout_sheet(items, SheetOptions())
    assert (lay.cols, lay.rows) == (2, 6)  # A4 210x297, 여백 10, 간격 3
    placed = [pl for page in lay.pages for pl in page]
    assert len(placed) == 6
    assert all(pl.dl.width_mm == 80 and pl.dl.height_mm == 40 for pl in placed)
    xs = sorted({round(pl.x, 3) for pl in placed})
    assert xs == [10.0, 93.0]


def test_sheet_refuses_to_shrink():
    t = load_builtin("기본_가로형_바코드스티커_80x40")
    dl = render_label(t, dict(V, 사이즈="S", 바코드번호=CODES[0]))
    with pytest.raises(SheetError):
        layout_sheet([(Product(2, {}), dl)], SheetOptions(paper="custom", custom_w=70, custom_h=50))


def test_collections_written(tmp_path):
    ps = _ps()
    templates = {"sticker": load_builtin("기본_가로형_바코드스티커_80x40"), "tag": load_builtin("기본_세로형_상품택")}
    recs = generate(ps, templates, tmp_path, BatchOptions(formats=("pdf",)))
    paths = write_collections(recs, templates, tmp_path)
    assert sorted(p.name for p in paths) == ["바코드스티커_전체모음_A4.pdf", "상품택_전체모음_A4.pdf"]


def test_job_roundtrip(tmp_path):
    ps = _ps()
    ps[1].set("판매가격", "45000")
    ps[2].selected = False
    m = Mapping(sheet="S", header_row=0, fields={"바코드번호": FieldSource(column="표준바코드번호")})
    j = Job(name="t", excel_path="x.xls", sheet="S", mapping=m, products=ps,
            active_templates={"sticker": "기본_가로형_바코드스티커_80x40"})
    f = j.save(tmp_path / "a.lmjob")
    j2 = Job.load(f)
    assert [p.values() for p in j2.products] == [p.values() for p in ps]
    assert j2.products[1].overrides == {"판매가격": "45000"}
    assert j2.products[2].selected is False
    assert j2.mapping.fields["바코드번호"].column == "표준바코드번호"
