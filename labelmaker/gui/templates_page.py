"""템플릿 관리 화면: 목록·검색·미리보기·복제·이름 변경·삭제·가져오기·내보내기·백업 폴더."""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from ..layout.engine import render_label
from ..layout.template import TemplateStoreError
from ..render.qt_render import render_image
from .editor_page import PREVIEW_VALUES
from .state import DEFAULT_TEMPLATES, KIND_LABEL, AppState


class TemplatesPage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("템플릿 검색")
        self.search.textChanged.connect(self.reload)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._preview)
        left.addWidget(self.search)
        left.addWidget(self.list, 1)
        btns = QHBoxLayout()
        for text, fn in (("복제", self.clone), ("이름 변경", self.rename), ("삭제", self.delete),
                         ("가져오기…", self.import_), ("내보내기…", self.export), ("백업 폴더", self.open_backup)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        left.addLayout(btns)
        b_use = QPushButton("이 템플릿을 일괄 생성에 사용")
        b_use.clicked.connect(self.use)
        left.addWidget(b_use)
        root.addLayout(left, 1)
        right = QVBoxLayout()
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(420, 300)
        self.preview.setStyleSheet("background:#9A9A9A")
        self.info = QLabel()
        self.info.setWordWrap(True)
        right.addWidget(self.preview, 1)
        right.addWidget(self.info)
        root.addLayout(right, 1)
        state.templates_changed.connect(self.reload)
        self.reload()

    def reload(self):
        q = self.search.text().strip()
        self.list.clear()
        for n in self.state.store.names():
            if q and q not in n:
                continue
            try:
                t = self.state.store.load(n)
            except Exception as ex:  # noqa: BLE001
                it = QListWidgetItem(f"{n} (읽기 오류: {ex})")
                it.setData(Qt.UserRole, n)
                self.list.addItem(it)
                continue
            active = " ✔사용 중" if self.state.active_templates.get(t.kind) == n else ""
            lock = " 🔒기본" if self.state.store.is_builtin(n) else ""
            it = QListWidgetItem(f"[{KIND_LABEL.get(t.kind, t.kind)}] {n}{lock}{active}  · v{t.version} {t.modified}")
            it.setData(Qt.UserRole, n)
            self.list.addItem(it)

    def _name(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _preview(self, *_):
        n = self._name()
        if not n:
            return
        try:
            t = self.state.store.load(n)
        except Exception as ex:  # noqa: BLE001
            self.info.setText(str(ex))
            return
        p = self.state.current
        dl = render_label(t, p.values() if p else PREVIEW_VALUES.get(t.kind, {}))
        img = render_image(dl, 300)
        pm = QPixmap.fromImage(img).scaled(self.preview.size() * 0.95, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pm)
        status = "검사 통과" if dl.ok else "검사 오류: " + " / ".join(dl.errors())
        self.info.setText(f"{t.name} · {t.width_mm}×{t.height_mm}mm · 버전 {t.version} · 수정 {t.modified or '-'}\n{t.description}\n{status}")

    def clone(self):
        n = self._name()
        if not n:
            return
        new, ok = QInputDialog.getText(self, "복제", "새 이름", text=n.replace("기본_", "") + "_복사")
        if ok and new.strip():
            try:
                self.state.store.save(self.state.store.load(n).clone(new.strip()))
            except TemplateStoreError as ex:
                QMessageBox.warning(self, "복제", str(ex))
            self.state.templates_changed.emit()

    def rename(self):
        n = self._name()
        if not n:
            return
        new, ok = QInputDialog.getText(self, "이름 변경", "새 이름", text=n)
        if ok and new.strip() and new != n:
            try:
                self.state.store.rename(n, new.strip())
                for k, v in self.state.active_templates.items():
                    if v == n:
                        self.state.active_templates[k] = new.strip()
            except TemplateStoreError as ex:
                QMessageBox.warning(self, "이름 변경", str(ex))
            self.state.templates_changed.emit()

    def delete(self):
        n = self._name()
        if not n:
            return
        if QMessageBox.question(self, "삭제", f"'{n}' 템플릿을 삭제할까요? (백업 폴더에 사본이 남습니다)") != QMessageBox.Yes:
            return
        try:
            self.state.store.delete(n)
            for k, v in self.state.active_templates.items():
                if v == n:
                    self.state.active_templates[k] = DEFAULT_TEMPLATES[k]
        except TemplateStoreError as ex:
            QMessageBox.warning(self, "삭제", str(ex))
        self.state.templates_changed.emit()

    def import_(self):
        f, _ = QFileDialog.getOpenFileName(self, "템플릿 가져오기", "", "템플릿 JSON (*.json)")
        if f:
            try:
                t = self.state.store.import_file(f)
                QMessageBox.information(self, "가져오기", f"'{t.name}'(으)로 가져왔습니다.")
            except Exception as ex:  # noqa: BLE001
                QMessageBox.warning(self, "가져오기", f"가져오지 못했습니다: {ex}")
            self.state.templates_changed.emit()

    def export(self):
        n = self._name()
        if not n:
            return
        f, _ = QFileDialog.getSaveFileName(self, "템플릿 내보내기", f"{n}.json", "템플릿 JSON (*.json)")
        if f:
            self.state.store.export(n, f)

    def open_backup(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.state.store.folder / "_backup")))

    def use(self):
        n = self._name()
        if n:
            t = self.state.store.load(n)
            self.state.active_templates[t.kind] = n
            self.state.templates_changed.emit()
