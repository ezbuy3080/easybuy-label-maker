"""EASYBUY LABEL MAKER 메인 창."""
from __future__ import annotations

import sys
import traceback

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox, QTabWidget

from ..data.excel_io import load_workbook
from ..data.job import Job

from .. import __version__
from .batch_page import BatchPage
from .data_page import DataPage
from .editor_page import EditorPage
from .state import AppState, data_dir
from .settings_dialog import AppSettings, SettingsDialog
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
        self.settings = QSettings("EASYBUY", "EasybuyLabelMaker")
        self._build_menu()
        self.autosave_path = data_dir() / "autosave.lmjob"
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self.autosave)
        self.app_settings = AppSettings.load(self.settings)
        self.apply_settings(self.app_settings, first=True)

    # 설정 ---------------------------------------------------------------
    def apply_settings(self, s: AppSettings, first: bool = False):
        s.apply_runtime()
        self.state.auto_english_color = s.auto_english_color
        self.state.size_from_detail = s.size_from_detail
        names = self.state.store.names()
        for kind, n in (("sticker", s.sticker_template), ("tag", s.tag_template)):
            if n in names and (first or not self.state.products):
                self.state.active_templates[kind] = n
        self.batch_page.apply_settings(s)
        ed = self.editor_page
        if not ed.dirty and ed.template.name != self.state.active_templates[ed.kind]:
            ed._load_template(self.state.active_templates[ed.kind])
        self.autosave_timer.stop()
        if s.autosave_sec > 0:
            self.autosave_timer.start(s.autosave_sec * 1000)
        self.state.templates_changed.emit()

    def _template_names(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {"sticker": [], "tag": []}
        for n in self.state.store.names():
            try:
                out.setdefault(self.state.store.load(n).kind, []).append(n)
            except Exception:  # noqa: BLE001
                pass
        return out

    def open_settings(self):
        d = SettingsDialog(self, self.app_settings, self._template_names(), self.state.color_dict_path)
        if d.exec():
            self.app_settings = d.result_settings()
            self.app_settings.save(self.settings)
            self.apply_settings(self.app_settings)
            self.statusBar().showMessage("설정을 저장했습니다.", 5000)

    # 메뉴 ---------------------------------------------------------------
    def _build_menu(self):
        m = self.menuBar().addMenu("파일")
        m.addAction(QAction("엑셀 불러오기…", self, shortcut=QKeySequence.Open, triggered=self.data_page.open_dialog))
        m.addSeparator()
        m.addAction(QAction("작업 열기…", self, triggered=self.open_job_dialog))
        m.addAction(QAction("작업 저장", self, shortcut=QKeySequence("Ctrl+Shift+S"), triggered=self.save_job))
        m.addAction(QAction("다른 이름으로 작업 저장…", self, triggered=lambda: self.save_job(ask=True)))
        self.recent_menu = m.addMenu("최근 작업")
        self._fill_recent()
        m.addSeparator()
        m.addAction(QAction("설정…", self, shortcut=QKeySequence("Ctrl+,"), triggered=self.open_settings))
        m.addSeparator()
        m.addAction(QAction("종료", self, triggered=self.close))
        h = self.menuBar().addMenu("도움말")
        h.addAction(QAction("프로그램 정보", self, triggered=lambda: QMessageBox.about(
            self, "EASYBUY LABEL MAKER", f"버전 {__version__}\n바코드스티커·상품택 자동 생성\n"
            "소프트웨어 판독 성공은 실제 인쇄 품질 인증이 아닙니다. 생산 전 시험 인쇄와 스캐너 확인을 권장합니다.")))

    def _recent(self) -> list[str]:
        v = self.settings.value("recent_jobs", [])
        return [x for x in (v if isinstance(v, list) else [v]) if x]

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self._recent():
            self.recent_menu.addAction(QAction(p, self, triggered=lambda _=False, x=p: self.open_job(Path(x))))
        if not self._recent():
            a = self.recent_menu.addAction("(없음)")
            a.setEnabled(False)

    def _add_recent(self, p: Path):
        lst = [str(p)] + [x for x in self._recent() if x != str(p)]
        self.settings.setValue("recent_jobs", lst[:10])
        self._fill_recent()

    # 작업 저장·열기 -----------------------------------------------------------
    def save_job(self, ask: bool = False) -> bool:
        if not self.state.products:
            QMessageBox.information(self, "작업 저장", "저장할 상품 데이터가 없습니다.")
            return False
        path = self.state.job_path
        if ask or path is None:
            f, _ = QFileDialog.getSaveFileName(self, "작업 저장", str(Path.home() / "작업.lmjob"), "라벨 작업 (*.lmjob)")
            if not f:
                return False
            path = Path(f)
        self.state.job_path = path
        self.state.to_job().save(path)
        self._add_recent(path)
        self.statusBar().showMessage(f"작업을 저장했습니다: {path}", 5000)
        return True

    def open_job_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "작업 열기", str(Path.home()), "라벨 작업 (*.lmjob)")
        if f:
            self.open_job(Path(f))

    def open_job(self, path: Path, autosaved: bool = False):
        try:
            job = Job.load(path)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.critical(self, "작업 열기", f"작업 파일을 열 수 없습니다.\n{ex}")
            return
        if job.excel_path and Path(job.excel_path).exists():
            try:
                self.state.workbook = load_workbook(job.excel_path)
                self.data_page.file_label.setText(job.excel_path)
            except Exception:  # noqa: BLE001
                pass
        self.state.apply_job(job)
        if not autosaved:
            self.state.job_path = path
            self._add_recent(path)
        self.statusBar().showMessage(f"작업을 열었습니다: {path} (상품 {len(job.products)}개)", 5000)

    def autosave(self):
        if self.state.products:
            try:
                self.state.to_job().save(self.autosave_path)
            except Exception:  # noqa: BLE001
                pass

    def offer_restore(self):
        if self.autosave_path.exists():
            r = QMessageBox.question(self, "작업 복구", "지난번에 정상 종료되지 않은 작업이 있습니다. 복구할까요?")
            if r == QMessageBox.Yes:
                self.open_job(self.autosave_path, autosaved=True)
            else:
                self.autosave_path.unlink(missing_ok=True)

    def closeEvent(self, e):
        if self.editor_page.dirty:
            r = QMessageBox.question(self, "종료", "저장하지 않은 디자인 변경이 있습니다. 그래도 종료할까요?")
            if r != QMessageBox.Yes:
                e.ignore()
                return
        self.autosave_timer.stop()
        self.autosave_path.unlink(missing_ok=True)  # 정상 종료: 복구 파일 정리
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
    QTimer.singleShot(300, w.offer_restore)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
