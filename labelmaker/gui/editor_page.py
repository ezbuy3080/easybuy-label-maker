"""디자인 편집 화면."""
from __future__ import annotations

import copy
import uuid
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter,
                               QToolBar, QVBoxLayout, QWidget)

from ..barcode import ean13
from ..layout import fonts
from ..layout.engine import render_label
from ..layout.template import BarcodeElement, ImageElement, ShapeElement, Template, TemplateStoreError, TextElement
from .canvas import Canvas, Ruler
from .state import KIND_LABEL, AppState

FIELD_TOKENS = ["{브랜드} {상품명}", "{브랜드}", "{상품명}", "{상품코드}", "{한글색상}", "{영문색상}", "{사이즈}", "{판매가격}", "{바코드번호}",
                "({상품코드})", "({영문색상})", "{영문색상}({한글색상})", "{판매가격}원"]
SHAPE_LABELS = [("사각형", "rect"), ("둥근 사각형", "rounded"), ("위가 둥근 택 모양", "arch"),
                ("원·타원", "ellipse"), ("선", "line")]
ROLE_LABELS = [("인쇄함", "print"), ("재단선(CutContour, 인쇄 안 함)", "cut"), ("화면 안내선(파일에 안 나감)", "guide")]

ALIGN = [("왼쪽", "left"), ("가운데", "center"), ("오른쪽", "right"), ("균등 배분", "distribute")]
VALIGN = [("위", "top"), ("가운데", "middle"), ("아래", "bottom")]
PREVIEW_VALUES = {"sticker": {"브랜드": "투엘라", "상품명": "여성 엘로아 소로나 반바지", "상품코드": "W8SS02", "한글색상": "웜그레이",
                              "영문색상": "WARM GRAY", "사이즈": "S", "판매가격": "39000", "바코드번호": "8800428136648"},
                  "tag": {"상품명": "남성 윈터하이브 폴라플리스 반집업 티셔츠", "상품코드": "M6WT03", "한글색상": "블랙",
                          "영문색상": "BLACK", "사이즈": "95", "판매가격": "119000", "바코드번호": "8800409591084"}}


class SnapshotCommand(QUndoCommand):
    def __init__(self, page: "EditorPage", before: str, after: str, text: str):
        super().__init__(text)
        self.page, self.before, self.after = page, before, after
        self._first = True

    def redo(self):
        if self._first:
            self._first = False
            return
        self.page._restore(self.after)

    def undo(self):
        self.page._restore(self.before)


class EditorPage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.kind = "sticker"
        self.template: Template = state.template(self.kind)
        self.dirty = False
        self.undo = QUndoStack(self)
        self._prop_widgets: dict[str, QWidget] = {}
        self._loading_props = False
        self._drag_base: Template | None = None
        self._build()
        state.current_product_changed.connect(self._current_changed)
        state.products_changed.connect(self._fill_products)
        state.templates_changed.connect(self._fill_templates)
        self._fill_templates()
        self._fill_products()
        self.refresh(full=True)

    # UI 구성 ----------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        tb = QToolBar()
        root.addWidget(tb)
        self.kind_box = QComboBox()
        self.kind_box.addItem("바코드스티커", "sticker")
        self.kind_box.addItem("상품택", "tag")
        self.kind_box.currentIndexChanged.connect(self._kind_changed)
        self.tpl_box = QComboBox()
        self.tpl_box.setMinimumWidth(240)
        self.tpl_box.activated.connect(self._tpl_changed)
        tb.addWidget(QLabel(" 종류 "))
        tb.addWidget(self.kind_box)
        tb.addWidget(QLabel("  템플릿 "))
        tb.addWidget(self.tpl_box)
        tb.addSeparator()
        a_save = QAction("저장", self, shortcut=QKeySequence.Save, triggered=self.save)
        a_saveas = QAction("다른 이름으로 저장…", self, triggered=self.save_as)
        a_undo = self.undo.createUndoAction(self, "실행 취소")
        a_undo.setShortcut(QKeySequence.Undo)
        a_redo = self.undo.createRedoAction(self, "다시 실행")
        a_redo.setShortcut(QKeySequence.Redo)
        for a in (a_save, a_saveas, a_undo, a_redo):
            tb.addAction(a)
            self.addAction(a)
        tb.addSeparator()
        tb.addAction(QAction("＋", self, triggered=lambda: self.canvas.zoom(1.25)))
        tb.addAction(QAction("－", self, triggered=lambda: self.canvas.zoom(0.8)))
        tb.addAction(QAction("화면 맞춤", self, triggered=lambda: self.canvas.fit()))
        tb.addAction(QAction("실제 크기", self, triggered=lambda: self.canvas.actual_size()))
        tb.addSeparator()
        self.chk_grid = QCheckBox("그리드")
        self.chk_snap = QCheckBox("스냅")
        self.chk_boxes = QCheckBox("영역 표시")
        self.chk_center = QCheckBox("중심선")
        for c, on in ((self.chk_grid, True), (self.chk_snap, True), (self.chk_boxes, False), (self.chk_center, True)):
            c.setChecked(on)
            c.toggled.connect(self._view_opts)
            tb.addWidget(c)

        split = QSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        # 왼쪽: 요소 목록
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("요소"))
        self.elem_list = QListWidget()
        self.elem_list.itemSelectionChanged.connect(self._list_selected)
        self.elem_list.itemChanged.connect(self._list_item_changed)
        ll.addWidget(self.elem_list, 1)
        grid = QGridLayout()
        b_text = QPushButton("텍스트 추가")
        b_text.clicked.connect(self.add_text)
        self.field_add = QComboBox()
        self.field_add.addItem("필드 추가…")
        self.field_add.addItems(FIELD_TOKENS)
        self.field_add.activated.connect(self._add_field)
        b_img = QPushButton("이미지·로고")
        b_img.clicked.connect(self.add_image)
        self.shape_add = QComboBox()
        self.shape_add.addItem("도형 추가…")
        for lbl, v in SHAPE_LABELS:
            self.shape_add.addItem(lbl, v)
        self.shape_add.activated.connect(self._add_shape)
        b_logo = QPushButton("로고 교체…")
        b_logo.setToolTip("선택한 로고(글자나 이미지)를 새 로고 이미지 파일로 바꿉니다. 같은 자리·크기에 비율을 유지해 넣습니다.")
        b_logo.clicked.connect(self.replace_logo)
        b_dup = QPushButton("복제")
        b_dup.clicked.connect(self.duplicate)
        b_del = QPushButton("삭제")
        b_del.clicked.connect(self.delete_selected)
        b_lock = QPushButton("잠금/해제")
        b_lock.clicked.connect(self.toggle_lock)
        for i, w in enumerate((b_text, self.field_add, b_img, b_logo, self.shape_add, b_dup, b_del, b_lock)):
            grid.addWidget(w, i // 2, i % 2)
        ll.addLayout(grid)
        al = QGroupBox("정렬(여러 개 선택 시 서로, 하나면 라벨 기준)")
        ag = QGridLayout(al)
        for i, (txt, mode) in enumerate([("왼쪽", "left"), ("가로 가운데", "hcenter"), ("오른쪽", "right"),
                                         ("위", "top"), ("세로 가운데", "vcenter"), ("아래", "bottom")]):
            b = QPushButton(txt)
            b.clicked.connect(lambda _=False, m=mode: self.align(m))
            ag.addWidget(b, i // 3, i % 3)
        ll.addWidget(al)
        split.addWidget(left)

        # 가운데: 작업 영역 + 눈금자
        center = QWidget()
        cg = QGridLayout(center)
        cg.setSpacing(0)
        cg.setContentsMargins(0, 0, 0, 0)
        self.canvas = Canvas()
        self.ruler_h = Ruler(self.canvas, True)
        self.ruler_v = Ruler(self.canvas, False)
        corner = QLabel("mm")
        corner.setAlignment(Qt.AlignCenter)
        corner.setStyleSheet("font-size: 8px; background: #F2F2F2;")
        cg.addWidget(corner, 0, 0)
        cg.addWidget(self.ruler_h, 0, 1)
        cg.addWidget(self.ruler_v, 1, 0)
        cg.addWidget(self.canvas, 1, 1)
        self.canvas.moved.connect(self._moved)
        self.canvas.moving.connect(self._moving)
        self.canvas.selection_changed.connect(self._canvas_selected)
        self.canvas.key_nudge.connect(self.nudge)
        self.canvas.key_delete.connect(self.delete_selected)
        split.addWidget(center)

        # 오른쪽: 속성
        self.prop_area = QScrollArea()
        self.prop_area.setWidgetResizable(True)
        self.prop_host = QWidget()
        self.prop_layout = QVBoxLayout(self.prop_host)
        self.prop_area.setWidget(self.prop_host)
        split.addWidget(self.prop_area)
        split.setSizes([230, 900, 330])

        # 아래: 상품 이동 + 검사 결과
        bottom = QHBoxLayout()
        b_prev = QPushButton("◀ 이전 상품")
        b_next = QPushButton("다음 상품 ▶")
        b_prev.clicked.connect(lambda: self.state.set_current(self.state.current_index - 1))
        b_next.clicked.connect(lambda: self.state.set_current(self.state.current_index + 1))
        self.product_box = QComboBox()
        self.product_box.setMinimumWidth(380)
        self.product_box.activated.connect(lambda i: self.state.set_current(i))
        bottom.addWidget(b_prev)
        bottom.addWidget(self.product_box, 1)
        bottom.addWidget(b_next)
        root.addLayout(bottom)
        self.issue_label = QLabel()
        self.issue_label.setWordWrap(True)
        self.issue_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.issue_label)

    # 데이터 ---------------------------------------------------------------
    def values(self) -> dict[str, str]:
        p = self.state.current
        return p.values() if p else dict(PREVIEW_VALUES[self.kind])

    def _fill_templates(self):
        self.tpl_box.blockSignals(True)
        self.tpl_box.clear()
        for n in self.state.store.names():
            try:
                t = self.state.store.load(n)
            except Exception:  # noqa: BLE001
                continue
            if t.kind != self.kind:
                continue
            label = f"{n}  (기본·보호)" if self.state.store.is_builtin(n) else n
            self.tpl_box.addItem(label, n)
        i = self.tpl_box.findData(self.state.active_templates[self.kind])
        self.tpl_box.setCurrentIndex(max(0, i))
        self.tpl_box.blockSignals(False)

    def _fill_products(self):
        self.product_box.blockSignals(True)
        self.product_box.clear()
        if not self.state.products:
            self.product_box.addItem("(엑셀을 불러오기 전에는 디자인 예시 데이터로 미리 봅니다)")
        for p in self.state.products:
            self.product_box.addItem(f"{p.row_number}행 · {p.get('상품코드')} · {p.get('한글색상')} · {p.get('사이즈')} · {p.barcode} [{p.status}]")
        if self.state.current_index >= 0:
            self.product_box.setCurrentIndex(self.state.current_index)
        self.product_box.blockSignals(False)
        self.refresh()

    def _current_changed(self, i: int):
        if 0 <= i < self.product_box.count():
            self.product_box.blockSignals(True)
            self.product_box.setCurrentIndex(i)
            self.product_box.blockSignals(False)
        self.refresh()

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        r = QMessageBox.question(self, "저장하지 않은 변경", "저장하지 않은 디자인 변경이 있습니다. 버리고 계속할까요?")
        return r == QMessageBox.Yes

    def _kind_changed(self, _i):
        if not self._confirm_discard():
            self.kind_box.blockSignals(True)
            self.kind_box.setCurrentIndex(0 if self.kind == "sticker" else 1)
            self.kind_box.blockSignals(False)
            return
        self.kind = self.kind_box.currentData()
        self._fill_templates()
        self._load_template(self.state.active_templates[self.kind])

    def _tpl_changed(self, _i):
        name = self.tpl_box.currentData()
        if name == self.template.name:
            return
        if not self._confirm_discard():
            self._fill_templates()
            return
        self.state.active_templates[self.kind] = name
        self._load_template(name)

    def _load_template(self, name: str):
        self.template = self.state.store.load(name)
        self.dirty = False
        self.undo.clear()
        self.refresh(full=True)
        self.canvas.fit()

    # 렌더링 ---------------------------------------------------------------
    def refresh(self, full: bool = True):
        dl = render_label(self.template, self.values())
        boxes = {}
        for e in self.template.elements:
            lay = dl.layouts.get(e.id)
            if lay is None:
                continue
            r = lay.box
            boxes[e.id] = (QRectF(r.x, r.y, r.w, max(r.h, 0.5)), e.locked)
        self.canvas.safe_margin = self.template.safe_margin_mm
        self.canvas.set_display(dl, boxes)
        self._fill_elements()
        self._show_issues(dl)
        self._build_props()

    def _show_issues(self, dl):
        title = f"<b>{self.template.name}</b>{' *' if self.dirty else ''} · {self.template.width_mm}×{self.template.height_mm}mm"
        if dl.ok and not dl.issues:
            self.issue_label.setText(f"{title} · <span style='color:#2E7D32'>규격·디자인 검사 통과</span>")
        else:
            items = "".join(f"<li style='color:{'#C62828' if i.level == '오류' else '#EF6C00'}'>[{i.level}] {i.message}</li>" for i in dl.issues)
            self.issue_label.setText(f"{title} · 검사 결과(오류가 있으면 이 상품은 출력하지 않습니다)<ul>{items}</ul>")

    def _fill_elements(self):
        sel = set(self.canvas.selected_ids())
        self.elem_list.blockSignals(True)
        self.elem_list.clear()
        for e in self.template.elements:
            if e.type == "image":
                text = Path(e.path).name
            elif e.type == "shape":
                text = dict((v, k) for k, v in SHAPE_LABELS).get(e.shape, e.shape)
            else:
                text = getattr(e, "content", "")
            it = QListWidgetItem(f"{'🔒 ' if e.locked else ''}{e.name or e.id} · {text}")
            it.setData(Qt.UserRole, e.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if e.visible else Qt.Unchecked)
            it.setToolTip("체크: 표시 / 해제: 숨김")
            self.elem_list.addItem(it)
            it.setSelected(e.id in sel)
        self.elem_list.blockSignals(False)

    # 변경 기록 -------------------------------------------------------------
    def _change(self, text: str, fn):
        before = self.template.to_json()
        fn()
        after = self.template.to_json()
        if before != after:
            self.undo.push(SnapshotCommand(self, before, after, text))
            self.dirty = True
        self.refresh()

    def _restore(self, js: str):
        self.template = Template.from_json(js)
        self.dirty = True
        self.refresh()

    # 캔버스 이벤트 -----------------------------------------------------------
    def _apply_offsets(self, t: Template, offs: dict):
        for eid, (dx, dy) in offs.items():
            e = t.element(eid)
            e.x = round(e.x + dx, 2)
            if getattr(e, "y_after", None):
                e.y_gap = round(e.y_gap + dy, 2)
            else:
                e.y = round(e.y + dy, 2)

    def _moving(self, offs: dict):
        if self._drag_base is None:
            self._drag_base = copy.deepcopy(self.template)
        t = copy.deepcopy(self._drag_base)
        self._apply_offsets(t, offs)
        self.canvas.update_label_only(render_label(t, self.values()))

    def _moved(self, offs: dict):
        base = self._drag_base or self.template
        self._drag_base = None
        self.template = copy.deepcopy(base)
        self._change("이동", lambda: self._apply_offsets(self.template, offs))

    def nudge(self, dx: float, dy: float):
        ids = [i for i in self.canvas.selected_ids() if not self.template.element(i).locked]
        self._change("미세 이동", lambda: self._apply_offsets(self.template, {i: (dx, dy) for i in ids}))

    def _canvas_selected(self, ids):
        self.elem_list.blockSignals(True)
        for i in range(self.elem_list.count()):
            it = self.elem_list.item(i)
            it.setSelected(it.data(Qt.UserRole) in ids)
        self.elem_list.blockSignals(False)
        self._build_props()

    def _list_selected(self):
        ids = [it.data(Qt.UserRole) for it in self.elem_list.selectedItems()]
        self.canvas.select(ids)

    def _list_item_changed(self, it: QListWidgetItem):
        eid = it.data(Qt.UserRole)
        vis = it.checkState() == Qt.Checked
        if self.template.element(eid).visible != vis:
            self._change("표시/숨김", lambda: setattr(self.template.element(eid), "visible", vis))

    # 요소 추가·삭제 ------------------------------------------------------------
    def _new_id(self, base: str) -> str:
        return f"{base}_{uuid.uuid4().hex[:6]}"

    def add_text(self, content: str = "새 텍스트"):
        e = TextElement(self._new_id("text"), content, 2, 2, min(30, self.template.width_mm - 4), 5,
                        size_pt=8, name="텍스트")
        self._change("텍스트 추가", lambda: self.template.elements.append(e))
        self.canvas.select([e.id])

    def _add_field(self, i: int):
        if i > 0:
            self.add_text(self.field_add.itemText(i))
        self.field_add.setCurrentIndex(0)

    def _keep_asset(self, f: str) -> str:
        """로고·이미지 파일을 템플릿 보관함(_assets)에 복사해 원본 위치가 바뀌어도 템플릿이 깨지지 않게 한다."""
        import hashlib
        import shutil
        src = Path(f)
        assets = Path(self.state.store.folder) / "_assets"
        assets.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha1(src.read_bytes()).hexdigest()[:8]
        if src.suffix.lower() in (".ai", ".pdf"):  # AI·PDF 로고는 고해상도 투명 PNG로 변환(원본은 그대로)
            from ..data.logo_import import import_logo
            dst = assets / f"{src.stem}_{h}.png"
            vec = dst.with_suffix(".json")
            if vec.exists():
                return str(vec)
            if not dst.exists():
                info = import_logo(src, dst)
                if info.vector:  # 윤곽선(벡터) 로고는 벡터 그대로 출력
                    return str(info.vector)
                if not info.is_vector and info.raster_px:
                    QMessageBox.information(self, "로고", f"이 파일의 로고는 벡터가 아니라 {info.raster_px[0]}×{info.raster_px[1]}픽셀 이미지입니다.\n"
                                            "작게 인쇄하면 괜찮지만, 더 선명하게 하려면 윤곽선(벡터) 로고 파일을 쓰세요.")
            return str(dst)
        dst = assets / f"{src.stem}_{h}{src.suffix.lower()}"
        if not dst.exists():
            shutil.copy2(src, dst)
        return str(dst)

    def add_image(self):
        f, _ = QFileDialog.getOpenFileName(self, "이미지·로고", "", "로고·이미지 (*.ai *.pdf *.png *.jpg *.jpeg)")
        if f:
            e = ImageElement(self._new_id("image"), self._keep_asset(f), 2, 2, 10, 10)
            self._change("이미지 추가", lambda: self.template.elements.append(e))

    def replace_logo(self):
        ids = self.canvas.selected_ids()
        if len(ids) != 1:
            QMessageBox.information(self, "로고 교체", "바꿀 로고(또는 글자·이미지 요소)를 하나 선택하세요.")
            return
        f, _ = QFileDialog.getOpenFileName(self, "새 로고 파일", "", "로고 (*.ai *.pdf *.png *.jpg *.jpeg)")
        if f:
            self.replace_with_image(ids[0], f)

    def replace_with_image(self, eid: str, path: str):
        """선택한 요소(임시 로고 글자 등)를 같은 자리·같은 크기 상자의 이미지로 바꾼다. 비율은 유지해 상자 안에 맞춘다."""
        old = self.template.element(eid)
        if isinstance(old, BarcodeElement):
            QMessageBox.information(self, "로고 교체", "바코드는 이미지로 바꿀 수 없습니다.")
            return
        lay = render_label(self.template, self.values()).layouts.get(eid)
        x, y = old.x, (lay.box.y if lay else old.y)
        w, h = getattr(old, "w", 10), getattr(old, "h", 10)
        new = ImageElement(eid, self._keep_asset(path), x, y, w, h, locked=old.locked,
                           name=old.name if "로고" in (old.name or "") else "로고")
        new.name = new.name.replace("(임시 글자, 로고 이미지로 교체)", "").strip() or "로고"

        def fn():
            i = [e.id for e in self.template.elements].index(eid)
            self.template.elements[i] = new
        self._change("로고 교체", fn)
        self.canvas.select([eid])

    def _add_shape(self, i: int):
        if i > 0:
            self.add_shape(self.shape_add.itemData(i))
        self.shape_add.setCurrentIndex(0)

    def add_shape(self, shape: str):
        t = self.template
        if shape == "arch":  # 택 전체 외곽선(재단선)
            e = ShapeElement(self._new_id("shape"), "arch", 0, 0, t.width_mm, t.height_mm, radius=0,
                             role="cut", name="택 외곽선")
        elif shape == "ellipse":
            e = ShapeElement(self._new_id("shape"), "ellipse", t.width_mm / 2 - 1.25, 4, 2.5, 2.5,
                             role="cut", name="구멍")
        elif shape == "line":
            e = ShapeElement(self._new_id("shape"), "line", 2, 2, min(20, t.width_mm - 4), 0, name="선")
        else:
            e = ShapeElement(self._new_id("shape"), shape, 2, 2, 10, 6, name="도형")
        self._change("도형 추가", lambda: self.template.elements.append(e))
        self.canvas.select([e.id])

    def duplicate(self):
        ids = self.canvas.selected_ids()
        new = []
        for i in ids:
            e = copy.deepcopy(self.template.element(i))
            if isinstance(e, BarcodeElement):
                continue
            e.id = self._new_id(e.type)
            e.x += 1
            if getattr(e, "y_after", None):
                e.y_gap += 1
            else:
                e.y += 1
            e.name = (e.name or "요소") + " 복사"
            new.append(e)
        if new:
            self._change("복제", lambda: self.template.elements.extend(new))
            self.canvas.select([e.id for e in new])

    def delete_selected(self):
        ids = self.canvas.selected_ids()
        locked = [i for i in ids if self.template.element(i).locked]
        ids = [i for i in ids if i not in locked]
        if locked:
            QMessageBox.information(self, "삭제", "잠긴 요소는 삭제하지 않았습니다. 먼저 잠금을 해제하세요.")
        if not ids:
            return
        refs = [e for e in self.template.elements if getattr(e, "y_after", None) in ids]

        def fn():
            for e in refs:  # 참조하던 요소는 현재 위치에 고정
                lay_y = self.canvas.handles[e.id].rect().top() if e.id in self.canvas.handles else e.y
                e.y, e.y_after, e.y_gap = round(lay_y, 2), None, 0.0
            self.template.elements = [e for e in self.template.elements if e.id not in ids]
        self._change("삭제", fn)

    def toggle_lock(self):
        ids = self.canvas.selected_ids()
        if ids:
            def fn():
                for i in ids:
                    e = self.template.element(i)
                    e.locked = not e.locked
            self._change("잠금", fn)

    def align(self, mode: str):
        ids = [i for i in self.canvas.selected_ids() if not self.template.element(i).locked]
        if not ids:
            return
        rects = {i: self.canvas.handles[i].rect() for i in ids}
        if len(ids) == 1:
            ref = QRectF(0, 0, self.template.width_mm, self.template.height_mm)
        else:
            ref = rects[ids[0]]
        offs = {}
        for i, r in rects.items():
            dx = dy = 0.0
            if mode == "left":
                dx = ref.left() - r.left()
            elif mode == "right":
                dx = ref.right() - r.right()
            elif mode == "hcenter":
                dx = ref.center().x() - r.center().x()
            elif mode == "top":
                dy = ref.top() - r.top()
            elif mode == "bottom":
                dy = ref.bottom() - r.bottom()
            elif mode == "vcenter":
                dy = ref.center().y() - r.center().y()
            offs[i] = (dx, dy)
        self._change("정렬", lambda: self._apply_offsets(self.template, offs))

    def _view_opts(self):
        c = self.canvas
        c.show_grid, c.snap = self.chk_grid.isChecked(), self.chk_snap.isChecked()
        c.show_boxes, c.show_center = self.chk_boxes.isChecked(), self.chk_center.isChecked()
        c.viewport().update()

    # 속성 패널 -------------------------------------------------------------
    def _clear_props(self):
        while self.prop_layout.count():
            w = self.prop_layout.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._prop_widgets = {}

    def _spin(self, v, lo, hi, step=0.1, dec=2, suffix=""):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(dec)
        s.setSingleStep(step)
        s.setSuffix(suffix)
        s.setValue(v)
        s.setKeyboardTracking(False)
        return s

    def _build_props(self):
        self._clear_props()
        ids = self.canvas.selected_ids()
        t = self.template
        if len(ids) != 1:
            g = QGroupBox("라벨 규격")
            f = QFormLayout(g)
            fields = [("width_mm", "가로", self._spin(t.width_mm, 5, 500, 0.5, 2, " mm")),
                      ("height_mm", "세로", self._spin(t.height_mm, 5, 500, 0.5, 2, " mm")),
                      ("safe_margin_mm", "인쇄 안전영역", self._spin(t.safe_margin_mm, 0, 20, 0.1, 2, " mm")),
                      ("background", "배경색", QLineEdit(t.background)),
                      ("border_show", "테두리 인쇄", QCheckBox()),
                      ("border_width_mm", "테두리 굵기", self._spin(t.border_width_mm, 0.05, 3, 0.05, 2, " mm"))]
            fields[4][2].setChecked(t.border_show)
            for attr, label, w in fields:
                f.addRow(label, w)
                self._connect(w, None, attr)
            note = QLabel("요소를 클릭하면 그 요소의 속성이 여기에 나옵니다.\n방향키: 0.1mm 이동, Shift+방향키: 1mm 이동")
            note.setWordWrap(True)
            f.addRow(note)
            self.prop_layout.addWidget(g)
            self.prop_layout.addStretch(1)
            return
        e = t.element(ids[0])
        g = QGroupBox(f"{e.name or e.id} 속성")
        f = QFormLayout(g)
        rows: list[tuple[str, str, QWidget]] = [("name", "이름", QLineEdit(e.name))]
        if isinstance(e, TextElement):
            fonts_all = fonts.available_fonts()
            fb = QComboBox()
            fb.setEditable(True)
            fb.addItems(fonts_all)
            fb.setCurrentText(e.font)
            ab = QComboBox()
            for lbl, v in ALIGN:
                ab.addItem(lbl, v)
            ab.setCurrentIndex([v for _, v in ALIGN].index(e.align))
            vb = QComboBox()
            for lbl, v in VALIGN:
                vb.addItem(lbl, v)
            vb.setCurrentIndex([v for _, v in VALIGN].index(e.valign))
            mx = QSpinBox()
            mx.setRange(1, 20)
            mx.setValue(e.max_lines)
            rows += [("content", "내용({필드} 사용)", QLineEdit(e.content)),
                     ("x", "X (왼쪽)", self._spin(e.x, -50, 500, 0.1, 2, " mm")),
                     ("y" if not e.y_after else "y_gap", "Y (위)" if not e.y_after else f"'{e.y_after}' 아래 간격",
                      self._spin(e.y if not e.y_after else e.y_gap, -50, 500, 0.1, 2, " mm")),
                     ("w", "영역 폭", self._spin(e.w, 0.5, 500, 0.1, 2, " mm")),
                     ("h", "영역 높이", self._spin(e.h, 0.5, 500, 0.1, 2, " mm")),
                     ("font", "글꼴", fb),
                     ("size_pt", "크기", self._spin(e.size_pt, 2, 200, 0.5, 1, " pt")),
                     ("color", "색상", QLineEdit(e.color)),
                     ("align", "가로 정렬", ab),
                     ("valign", "세로 정렬", vb),
                     ("line_spacing", "행간(배수)", self._spin(e.line_spacing, 0.5, 4, 0.05, 2)),
                     ("letter_spacing_pt", "자간", self._spin(e.letter_spacing_pt, -5, 20, 0.05, 2, " pt")),
                     ("width_pct", "장평(가로 비율)", self._spin(e.width_pct, 50, 200, 1, 1, " %")),
                     ("wrap", "자동 줄바꿈", QCheckBox()),
                     ("max_lines", "최대 줄 수", mx),
                     ("first_line_indent", "첫 줄 들여쓰기", self._spin(e.first_line_indent, 0, 100, 0.1, 2, " mm")),
                     ("auto_tighten", "넘치면 자간 먼저 줄이기", QCheckBox()),
                     ("min_letter_spacing_pt", "자간 최소값", self._spin(e.min_letter_spacing_pt, -5, 0, 0.05, 2, " pt")),
                     ("auto_shrink", "넘치면 자동 축소(명시적 허용)", QCheckBox()),
                     ("min_size_pt", "자동 축소 최소 크기", self._spin(e.min_size_pt, 2, 200, 0.5, 1, " pt")),
                     ("stroke_pt", "글자 외곽선(0=없음)", self._spin(e.stroke_pt, 0, 3, 0.05, 2, " pt")),
                     ("locked", "위치 잠금", QCheckBox())]
            for attr, _l, w in rows:
                if isinstance(w, QCheckBox):
                    w.setChecked(getattr(e, attr))
        elif isinstance(e, BarcodeElement):
            fb = QComboBox()
            fb.setEditable(True)
            fb.addItems(fonts.available_fonts())
            fb.setCurrentText(e.digit_font)
            mag = e.width_mm / ean13.STD_WIDTH_MM
            std_h = ean13.STD_BAR_HEIGHT_MM * mag
            hnote = (f"바 높이 {e.bar_height_mm:.2f}mm(단축, 표준 {std_h:.2f}mm)" if e.bar_height_mm
                     else f"바 높이 {std_h:.2f}mm(표준 비율)")
            info = QLabel(f"배율 {mag * 100:.1f}% · X {ean13.STD_X_MM * mag:.3f}mm · {hnote}\n"
                          f"허용 너비 {ean13.STD_WIDTH_MM * 0.8:.2f}~{ean13.STD_WIDTH_MM * 2:.2f}mm. 바 높이를 0으로 두면 표준 비율 높이,\n"
                          "값을 넣으면 단축 바코드(경고 표시)입니다. 막대·간격·가드바·숫자 배치는 표준 엔진이 보호합니다.")
            info.setWordWrap(True)
            rows += [("x", "X (Quiet Zone 포함 왼쪽)", self._spin(e.x, -50, 500, 0.1, 2, " mm")),
                     ("y", "Y (막대 위)", self._spin(e.y, -50, 500, 0.1, 2, " mm")),
                     ("width_mm", "전체 너비(여백 포함)", self._spin(e.width_mm, ean13.STD_WIDTH_MM * 0.8, ean13.STD_WIDTH_MM * 2, 0.05, 2, " mm")),
                     ("bar_height_mm", "바 높이(0=표준, 가드바 제외)", self._spin(e.bar_height_mm or 0.0, 0, 50, 0.1, 2, " mm")),
                     ("digit_font", "고유번호 글꼴", fb),
                     ("digit_size_pt", "고유번호 크기", self._spin(e.digit_size_pt, 4, 20, 0.1, 1, " pt")),
                     ("locked", "위치 잠금", QCheckBox())]
            rows[-1][2].setChecked(e.locked)
            f.addRow(info)
        elif isinstance(e, ImageElement):
            rows += [("path", "파일", QLineEdit(e.path)),
                     ("x", "X", self._spin(e.x, -50, 500, 0.1, 2, " mm")),
                     ("y", "Y", self._spin(e.y, -50, 500, 0.1, 2, " mm")),
                     ("w", "폭", self._spin(e.w, 0.5, 500, 0.1, 2, " mm")),
                     ("h", "높이", self._spin(e.h, 0.5, 500, 0.1, 2, " mm")),
                     ("locked", "위치 잠금", QCheckBox())]
            rows[-1][2].setChecked(e.locked)
        elif isinstance(e, ShapeElement):
            sb = QComboBox()
            for lbl, v in SHAPE_LABELS:
                sb.addItem(lbl, v)
            sb.setCurrentIndex([v for _, v in SHAPE_LABELS].index(e.shape) if e.shape in [v for _, v in SHAPE_LABELS] else 0)
            rb = QComboBox()
            for lbl, v in ROLE_LABELS:
                rb.addItem(lbl, v)
            rb.setCurrentIndex([v for _, v in ROLE_LABELS].index(e.role) if e.role in [v for _, v in ROLE_LABELS] else 0)
            rows += [("shape", "모양", sb),
                     ("role", "용도", rb),
                     ("x", "X", self._spin(e.x, -50, 500, 0.1, 2, " mm")),
                     ("y", "Y", self._spin(e.y, -50, 500, 0.1, 2, " mm")),
                     ("w", "폭(선: 가로 길이)", self._spin(e.w, -500, 500, 0.1, 2, " mm")),
                     ("h", "높이(선: 세로 길이)", self._spin(e.h, -500, 500, 0.1, 2, " mm")),
                     ("radius", "모서리 반지름(택: 0=반원)", self._spin(e.radius, 0, 250, 0.1, 2, " mm")),
                     ("radius_y", "모서리 세로 반지름(0=같음)", self._spin(e.radius_y, 0, 250, 0.1, 2, " mm")),
                     ("stroke", "선 색(비우면 없음)", QLineEdit(e.stroke)),
                     ("stroke_width", "선 굵기", self._spin(e.stroke_width, 0, 10, 0.05, 2, " mm")),
                     ("dash", "점선(선 간격 mm, 비우면 실선)", QLineEdit(e.dash)),
                     ("fill", "채우기 색(비우면 없음)", QLineEdit(e.fill)),
                     ("locked", "위치 잠금", QCheckBox())]
            rows[-1][2].setChecked(e.locked)
            info = QLabel("재단선은 별색 'CutContour' 0.1mm 선으로 PDF·EPS·SVG에 들어가고 인쇄되지 않습니다(PNG에는 넣지 않음).")
            info.setWordWrap(True)
            f.addRow(info)
        for attr, label, w in rows:
            f.addRow(label, w)
            self._connect(w, e.id, attr)
        self.prop_layout.addWidget(g)
        self.prop_layout.addStretch(1)

    def _connect(self, w: QWidget, eid: str | None, attr: str):
        def setter(v):
            target = self.template if eid is None else self.template.element(eid)
            if getattr(target, attr) == v:
                return
            QTimer.singleShot(0, lambda: self._change(f"{attr} 변경", lambda: setattr(
                self.template if eid is None else self.template.element(eid), attr, v)))

        if isinstance(w, QDoubleSpinBox):
            w.valueChanged.connect(lambda v: setter(round(v, 3)))
        elif isinstance(w, QSpinBox):
            w.valueChanged.connect(setter)
        elif isinstance(w, QCheckBox):
            w.toggled.connect(setter)
        elif isinstance(w, QComboBox):
            if w.isEditable():
                w.currentTextChanged.connect(lambda s: setter(s) if s in fonts.registry() else None)
            else:
                w.currentIndexChanged.connect(lambda _i: setter(w.currentData()))
        elif isinstance(w, QLineEdit):
            w.editingFinished.connect(lambda: setter(w.text()))

    # 저장 ---------------------------------------------------------------
    def save(self):
        store = self.state.store
        if store.is_builtin(self.template.name) or self.template.is_default:
            QMessageBox.information(self, "기본 템플릿", "기본 템플릿은 덮어쓸 수 없습니다. 새 이름으로 저장합니다.")
            return self.save_as()
        try:
            store.save(self.template, overwrite=True)
        except TemplateStoreError as ex:
            QMessageBox.warning(self, "저장 실패", str(ex))
            return
        self.dirty = False
        self.state.templates_changed.emit()
        self.refresh()

    def save_as(self):
        base = self.template.name.replace("기본_", "") + "_수정"
        name, ok = QInputDialog.getText(self, "다른 이름으로 저장", "새 템플릿 이름", text=base)
        if not ok or not name.strip():
            return
        t = self.template.clone(name.strip())
        try:
            self.state.store.save(t)
        except TemplateStoreError as ex:
            QMessageBox.warning(self, "저장 실패", str(ex))
            return
        self.template = self.state.store.load(t.name)
        self.state.active_templates[self.kind] = t.name
        self.dirty = False
        self.state.templates_changed.emit()
        self.refresh()
