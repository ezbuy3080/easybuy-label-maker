import copy

import pytest

from labelmaker.data.products import Product, validate_products
from labelmaker.layout.engine import render_label
from labelmaker.layout.fonts import PT_TO_MM, get_font
from labelmaker.layout.template import Template, TemplateStore, TemplateStoreError, load_builtin
from labelmaker.output.batch import BatchOptions, file_stem, generate, unique_path, write_report
from labelmaker.verify import reread

STICKER, TAG = "기본_가로형_바코드스티커_80x40", "기본_세로형_상품택"
SAMPLE_VALUES = {"상품명": "투엘라 여성 에어로나 메쉬 라운드 반팔 티셔츠", "상품코드": "W8ST17", "한글색상": "네온라임",
                 "영문색상": "LIME", "사이즈": "XL", "판매가격": "39000", "바코드번호": "8800428137614"}
DESIGN_STICKER = {"상품명": "여성 엘로아 소로나 반바지", "상품코드": "W8SS02", "한글색상": "웜그레이",
                  "영문색상": "WARM GRAY", "사이즈": "S", "바코드번호": "8800428136648"}
DESIGN_TAG = {"상품명": "남성 윈터하이브 폴라플리스 반집업 티셔츠", "상품코드": "M6WT03", "한글색상": "블랙",
              "영문색상": "BLACK", "사이즈": "95", "판매가격": "119000", "바코드번호": "8800409591084"}


def test_builtin_template_specs():
    st, tg = load_builtin(STICKER), load_builtin(TAG)
    assert (st.width_mm, st.height_mm) == (80, 40)
    assert (tg.width_mm, tg.height_mm) == (35, 70)  # 사용자 확인 2026-12-04
    sizes = {e.id: e.size_pt for e in st.elements if e.type == "text"}
    assert sizes == {"name": 12, "code": 9, "color_ko": 21, "color_en": 11, "size": 25.5}
    assert st.element("barcode").width_mm == pytest.approx(37.29)
    assert st.element("barcode").digit_size_pt == 7.7
    tsz = {e.id: e.size_pt for e in tg.elements if e.type == "text"}
    assert tsz["size"] == 27 and all(v == 8 for k, v in tsz.items() if k != "size")
    assert tg.element("barcode").width_mm == pytest.approx(30.5)
    assert all(e.font == "NanumBarunGothic Bold" for e in st.elements + tg.elements if e.type == "text")


@pytest.mark.parametrize("tname,values", [(STICKER, SAMPLE_VALUES), (STICKER, DESIGN_STICKER), (TAG, SAMPLE_VALUES)])
def test_default_templates_render_and_reread(tname, values):
    dl = render_label(load_builtin(tname), values)
    assert dl.ok, dl.errors()
    assert all(c.result == reread.PASS for c in reread.check_structure(dl))
    assert reread.reread_displaylist(dl, 600).result == reread.PASS


def test_font_size_is_exact():
    """지정 pt가 그대로 쓰였는지: 'S' 글리프 높이 = 글꼴 단위 높이 × pt 환산."""
    dl = render_label(load_builtin(STICKER), DESIGN_STICKER)
    f = get_font("NanumBarunGothic Bold")
    lay = dl.layouts["size"]
    assert lay.size_pt_used == 25.5
    g = f.tt["glyf"][f.glyph_name("S")]
    expect_h = (g.yMax - g.yMin) * 25.5 * PT_TO_MM / f.upm
    assert lay.ink[0].h == pytest.approx(expect_h, rel=0.02)


def test_overflow_blocks_instead_of_shrinking():
    v = dict(SAMPLE_VALUES, 상품명="투엘라 여성 에어로나 메쉬 라운드 반팔 티셔츠 아주 긴 이름 추가 테스트")
    dl = render_label(load_builtin(STICKER), v)
    assert not dl.ok
    assert any("넘침" in e or "초과" in e for e in dl.errors())
    assert dl.layouts["name"].size_pt_used == 12


def test_auto_shrink_only_when_enabled():
    t = load_builtin(STICKER)
    t.element("name").auto_shrink = True
    t.element("name").min_size_pt = 9
    v = dict(SAMPLE_VALUES, 상품명="투엘라 여성 에어로나 메쉬 라운드 반팔 티셔츠 추가")
    dl = render_label(t, v)
    assert dl.ok, dl.errors()
    assert dl.layouts["name"].size_pt_used < 12
    assert any("자동 축소" in i.message for i in dl.issues)


def test_missing_field_blocks():
    v = dict(SAMPLE_VALUES, 판매가격="")
    dl = render_label(load_builtin(TAG), v)
    assert not dl.ok and any("판매가격" in e for e in dl.errors())
    assert render_label(load_builtin(STICKER), v).ok  # 스티커는 가격 불필요


def test_missing_font_is_not_substituted():
    t = load_builtin(STICKER)
    t.element("name").font = "없는글꼴 Bold"
    dl = render_label(t, SAMPLE_VALUES)
    assert not dl.ok and any("글꼴" in e for e in dl.errors())


def test_overlap_with_barcode_detected():
    t = load_builtin(STICKER)
    t.element("barcode").x = 20  # 한글색상 위로 이동
    dl = render_label(t, SAMPLE_VALUES)
    assert any("겹칩니다" in e for e in dl.errors())


def test_too_small_barcode_rejected():
    t = load_builtin(TAG)
    t.element("barcode").width_mm = 29.0
    dl = render_label(t, SAMPLE_VALUES)
    assert any("최소 규격" in e for e in dl.errors())


def test_bad_barcode_blocks_output():
    dl = render_label(load_builtin(STICKER), dict(SAMPLE_VALUES, 바코드번호="8800428137615"))
    assert not dl.ok and dl.barcode_geometry is None


def test_template_json_roundtrip():
    t = load_builtin(TAG)
    t2 = Template.from_json(t.to_json())
    assert t2.to_dict() == t.to_dict()


def test_template_store_protects_builtin(tmp_path):
    s = TemplateStore(tmp_path)
    t = s.load(STICKER)
    with pytest.raises(TemplateStoreError):
        s.save(t, overwrite=True)
    with pytest.raises(TemplateStoreError):
        s.delete(STICKER)
    c = t.clone("내_스티커")
    c.element("name").size_pt = 11
    s.save(c)
    assert "내_스티커" in s.names()
    with pytest.raises(TemplateStoreError):
        s.save(copy.deepcopy(c))  # 같은 이름 임의 덮어쓰기 금지
    s.save(c, overwrite=True)
    assert s.load("내_스티커").version == 2
    assert list((tmp_path / "_backup").glob("내_스티커_*.json"))
    assert s.load(STICKER).element("name").size_pt == 12  # 기본은 그대로


def test_unique_path_never_overwrites(tmp_path):
    f = tmp_path / "a.pdf"
    f.write_text("x")
    assert unique_path(f).name == "a_2.pdf"


def test_batch_generates_and_blocks(tmp_path):
    good = Product(2, dict(SAMPLE_VALUES))
    bad = Product(3, dict(SAMPLE_VALUES, 바코드번호="8800428137615", 사이즈="M"))
    noprice = Product(4, dict(SAMPLE_VALUES, 판매가격="", 바코드번호="8800428137607", 사이즈="L"))
    ps = [good, bad, noprice]
    validate_products(ps)
    recs = generate(ps, {"sticker": load_builtin(STICKER), "tag": load_builtin(TAG)}, tmp_path, BatchOptions())
    st = {(r.product.row_number, r.kind): r for r in recs}
    assert st[(2, "sticker")].status == "출력 완료" and st[(2, "tag")].status == "출력 완료"
    assert st[(3, "sticker")].status == "출력 차단" and not st[(3, "sticker")].files
    assert st[(4, "sticker")].status == "출력 완료" and st[(4, "tag")].status == "출력 차단"
    files = st[(2, "sticker")].files
    assert {f.suffix for f in files} == {".eps", ".pdf", ".svg", ".png"}
    assert files[0].parent.parent.parent.name == "바코드스티커"
    assert file_stem(good) == "W8ST17_투엘라여성에어로나메쉬라운드반팔티셔츠_LIME_XL_8800428137614"
    checks = {c.name: c.result for c in st[(2, "sticker")].checks}
    for k in ("재판독(PDF 파일)", "재판독(SVG 파일)", "재판독(PNG 파일)"):
        assert checks[k] == reread.PASS
    assert checks["재판독(EPS 파일)"] in (reread.PASS, reread.UNVERIFIED)  # Ghostscript 없으면 미검증
    rep = write_report(ps, recs, tmp_path / "r.xlsx")
    assert rep.exists()


def test_auto_tighten_keeps_size():
    t = load_builtin(TAG)
    e = t.element("name_value")
    e.max_lines, e.h = 2, 7.8
    e.auto_tighten, e.min_letter_spacing_pt = True, -0.4
    v = dict(SAMPLE_VALUES, 상품명="투엘라 여성 에어로나 메쉬 반팔")
    dl = render_label(t, v)
    lay = dl.layouts["name_value"]
    assert lay.size_pt_used == 8  # 크기는 그대로
    # 기본 자간으로는 2줄에 안 들어가지만 자간 조정 후 들어가면 통과, 아니면 차단(축소 없음)
    assert dl.ok or any("넘침" in x for x in dl.errors())
    e.auto_shrink, e.min_size_pt = False, 6.5
    dl2 = render_label(t, SAMPLE_VALUES)
    assert not dl2.ok and dl2.layouts["name_value"].size_pt_used == 8


def test_tighten_then_shrink_order():
    t = load_builtin(TAG)
    e = t.element("name_value")
    e.max_lines, e.h = 2, 7.8
    e.auto_tighten, e.min_letter_spacing_pt = True, -0.3
    e.auto_shrink, e.min_size_pt = True, 6.5
    dl = render_label(t, SAMPLE_VALUES)
    lay = dl.layouts["name_value"]
    assert dl.ok, dl.errors()
    assert lay.letter_spacing_used == -0.3 and lay.size_pt_used == 6.75


def test_tag_default_two_lines_tighten_then_shrink():
    """사용자 결정(2026-12-04): 상품택 상품명 2줄 우선. 자간 -0.3pt까지 먼저, 그다음 6.5pt까지 축소, 그래도 넘치면 차단."""
    dl = render_label(load_builtin(TAG), SAMPLE_VALUES)
    lay = dl.layouts["name_value"]
    assert dl.ok and lay.letter_spacing_used == -0.3 and lay.size_pt_used == 6.75
    blocked = render_label(load_builtin(TAG), DESIGN_TAG)  # 6.5pt로도 2줄 불가
    assert not blocked.ok and any("넘침" in e for e in blocked.errors())
    short = render_label(load_builtin(TAG), dict(SAMPLE_VALUES, 상품명="투엘라 여성 반팔 티셔츠"))
    assert short.ok and short.layouts["name_value"].size_pt_used == 8  # 들어가면 그대로 8pt


ARCH = "예시_아치형_상품택_EZBUY_40x120"
ARCH_VALUES = dict(DESIGN_TAG, 상품명="여성 글로우웜 후드 반팔 패딩 자켓", 상품코드="W7WJ02", 한글색상="글로시블랙",
                   영문색상="G/BLACK", 사이즈="30", 판매가격="198000")


def test_shape_element_roundtrip_and_ops():
    from labelmaker.layout.engine import shape_ops
    from labelmaker.layout.template import ShapeElement
    t = load_builtin(ARCH)
    assert Template.from_json(t.to_json()).to_dict() == t.to_dict()
    arch = t.element("outline")
    assert isinstance(arch, ShapeElement) and arch.role == "cut"
    ops = shape_ops(arch)
    xs = [v for op in ops if op[0] != "Z" for v in op[1::2]]
    ys = [v for op in ops if op[0] != "Z" for v in op[2::2]]
    assert min(xs) == pytest.approx(0) and max(xs) == pytest.approx(40)
    assert min(ys) == pytest.approx(0) and max(ys) == pytest.approx(120)
    # 반원 꼭대기: 맨 위 점은 가운데(20, 0)
    assert any(op[0] in "ML" and op[1] == pytest.approx(20) and op[2] == pytest.approx(0) for op in ops)


def test_arch_template_renders_and_rereads(tmp_path):
    from labelmaker.render.vector import to_eps, to_svg, write_pdf
    dl = render_label(load_builtin(ARCH), ARCH_VALUES)
    assert dl.ok, dl.errors()
    assert reread.reread_displaylist(dl, 600).result == reread.PASS  # 재단선은 PNG/판독 이미지에 안 들어감
    svg = to_svg(dl)
    assert 'id="CutContour"' in svg
    eps = to_eps(dl)
    assert "/Separation /CutContour" in eps
    write_pdf(dl, tmp_path / "a.pdf")
    assert b"CutContour" in (tmp_path / "a.pdf").read_bytes()


def test_filled_shape_over_barcode_is_blocked():
    from labelmaker.layout.template import ShapeElement
    t = load_builtin(TAG)
    b = t.element("barcode")
    t.elements.append(ShapeElement("box", "rect", b.x + 2, b.y + 2, 5, 5, fill="#FF0000", name="빨간 상자"))
    dl = render_label(t, SAMPLE_VALUES)
    assert any("겹칩니다" in e for e in dl.errors())
    # 선만 있는 도형(외곽선)은 겹침 검사에서 제외, 라벨 밖이면 오류
    t2 = load_builtin(TAG)
    t2.elements.append(ShapeElement("frame", "rounded", 0.5, 0.5, 34, 69, radius=2, name="테두리"))
    assert render_label(t2, SAMPLE_VALUES).ok
    t2.element("frame").w = 40
    assert any("라벨 밖" in e for e in render_label(t2, SAMPLE_VALUES).errors())


def test_guide_shape_not_in_files():
    from labelmaker.layout.template import ShapeElement
    from labelmaker.render.vector import to_svg
    t = load_builtin(TAG)
    t.elements.append(ShapeElement("g", "rect", 2, 2, 5, 5, role="guide", name="안내선"))
    dl = render_label(t, SAMPLE_VALUES)
    assert dl.ok
    assert to_svg(dl).count("<path") == to_svg(render_label(load_builtin(TAG), SAMPLE_VALUES)).count("<path")


def test_logo_image_in_all_formats(tmp_path):
    """로고를 이미지로 바꾼 템플릿: PDF·SVG·EPS·PNG 모두 로고가 들어가고 바코드 재판독은 그대로 통과."""
    from PIL import Image as PImage
    from labelmaker.layout.template import ImageElement
    from labelmaker.render.vector import to_eps, to_svg
    logo = tmp_path / "logo.png"
    im = PImage.new("RGBA", (200, 40), (255, 255, 255, 0))
    im.paste((255, 0, 0, 255), (10, 10, 190, 30))
    im.save(logo)
    t = load_builtin(ARCH)
    old = t.element("logo")
    t.elements[[e.id for e in t.elements].index("logo")] = ImageElement("logo", str(logo), old.x, old.y, old.w, old.h, name="로고")
    dl = render_label(t, ARCH_VALUES)
    assert dl.ok, dl.errors()
    assert "data:image/png;base64" in to_svg(dl)
    eps = tmp_path / "a.eps"
    eps.write_text(to_eps(dl), encoding="latin-1")
    assert "/ASCII85Decode filter /FlateDecode filter" in eps.read_text(encoding="latin-1")
    res = generate([Product(2, dict(ARCH_VALUES))], {"tag": t}, tmp_path / "o", BatchOptions())
    assert res[0].status == "출력 완료", res[0].errors
    checks = {c.name: c.result for c in res[0].checks}
    assert checks["재판독(EPS 파일)"] in (reread.PASS, reread.UNVERIFIED)
    import shutil, subprocess
    if shutil.which("gs"):  # EPS 안 로고(빨간색)가 실제로 그려지는지
        png = tmp_path / "e.png"
        subprocess.run(["gs", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop", "-sDEVICE=png16m", "-r150",
                        f"-sOutputFile={png}", str(eps)], check=True, capture_output=True)
        import numpy as np
        a = np.asarray(PImage.open(png).convert("RGB")).astype(int)
        assert ((a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] < 60)).any()


LOGOS = __import__("pathlib").Path(__file__).resolve().parents[1] / "samples" / "logos"


def test_import_logo_from_ai_and_vector_pdf(tmp_path):
    from PIL import Image as PImage
    from labelmaker.data.logo_import import LogoError, import_logo
    src = LOGOS / "이지바이_실사이즈보다 큼.ai"
    before = src.read_bytes()
    info = import_logo(src, tmp_path / "e.png", dpi=600)
    assert not info.is_vector and info.raster_px == (294, 118)  # 사용자 AI 안의 로고는 이미지
    im = PImage.open(info.png)
    assert im.mode == "RGBA" and im.getextrema()[3][0] == 0  # 투명 배경
    assert src.read_bytes() == before  # 원본 보존
    # 사용자 벡터 AI(행택 로고): 윤곽선 추출, PDF 렌더와 픽셀 비교
    vinfo = import_logo(LOGOS / "투엘라 행택 로고.ai", tmp_path / "t.png", dpi=150)
    assert vinfo.is_vector and vinfo.vector and vinfo.vector.exists()
    from labelmaker.data.logo_import import load_vector_logo
    from labelmaker.layout.engine import DisplayList, layout_image
    from labelmaker.layout.template import ImageElement
    from labelmaker.render.qt_render import image_to_numpy_gray, render_image
    import numpy as np
    v = load_vector_logo(vinfo.vector)
    dl = DisplayList(v["width_mm"], v["height_mm"], "#FFFFFF")
    layout_image(ImageElement("l", str(vinfo.vector), 0, 0, v["width_mm"], v["height_mm"]), dl)
    ours = image_to_numpy_gray(render_image(dl, 150)).astype(int)
    ref = PImage.alpha_composite(PImage.new("RGBA", PImage.open(vinfo.png).size, "white"), PImage.open(vinfo.png)).convert("L")
    ref = np.asarray(ref.resize((ours.shape[1], ours.shape[0]))).astype(int)
    assert (np.abs(ours - ref) > 128).mean() < 0.01
    # 벡터 PDF 로고는 벡터로 인식
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "v.pdf"), pagesize=(200, 100))
    c.rect(50, 30, 100, 40, fill=1, stroke=0)
    c.save()
    v = import_logo(tmp_path / "v.pdf", tmp_path / "v.png", dpi=300)
    assert v.is_vector and abs(v.width_mm - 100 / 72 * 25.4) < 0.5
    with pytest.raises(LogoError):
        import_logo(tmp_path / "x.txt", tmp_path / "x.png")


@pytest.mark.parametrize("name", ["예시_아치형_상품택_EZBUY_40x120", "예시_아치형_상품택_투엘라_40x120"])
def test_brand_logo_templates(name, tmp_path):
    t = load_builtin(name)
    logo = t.element("logo")
    assert logo.type == "image" and not __import__("os").path.isabs(logo.path) and logo.path.endswith(".json")
    dl = render_label(t, ARCH_VALUES)
    assert dl.ok, dl.errors()
    from labelmaker.layout.engine import ImageItem, PathItem
    paths = [it for it in dl.items if isinstance(it, PathItem) and it.element_id == "logo"]
    assert paths and not any(isinstance(it, ImageItem) for it in dl.items)  # 로고는 벡터 윤곽선
    xs = [v for it in paths for op in it.ops if op[0] != "Z" for v in op[1::2]]
    assert min(xs) >= logo.x - 1e-6 and max(xs) <= logo.x + logo.w + 1e-6
    res = generate([Product(2, dict(ARCH_VALUES))], {"tag": t}, tmp_path, BatchOptions())
    assert res[0].status == "출력 완료", res[0].errors
    assert all(c.result in (reread.PASS, reread.UNVERIFIED) for c in res[0].checks)


def test_tag_color_wraps_only_when_long():
    """영문색상 자동 변환으로 길어진 색상: 들어가면 한 줄 'BLACK(블랙)', 길면 '(한글)'을 다음 줄로(축소 없음)."""
    t = load_builtin(TAG)
    one = render_label(t, dict(SAMPLE_VALUES, 영문색상="BLACK", 한글색상="블랙"))
    assert one.ok and len(one.layouts["color_value"].ink) == 1
    two = render_label(t, dict(SAMPLE_VALUES, 영문색상="NEON LIME", 한글색상="네온라임"))
    assert two.ok, two.errors()
    lay = two.layouts["color_value"]
    assert len(lay.ink) == 2 and lay.size_pt_used == 8
    assert two.layouts["price_value"].ink[0].y > lay.ink[1].y2  # 가격 줄이 아래로 밀림, 겹침 없음


def test_png_shows_tag_shape_and_hole(tmp_path):
    """PNG에도 택 외곽선·펀칭 구멍(재단선)을 회색 선으로 그린다. 끄면 그리지 않는다."""
    import numpy as np
    from PIL import Image as PImage
    from labelmaker.render.qt_render import write_png
    t = load_builtin(ARCH)
    dl = render_label(t, ARCH_VALUES)
    hole = t.element("hole")
    dpi = 300
    px = lambda mm: int(round(mm / 25.4 * dpi))  # noqa: E731
    for on in (True, False):
        f = tmp_path / f"{on}.png"
        write_png(dl, f, dpi, cut_lines=on)
        a = np.asarray(PImage.open(f).convert("L")).astype(int)
        col = a[:, px(20)]  # 가운데 세로줄: 아치 꼭대기와 구멍 위·아래 테두리
        top = col[: px(1)].min()
        ring = col[px(hole.y) - 2: px(hole.y) + 3].min()
        side = a[px(60), : px(0.5)].min()  # 왼쪽 세로 외곽선
        if on:
            assert top < 200 and ring < 200 and side < 200
        else:
            assert top > 250 and ring > 250 and side > 250
    res = generate([Product(2, dict(ARCH_VALUES))], {"tag": t}, tmp_path / "o", BatchOptions(formats=("png",)))
    assert {c.name: c.result for c in res[0].checks}["재판독(PNG 파일)"] == reread.PASS


def test_cut_style_print_puts_gray_line_in_vector_files(tmp_path):
    t = load_builtin(ARCH)
    p = Product(2, dict(ARCH_VALUES))
    spot = generate([p], {"tag": t}, tmp_path / "s", BatchOptions(formats=("eps", "svg")))
    prn = generate([p], {"tag": t}, tmp_path / "p", BatchOptions(formats=("eps", "svg"), cut_style="print"))
    eps_s = [f for f in spot[0].files if f.suffix == ".eps"][0].read_text(encoding="latin-1")
    eps_p = [f for f in prn[0].files if f.suffix == ".eps"][0].read_text(encoding="latin-1")
    assert "/Separation /CutContour" in eps_s and "/Separation" not in eps_p
    assert "0.6275 0.6275 0.6275 setrgbcolor" in eps_p  # #A0A0A0 회색 인쇄선
    svg_p = [f for f in prn[0].files if f.suffix == ".svg"][0].read_text(encoding="utf-8")
    assert 'stroke="#A0A0A0"' in svg_p and "CutContour" not in svg_p
    assert prn[0].status == "출력 완료" and all(c.result != reread.FAIL for c in prn[0].checks)


def test_default_templates_have_cut_outline():
    """기본 스티커·상품택: 라벨 크기 사각형 재단선(인쇄 안 되는 별색 CutContour)."""
    for name in ("기본_가로형_바코드스티커_80x40", "기본_세로형_상품택"):
        t = load_builtin(name)
        el = next(e for e in t.elements if e.id == "outline")
        assert (el.type, el.shape, el.role) == ("shape", "rect", "cut")
        assert (el.x, el.y, el.w, el.h) == (0, 0, t.width_mm, t.height_mm)


def test_brand_only_on_sticker():
    """브랜드 칸: 스티커는 '브랜드 상품명', 상품택은 상품명만. 브랜드가 비어도 출력은 막지 않는다."""
    from labelmaker.data.products import Product, split_brand
    from labelmaker.layout.engine import substitute
    assert substitute("{브랜드} {상품명}", {"브랜드": "", "상품명": "여성 티셔츠"}) == ("여성 티셔츠", [])
    assert substitute("{브랜드} {상품명}", {"브랜드": "투엘라", "상품명": "여성 티셔츠"}) == ("투엘라 여성 티셔츠", [])
    ps = [Product(2, {"상품명": "투엘라 여성 티셔츠"}), Product(3, {"상품명": "투엘라스 바지"}), Product(4, {"상품명": "투엘라"})]
    assert split_brand(ps, "투엘라") == 1
    assert (ps[0].get("브랜드"), ps[0].get("상품명")) == ("투엘라", "여성 티셔츠")
    assert ps[0].original["상품명"] == "투엘라 여성 티셔츠"  # 원래 값 보존
    assert ps[1].get("상품명") == "투엘라스 바지" and ps[2].get("상품명") == "투엘라"
    st = load_builtin("기본_가로형_바코드스티커_80x40")
    assert next(e for e in st.elements if e.id == "name").content == "{브랜드} {상품명}"
    tg = load_builtin("기본_세로형_상품택")
    assert "{브랜드}" not in next(e for e in tg.elements if e.id == "name_value").content
