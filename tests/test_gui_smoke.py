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
