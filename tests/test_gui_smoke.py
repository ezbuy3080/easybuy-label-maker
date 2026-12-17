"""화면 기본 동작(화면 없이 offscreen으로 실행)."""
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "상품정보에어로나.xls"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_main_window_flow(app, tmp_path):
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.data_page import COLS
    from labelmaker.gui.state import AppState

    st = AppState(tmp_path / "tpl")
    w = MainWindow(st)
    w.show()
    w.data_page.open_file(SAMPLE)
    assert len(st.products) == 20
    assert st.products[0].get("영문색상") == "NAVY"
    # 표에서 직접 수정(모든 값 수정 가능)
    m = w.data_page.model
    m.setData(m.index(0, COLS.index("판매가격")), "39000")
    m.setData(m.index(0, COLS.index("상품명")), "투엘라 수정 상품명")
    assert st.products[0].overrides == {"판매가격": "39000", "상품명": "투엘라 수정 상품명"}
    # 편집기: 이동 → 실행 취소
    ed = w.editor_page
    y0 = ed.template.element("size").y
    ed.canvas.moved.emit({"size": (0.0, 1.0)})
    assert ed.template.element("size").y == pytest.approx(y0 + 1)
    ed.undo.undo()
    assert ed.template.element("size").y == pytest.approx(y0)
    # 도형 추가(사각형·둥근·택 외곽·원·선) → 속성 패널 → 실행 취소
    n0 = len(ed.template.elements)
    for shape in ("rect", "rounded", "arch", "ellipse", "line"):
        ed.add_shape(shape)
        ed.canvas.select([ed.template.elements[-1].id])
        ed._build_props()
    assert len(ed.template.elements) == n0 + 5
    assert ed.template.elements[-3].role == "cut"  # 택 외곽선은 재단선
    for _ in range(5):
        ed.undo.undo()
    assert len(ed.template.elements) == n0
    # 로고 교체: 선택한 글자 요소를 같은 자리의 이미지로
    from PIL import Image as PImage
    logo = tmp_path / "brand.png"
    PImage.new("RGB", (100, 30), (0, 0, 0)).save(logo)
    ed.add_text("BRAND")
    eid = ed.template.elements[-1].id
    ed.replace_with_image(eid, str(logo))
    e = ed.template.element(eid)
    assert e.type == "image" and "_assets" in e.path and Path(e.path).exists()
    ed.undo.undo()
    assert ed.template.element(eid).type == "text"
    ed.undo.undo()
    # 기본 템플릿 보호: 저장은 새 이름 저장으로 유도, 직접 저장 시 예외
    from labelmaker.layout.template import TemplateStoreError
    with pytest.raises(TemplateStoreError):
        st.store.save(ed.template, overwrite=True)
    # 일괄 생성: 가격이 있는 1개만 상품택 출력, 스티커는 20개
    bp = w.batch_page
    bp.out.setText(str(tmp_path / "out"))
    bp.scope.setCurrentText("전체 상품")
    for c in ("eps", "svg", "png"):
        bp.fmt[c].setChecked(False)
    bp.run()
    t0 = time.time()
    while bp.thread.isRunning() and time.time() - t0 < 120:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    assert "출력 완료 21" in bp.msg.text(), bp.msg.text()
    ed.dirty = False  # 종료 확인창 없이 닫기
    w.close()


def test_job_save_and_reopen(app, tmp_path):
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.state import AppState

    st = AppState(tmp_path / "tpl")
    w = MainWindow(st)
    w.data_page.open_file(SAMPLE)
    st.products[3].set("판매가격", "12000")
    st.job_path = tmp_path / "job.lmjob"
    assert w.save_job()
    st2 = AppState(tmp_path / "tpl")
    w2 = MainWindow(st2)
    w2.open_job(tmp_path / "job.lmjob")
    assert len(st2.products) == 20 and st2.products[3].get("판매가격") == "12000"
    for x in (w, w2):
        x.editor_page.dirty = False
        x.close()


def test_eps_load_in_gui(app, tmp_path):
    from labelmaker.data import eps_import
    if eps_import.find_ghostscript() is None:
        pytest.skip("Ghostscript 없음(미검증)")
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.state import AppState

    st = AppState(tmp_path / "tpl")
    w = MainWindow(st)
    w.data_page.open_file(SAMPLE)
    res = w.data_page.load_eps([SAMPLE.parent / "eps"], interactive=False)
    assert res.matched == 4
    assert sum(1 for p in st.products if p.eps_file) == 4
    w.editor_page.dirty = False
    w.close()


def test_settings_roundtrip_and_apply(app, tmp_path):
    from PySide6.QtCore import QSettings
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.settings_dialog import AppSettings, SettingsDialog
    from labelmaker.gui.state import AppState
    from labelmaker.verify import reread

    qs = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    s = AppSettings(out_dir=str(tmp_path / "out"), formats=["pdf", "png"], png_dpi=300, paper="A3", gap_mm="5",
                    color_break="page", crop_marks=False, tag_template="예시_아치형_상품택_EZBUY_40x120",
                    ghostscript="", autosave_sec=0)
    s.save(qs)
    s2 = AppSettings.load(qs)
    assert s2 == s
    w = MainWindow(AppState(tmp_path / "tpl"))
    w.apply_settings(s2)
    bp = w.batch_page
    assert bp.out.text() == str(tmp_path / "out") and bp.paper.currentData() == "A3"
    assert not bp.fmt["eps"].isChecked() and bp.fmt["png"].isChecked()
    assert bp.color_break.currentData() == "page" and not bp.crop.isChecked()
    assert w.state.active_templates["tag"] == "예시_아치형_상품택_EZBUY_40x120"
    assert not w.autosave_timer.isActive()
    d = SettingsDialog(w, s2, w._template_names())
    assert d.result_settings() == s2
    assert "예시_아치형_상품택_EZBUY_40x120" in w._template_names()["tag"]
    reread.GS_OVERRIDE = None
    w.editor_page.dirty = False
    w.close()


def test_delete_checked_and_clear_all(app, tmp_path):
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.state import AppState

    st = AppState(tmp_path / "tpl")
    w = MainWindow(st)
    w.data_page.open_file(SAMPLE)
    before = SAMPLE.read_bytes()
    assert len(st.products) == 20
    for p in st.products:
        p.selected = False
    st.products[0].selected = st.products[1].selected = True
    gone = {st.products[0].barcode, st.products[1].barcode}
    w.data_page.delete_checked(confirm=False)
    assert len(st.products) == 18 and not gone & {p.barcode for p in st.products}
    assert w.data_page.model.rowCount() == 18
    w.editor_page.refresh()  # 편집기 미리보기도 정상
    w.data_page.clear_all(confirm=False)
    assert st.products == [] and st.workbook is None and w.data_page.model.rowCount() == 0
    w.editor_page.refresh()
    assert SAMPLE.read_bytes() == before  # 원본 엑셀은 그대로
    w.data_page.open_file(SAMPLE)  # 다시 불러오면 20개
    assert len(st.products) == 20
    w.editor_page.dirty = False
    w.close()


def test_auto_english_on_load(app, tmp_path):
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.state import AppState

    st = AppState(tmp_path / "tpl")
    st.color_dict_path = tmp_path / "색상사전.json"
    w = MainWindow(st)
    st.auto_english_color = True
    w.data_page.open_file(SAMPLE)
    en = {p.get("한글색상"): p.get("영문색상") for p in st.products}
    assert en["네온라임"] == "NEON LIME" and en["네이비"] == "NAVY"
    assert any(p.original.get("영문색상") == "LIME" for p in st.products)  # 엑셀 값은 보존
    # 사용자 사전으로 엑셀과 같은 표기로 되돌리기
    from labelmaker.data.colors import save_user_dict
    save_user_dict(st.color_dict_path, {"네온라임": "LIME"})
    w.data_page.auto_english(quiet=True)
    assert {p.get("영문색상") for p in st.products if p.get("한글색상") == "네온라임"} == {"LIME"}
    # 자동 변환 끄면 엑셀 값 그대로
    st.auto_english_color = False
    w.data_page.clear_all(confirm=False)
    w.data_page.open_file(SAMPLE)
    assert {p.get("영문색상") for p in st.products if p.get("한글색상") == "네온코랄"} == {"CORAL"}
    w.editor_page.dirty = False
    w.close()


def test_old_saved_paper_migrates_to_fit(app, tmp_path):
    from PySide6.QtCore import QSettings
    from labelmaker.gui.settings_dialog import AppSettings
    qs = QSettings(str(tmp_path / "old.ini"), QSettings.IniFormat)
    qs.setValue("settings/paper", "A4")  # 이전 버전 저장값(settings_rev 없음)
    qs.sync()
    assert AppSettings.load(qs).paper == "FIT"
    s = AppSettings(paper="A4")
    s.save(qs)
    assert AppSettings.load(qs).paper == "A4"  # 새 버전에서 직접 고른 값은 유지


def test_kimyoungjoo_template_in_editor(app, tmp_path):
    """김영주스포츠 템플릿: 편집기에서 열기, 요소별 속성 패널(바 높이·글자 외곽선·점선·세로 반지름), 바 높이 0 = 표준."""
    from labelmaker.gui.app import MainWindow
    from labelmaker.gui.state import AppState

    st = AppState(tmp_path / "tpl")
    w = MainWindow(st)
    ed = w.editor_page
    ed._load_template("김영주스포츠_상품택_35x110")
    assert ed.template.name == "김영주스포츠_상품택_35x110"
    for eid in ("barcode", "code_label", "tear_line", "outline", "logo"):
        ed.canvas.select([eid])
        ed._build_props()
    ed._change("바 높이", lambda: setattr(ed.template.element("barcode"), "bar_height_mm", 0.0))
    from labelmaker.layout.engine import render_label
    dl = render_label(ed.template, {"바코드번호": "8800428132503"})
    geo = [g for i, _v, g in dl.barcodes if i == "barcode"][0]
    assert geo.bar_height_mm == pytest.approx(22.85 * 31.55 / 37.29)
