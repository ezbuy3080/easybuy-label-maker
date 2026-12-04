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
    lay = layout_sheet(items, SheetOptions(paper="A4"))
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
    assert sorted(p.name for p in paths) == ["바코드스티커_전체모음_실제크기.pdf", "상품택_전체모음_실제크기.pdf"]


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


def _color_items(colors=("블랙", "화이트"), sizes=("S", "M", "L")):
    t = load_builtin("기본_가로형_바코드스티커_80x40")
    ps, i = [], 0
    from labelmaker.barcode import ean13
    for col in colors:
        for s in sizes:
            c12 = f"880042813{7000 + i:03d}"[:12]
            code = c12 + str(ean13.compute_check_digit(c12))
            ps.append(Product(i + 2, dict(V, 한글색상=col, 영문색상=col, 사이즈=s, 바코드번호=code)))
            i += 1
    return [(p, render_label(t, p.values())) for p in sort_products(ps)]


def test_color_break_row():
    lay = layout_sheet(_color_items(), SheetOptions(paper="A4", color_break="row"))
    rows = {}
    for pl in lay.pages[0]:
        rows.setdefault(round(pl.y, 3), set()).add(None)
    ys = [round(pl.y, 3) for pl in lay.pages[0]]
    # 2열: 블랙 S,M / 블랙 L / 화이트 S,M / 화이트 L → 4줄
    assert len(set(ys)) == 4 and len(lay.pages) == 1


def test_color_break_page():
    lay = layout_sheet(_color_items(), SheetOptions(paper="A4", color_break="page"))
    assert len(lay.pages) == 2 and all(len(p) == 3 for p in lay.pages)


def test_no_color_break():
    lay = layout_sheet(_color_items(), SheetOptions(paper="A4", color_break="none"))
    assert len(lay.pages) == 1 and len({round(pl.y, 3) for pl in lay.pages[0]}) == 3


def test_replace_text_removes_brand_and_keeps_original():
    from labelmaker.data.products import Product, replace_text
    ps = [Product(2, {"상품명": "투엘라 여성 에어로나 반팔 티셔츠", "바코드번호": "8800428137614"}),
          Product(3, {"상품명": "여성 반바지", "바코드번호": "8800428137607"})]
    assert replace_text(ps, "상품명", "투엘라", "") == 1
    assert ps[0].get("상품명") == "여성 에어로나 반팔 티셔츠"
    assert ps[0].original["상품명"].startswith("투엘라")  # 원본 보존
    assert replace_text(ps, "상품명", "여성 ", "투엘라 여성 ") == 2
    assert ps[0].get("상품명") == "투엘라 여성 에어로나 반팔 티셔츠" and "상품명" not in ps[0].overrides  # 원래대로
    import pytest
    with pytest.raises(ValueError):
        replace_text(ps, "바코드번호", "8", "9")


def test_collection_all_formats_and_reread(tmp_path):
    from labelmaker.output.sheet import layout_sheet, page_displaylist, verify_page
    from labelmaker.verify import reread
    ps = _ps()
    templates = {"sticker": load_builtin("기본_가로형_바코드스티커_80x40")}
    recs = generate(ps, templates, tmp_path, BatchOptions(formats=("pdf",)))
    opts = SheetOptions(paper="A4", formats=("pdf", "eps", "svg", "png"), png_dpi=300)
    paths = write_collections(recs, templates, tmp_path, opts)
    assert sorted(p.suffix for p in paths) == [".eps", ".pdf", ".png", ".svg"]
    png = [p for p in paths if p.suffix == ".png"][0]
    from PIL import Image
    w, h = Image.open(png).size
    assert (round(w / 300 * 25.4), round(h / 300 * 25.4)) == (210, 297)  # 원래 용지 크기
    import numpy as np
    found = reread._zxing_read(np.asarray(Image.open(png).convert("L")))
    assert sorted(found) == sorted(p.barcode for p in ps if p.status == "정상" for _ in range(p.quantity))
    svg = [p for p in paths if p.suffix == ".svg"][0].read_text(encoding="utf-8")
    assert 'width="210mm" height="297mm"' in svg


def test_collection_multi_page_files_numbered(tmp_path):
    ps = _ps()
    for p in ps:
        p.set("출력수량", "12")
    templates = {"sticker": load_builtin("기본_가로형_바코드스티커_80x40")}
    recs = generate(ps, templates, tmp_path, BatchOptions(formats=("pdf",)))
    paths = write_collections(recs, templates, tmp_path, SheetOptions(paper="A4", formats=("svg",)))
    names = sorted(p.name for p in paths)
    assert len(names) > 1 and names[0].endswith("_1쪽.svg")


def test_fit_long_row_many_quantities_all_formats(tmp_path):
    """실제 크기: 수량이 많아 한 줄이 수 미터가 되어도 줄을 넘기지 않고, 저장·재판독이 된다."""
    ps = _ps()
    for p in ps:
        p.set("출력수량", "12")
    templates = {"sticker": load_builtin("기본_가로형_바코드스티커_80x40")}
    recs = generate(ps, templates, tmp_path, BatchOptions(formats=("pdf",)))
    paths = write_collections(recs, templates, tmp_path, SheetOptions(formats=("pdf", "svg", "png"), png_dpi=300))
    assert sorted(p.suffix for p in paths) == [".pdf", ".png", ".svg"]
    assert all("_1쪽" not in p.name for p in paths)  # 한 쪽


def test_fit_layout_one_row_per_color_any_number_of_sizes(tmp_path):
    """실제 크기 배치: 색상마다 한 줄, 사이즈가 많아도 줄을 넘기지 않고 옆으로 이어서 나열. 용지 크기는 내용에 맞춤."""
    from labelmaker.barcode.ean13 import compute_check_digit
    sizes = ["85", "90", "95", "100", "105", "110", "115", "120"]
    ps, n = [], 100
    for ko, en in (("네이비", "NAVY"), ("블랙", "BLACK")):
        for sz in sizes:
            body = f"880042813{n:03d}"
            ps.append(Product(len(ps) + 2, dict(V, 한글색상=ko, 영문색상=en, 사이즈=sz, 바코드번호=body + str(compute_check_digit(body)))))
            n += 1
    import random
    random.Random(1).shuffle(ps)  # 엑셀 순서가 섞여 있어도 색상·사이즈 순으로 정렬
    t = load_builtin("기본_세로형_상품택")
    recs = generate(ps, {"tag": t}, tmp_path, BatchOptions(formats=("pdf",)))
    opts = SheetOptions(paper="FIT", formats=("pdf", "png"), png_dpi=300)
    from labelmaker.output.sheet import layout_sheet, sort_products
    items = [(p, render_label(t, p.values())) for p in sort_products(ps)]
    lay = layout_sheet(items, opts)
    assert (lay.rows, lay.cols, len(lay.pages)) == (2, 8, 1)
    assert lay.page_w == pytest.approx(10 + 10 + 8 * 35 + 7 * 3)
    assert lay.page_h == pytest.approx(10 + 10 + 2 * 70 + 3)
    row0 = [pl for pl in lay.pages[0] if pl.y == lay.pages[0][0].y]
    assert len(row0) == 8 and len({id(pl.dl) for pl in row0}) == 8
    paths = write_collections(recs, {"tag": t}, tmp_path, opts)
    assert sorted(p.name for p in paths) == ["상품택_전체모음_실제크기.pdf", "상품택_전체모음_실제크기.png"]
    import pypdfium2 as pdfium
    w, h = pdfium.PdfDocument(str(paths[0]))[0].get_size()
    assert (round(w / 72 * 25.4), round(h / 72 * 25.4)) == (321, 163)


def test_default_collection_is_fit_one_row_per_color():
    assert SheetOptions().paper == "FIT"
    items = _color_items()
    lay = layout_sheet(items, SheetOptions())
    assert len(lay.pages) == 1
    rows = {}
    for pl in lay.pages[0]:
        rows.setdefault(round(pl.y, 3), set()).add(pl.dl.barcode_value[:12] and next(p.get("한글색상") for p, d in items if d is pl.dl))
    assert all(len(v) == 1 for v in rows.values())
