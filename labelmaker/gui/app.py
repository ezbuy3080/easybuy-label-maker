"""EASYBUY LABEL MAKER 메인 창."""
from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

from .. import __version__
from .batch_page import BatchPage
from .data_page import DataPage
from .editor_page import EditorPage
from .state import AppState
from .templates_page import TemplatesPage


class MainWindow(QMainWindow):
    def __init__(self, state: AppState | None = None):
        super().__init__()
        self.state = state or AppState()
        self.setWindowTitle(f"EASYBUY LABEL MAKER {__version__}")
        self.resize(1480, 920)
        self.tabs = QTabWidget()
        self.data_page = DataPage(self.state)
        self.editor_page = EditorPage(self.state)
        self.batch_page = BatchPage(self.state)
        self.templates_page = TemplatesPage(self.state)
        self.tabs.addTab(self.data_page, "1. 데이터 불러오기·매칭")
        self.tabs.addTab(self.editor_page, "2. 디자인 편집")
        self.tabs.addTab(self.batch_page, "3. 일괄 생성")
        self.tabs.addTab(self.templates_page, "템플릿 관리")
        self.setCentralWidget(self.tabs)
        self.data_page.status_message.connect(lambda s: self.statusBar().showMessage(s))
        self.statusBar().showMessage("엑셀 파일을 불러오세요.")

    def closeEvent(self, e):
        if self.editor_page.dirty:
            r = QMessageBox.question(self, "종료", "저장하지 않은 디자인 변경이 있습니다. 그래도 종료할까요?")
            if r != QMessageBox.Yes:
                e.ignore()
                return
        e.accept()


def register_bundled_fonts() -> None:
    """동봉 글꼴을 화면 글꼴 목록에도 등록(Windows에 설치하지 않아도 사용 가능)."""
    from PySide6.QtGui import QFontDatabase
    from ..layout.fonts import app_root

    for f in (app_root() / "assets" / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))


def _excepthook(t, v, tb):
    msg = "".join(traceback.format_exception(t, v, tb))
    sys.stderr.write(msg)
    try:
        QMessageBox.critical(None, "오류", f"예상하지 못한 오류가 발생했습니다.\n\n{v}\n\n작업 중인 데이터는 그대로 있습니다.")
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("EasybuyLabelMaker")
    app.setOrganizationName("EASYBUY")
    sys.excepthook = _excepthook
    register_bundled_fonts()
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
