"""데이터 화면: 엑셀 불러오기, 열 매핑, 매칭 결과 표(모든 값 수정 가능)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSpinBox, QTableView, QTableWidget, QVBoxLayout,
                               QWidget)

from ..data.excel_io import load_workbook
from ..data.mapping import FIELDS, FieldSource, Mapping, auto_detect
from ..data.products import CHECK, ERROR, OK, products_from_sheet
from .state import AppState

EDIT_FIELDS = ["브랜드", "상품명", "상품코드", "한글색상", "영문색상", "사이즈", "판매가격", "바코드번호", "출력수량"]
COLS = ["선택", "상태"] + EDIT_FIELDS + ["엑셀 행", "EPS 파일", "오류·확인 내용"]
STATUS_COLOR = {OK: QColor("#E6F4EA"), CHECK: QColor("#FFF4D6"), ERROR: QColor("#FDE2E1")}
EDITED_COLOR = QColor("#DCEBFF")


class ProductModel(QAbstractTableModel):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        state.products_changed.connect(self._reset)

    def _reset(self):
        self.beginResetModel()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.state.products)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orient, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orient == Qt.Horizontal:
            return COLS[section]
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        c = COLS[index.column()]
        if c == "선택":
            f |= Qt.ItemIsUserCheckable
        if c in EDIT_FIELDS:
            f |= Qt.ItemIsEditable
        return f

    def data(self, index, role=Qt.DisplayRole):
        p = self.state.products[index.row()]
        c = COLS[index.column()]
        if role == Qt.CheckStateRole and c == "선택":
            return Qt.Checked if p.selected else Qt.Unchecked
        if role in (Qt.DisplayRole, Qt.EditRole):
            if c == "상태":
                return p.status
            if c in EDIT_FIELDS:
                if c == "출력수량" and role == Qt.DisplayRole and not p.get(c):
                    return "1"
                return p.get(c)
            if c == "엑셀 행":
                return p.row_number
            if c == "EPS 파일":
                return p.eps_file
            if c == "오류·확인 내용":
                return " / ".join(i.message for i in p.issues)
        if role == Qt.BackgroundRole:
            if c in EDIT_FIELDS and c in p.overrides:
                return QBrush(EDITED_COLOR)
            if c == "상태":
                return QBrush(STATUS_COLOR[p.status])
            if c in EDIT_FIELDS and any(i.field == c for i in p.issues):
                return QBrush(STATUS_COLOR[ERROR if any(i.field == c and i.level == ERROR for i in p.issues) else CHECK])
        if role == Qt.ToolTipRole:
            if c in EDIT_FIELDS and c in p.overrides:
                return f"수정함 (엑셀 원본: '{p.original.get(c, '')}')"
            if c == "오류·확인 내용":
                return "\n".join(f"[{i.level}] {i.message}" for i in p.issues)
        return None

    def setData(self, index, value, role=Qt.EditRole):
        p = self.state.products[index.row()]
        c = COLS[index.column()]
        if role == Qt.CheckStateRole and c == "선택":
            p.selected = Qt.CheckState(value) == Qt.Checked
            self.dataChanged.emit(index, index)
            return True
        if role == Qt.EditRole and c in EDIT_FIELDS:
            p.set(c, str(value).strip() if c in ("바코드번호", "판매가격", "출력수량") else str(value))
            self.state.revalidate()
            return True
        return False


class StatusFilter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.status = ""
        self.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.setFilterKeyColumn(-1)

    def set_status(self, s: str):
        self.status = s
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if self.status:
            idx = self.sourceModel().index(row, COLS.index("상태"), parent)
            if self.sourceModel().data(idx) != self.status:
                return False
        return super().filterAcceptsRow(row, parent)


class BulkEditDialog(QDialog):
    def __init__(self, parent, count: int):
        super().__init__(parent)
        self.setWindowTitle("선택 항목 일괄 수정")
        lay = QFormLayout(self)
        lay.addRow(QLabel(f"체크된 {count}개 상품의 값을 한꺼번에 바꿉니다."))
        self.field = QComboBox()
        self.field.addItems(EDIT_FIELDS)
        self.field.setCurrentText("판매가격")
        self.mode = QComboBox()
        self.mode.addItem("값 전체를 이 값으로", "set")
        self.mode.addItem("글자 찾아 바꾸기(예: '투엘라' 빼기)", "replace")
        self.value = QLineEdit()
        self.find = QLineEdit()
        self.find.setPlaceholderText("찾을 글자 (예: 투엘라)")
        self.repl = QLineEdit()
        self.repl.setPlaceholderText("바꿀 글자 (비우면 지움)")
        lay.addRow("항목", self.field)
        lay.addRow("방법", self.mode)
        lay.addRow("값", self.value)
        lay.addRow("찾을 글자", self.find)
        lay.addRow("바꿀 글자", self.repl)

        def sync(_i=0):
            rep = self.mode.currentData() == "replace"
            self.value.setEnabled(not rep)
            self.find.setEnabled(rep)
            self.repl.setEnabled(rep)
        self.mode.currentIndexChanged.connect(sync)
        sync()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)


class DataPage(QWidget):
    status_message = Signal(str)

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.setAcceptDrops(True)
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.btn_open = QPushButton("엑셀 불러오기…")
        self.btn_open.clicked.connect(self.open_dialog)
        self.file_label = QLabel("엑셀(XLSX, XLS, CSV) 파일을 선택하거나 이 화면으로 끌어 놓으세요.")
        self.sheet = QComboBox()
        self.sheet.currentTextChanged.connect(self._sheet_changed)
        self.header_row = QSpinBox()
        self.header_row.setRange(1, 1000)
        self.header_row.valueChanged.connect(self._header_changed)
        self.btn_eps = QPushButton("EPS 불러오기…")
        self.btn_eps.setToolTip("EPS 파일(여러 개)·ZIP을 고르거나, EPS 폴더를 이 화면에 끌어 놓으세요. 바코드를 판독해 번호로 연결합니다.")
        self.btn_eps.clicked.connect(self.open_eps_dialog)
        self.btn_eps_dir = QPushButton("EPS 폴더…")
        self.btn_eps_dir.clicked.connect(self.open_eps_folder)
        top.addWidget(self.btn_open)
        top.addWidget(self.btn_eps)
        top.addWidget(self.btn_eps_dir)
        top.addWidget(self.file_label, 1)
        top.addWidget(QLabel("시트"))
        top.addWidget(self.sheet)
        top.addWidget(QLabel("헤더 행"))
        top.addWidget(self.header_row)
        root.addLayout(top)

        # 열 매핑
        self.map_box = QGroupBox("열 연결(자동 인식 결과를 확인하고 필요하면 바꾸세요)")
        mb = QVBoxLayout(self.map_box)
        self.map_table = QTableWidget(len(FIELDS), 4)
        self.map_table.setHorizontalHeaderLabels(["필드", "연결 방식", "엑셀 열", "구분자 뒤 값만 사용"])
        self.map_table.verticalHeader().setVisible(False)
        self.map_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.map_table.setMaximumHeight(270)
        mb.addWidget(self.map_table)
        mrow = QHBoxLayout()
        b_apply = QPushButton("연결 적용")
        b_apply.clicked.connect(self.apply_mapping)
        b_save = QPushButton("연결 설정 저장…")
        b_save.clicked.connect(self.save_mapping)
        b_load = QPushButton("연결 설정 불러오기…")
        b_load.clicked.connect(self.load_mapping)
        for b in (b_apply, b_save, b_load):
            mrow.addWidget(b)
        mrow.addStretch(1)
        mb.addLayout(mrow)
        root.addWidget(self.map_box)

        # 필터 + 일괄 수정
        frow = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("검색(상품명, 품번, 색상, 바코드 …)")
        self.status_filter = QComboBox()
        self.status_filter.addItems(["전체 상태", OK, CHECK, ERROR])
        b_all = QPushButton("전체 체크")
        b_none = QPushButton("체크 해제")
        b_ok = QPushButton("정상만 체크")
        b_bulk = QPushButton("체크한 항목 일괄 수정…")
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none.clicked.connect(lambda: self._check_all(False))
        b_ok.clicked.connect(self._check_ok)
        b_bulk.clicked.connect(self.bulk_edit)
        b_en = QPushButton("영문색상 자동 변환")
        b_en.setToolTip("한글색상을 색상 사전으로 영문 색상으로 바꿉니다(예: 웜그레이 → WARM GRAY). 체크한 상품이 없으면 전체. 엑셀 원래 값은 보존됩니다.")
        b_en.clicked.connect(self.auto_english)
        b_brand = QPushButton("상품명에서 브랜드 분리…")
        b_brand.setToolTip("상품명 앞의 브랜드(예: 투엘라)를 '브랜드' 칸으로 옮깁니다. 바코드 스티커는 브랜드+상품명, 상품택은 상품명만 나옵니다.")
        b_brand.clicked.connect(self.split_brand)
        b_del = QPushButton("체크한 상품 삭제")
        b_del.setToolTip("체크한 상품을 이 작업 목록에서 뺍니다. 엑셀 원본 파일은 바뀌지 않습니다.")
        b_del.clicked.connect(self.delete_checked)
        b_clear = QPushButton("데이터 모두 지우기")
        b_clear.setToolTip("불러온 엑셀·EPS 데이터를 모두 비우고 새로 시작합니다. 원본 파일·템플릿·설정은 그대로입니다.")
        b_clear.clicked.connect(self.clear_all)
        frow.addWidget(self.search, 1)
        frow.addWidget(self.status_filter)
        for b in (b_all, b_none, b_ok, b_bulk, b_brand, b_en, b_del, b_clear):
            frow.addWidget(b)
        root.addLayout(frow)

        self.model = ProductModel(state)
        self.proxy = StatusFilter()
        self.proxy.setSourceModel(self.model)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.status_filter.currentTextChanged.connect(lambda s: self.proxy.set_status("" if s == "전체 상태" else s))
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.selectionModel().currentRowChanged.connect(self._row_changed)
        root.addWidget(self.table, 1)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        root.addWidget(self.detail)
        state.products_changed.connect(self._after_change)

    # 파일 ------------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        eps = []
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            if p.suffix.lower() in (".xls", ".xlsx", ".xlsm", ".csv"):
                self.open_file(p)
            elif p.is_dir() or p.suffix.lower() in (".eps", ".zip"):
                eps.append(p)
        if eps:
            self.load_eps(eps)

    # EPS -------------------------------------------------------------
    def open_eps_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "EPS 불러오기", "", "EPS·ZIP (*.eps *.zip)")
        if fs:
            self.load_eps([Path(f) for f in fs])

    def open_eps_folder(self):
        d = QFileDialog.getExistingDirectory(self, "EPS 폴더")
        if d:
            self.load_eps([Path(d)])

    def load_eps(self, paths, interactive: bool = True):
        from PySide6.QtWidgets import QApplication, QProgressDialog
        from ..data import eps_import

        if not self.state.products:
            QMessageBox.information(self, "EPS", "먼저 엑셀을 불러오세요. EPS 바코드는 엑셀 바코드번호와 연결합니다.")
            return None
        prog = QProgressDialog("EPS 판독 중…", "취소", 0, 1, self)
        prog.setMinimumDuration(300)

        def cb(i, n, name):
            prog.setMaximum(max(n, 1)); prog.setValue(i); prog.setLabelText(f"EPS 판독 중… {name}")
            QApplication.processEvents()
            return not prog.wasCanceled()
        try:
            scans = eps_import.scan(paths, cb)
        except eps_import.GhostscriptMissing as ex:
            prog.close()
            QMessageBox.warning(self, "Ghostscript 필요", f"{ex}\nhttps://ghostscript.com/releases/gsdnld.html 에서 64bit 버전을 설치한 뒤 다시 시도하세요.\n(엑셀만으로 만드는 기능은 Ghostscript 없이도 됩니다.)")
            return None
        prog.close()
        self.state.eps_scans = scans
        res = eps_import.match(self.state.products, scans)
        self.state.revalidate()
        if interactive:
            EpsResultDialog(self, scans, res).exec()
        return res

    def open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "엑셀 불러오기", "", "엑셀/CSV (*.xlsx *.xls *.xlsm *.csv)")
        if f:
            self.open_file(Path(f))

    def open_file(self, path: Path):
        try:
            wb = load_workbook(path)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.critical(self, "불러오기 실패", f"파일을 읽을 수 없습니다.\n{ex}")
            return
        self.state.workbook = wb
        self.file_label.setText(str(path))
        self.sheet.blockSignals(True)
        self.sheet.clear()
        self.sheet.addItems([s.name for s in wb.sheets])
        self.sheet.blockSignals(False)
        self._sheet_changed(wb.sheets[0].name, auto=True)
        warns = [w for s in wb.sheets for w in s.warnings]
        if warns:
            QMessageBox.warning(self, "주의", "\n".join(warns[:20]))

    def _sheet(self):
        return self.state.workbook.sheet(self.sheet.currentText()) if self.state.workbook else None

    def _sheet_changed(self, name: str, auto: bool = True):
        sh = self._sheet()
        if not sh:
            return
        self.state.sheet_name = sh.name
        self.header_row.blockSignals(True)
        self.header_row.setMaximum(max(1, len(sh.rows)))
        self.header_row.setValue(sh.guess_header_row() + 1)
        self.header_row.blockSignals(False)
        self._detect()

    def _header_changed(self, _v):
        self._detect()

    def _detect(self):
        sh = self._sheet()
        hr = self.header_row.value() - 1
        if not sh or hr >= len(sh.rows):
            return
        m = auto_detect(sh.rows[hr], sh.rows[hr + 1: hr + 51],
                        size_from_detail=getattr(self.state, "size_from_detail", False))
        m.header_row = hr
        m.sheet = sh.name
        self._show_mapping(m, sh.rows[hr])
        self.apply_mapping()

    def _show_mapping(self, m: Mapping, headers: list[str]):
        cols = [""] + [h for h in headers if h.strip()]
        sz = m.fields.get("사이즈")
        # 상세상품명에서 사이즈를 꺼낼 때 비교용 사이즈 열(화면에는 분리할 열만 보이므로 따로 보관)
        self._size_compare = (sz.column, sz.after_delimiter) if sz and sz.split_from and sz.column else None
        for r, f in enumerate(FIELDS):
            src = m.fields.get(f, FieldSource())
            self.map_table.setCellWidget(r, 0, QLabel(f))
            how = QComboBox()
            how.addItems(["열에서 읽기", "상세상품명에서 분리", "연결 안 함"])
            col = QComboBox()
            col.addItems(cols)
            delim = QLineEdit()
            if src.split_from:
                how.setCurrentIndex(1)
                col.setCurrentText(src.split_from)
            elif src.column:
                how.setCurrentIndex(0)
                col.setCurrentText(src.column)
                delim.setText(src.after_delimiter or "")
            else:
                how.setCurrentIndex(2)
            if f not in ("상품명", "상품코드", "한글색상", "사이즈"):
                how.model().item(1).setEnabled(False)
            self.map_table.setCellWidget(r, 1, how)
            self.map_table.setCellWidget(r, 2, col)
            self.map_table.setCellWidget(r, 3, delim)

    def current_mapping(self) -> Mapping:
        m = Mapping(sheet=self.sheet.currentText(), header_row=self.header_row.value() - 1)
        part = {"상품명": "name", "상품코드": "code", "한글색상": "color", "사이즈": "size"}
        for r, f in enumerate(FIELDS):
            how = self.map_table.cellWidget(r, 1).currentIndex()
            col = self.map_table.cellWidget(r, 2).currentText()
            delim = self.map_table.cellWidget(r, 3).text().strip() or None
            if how == 2 or not col:
                continue
            if how == 1:
                m.fields[f] = FieldSource(split_from=col, part=part[f])
                cmp_ = getattr(self, "_size_compare", None)
                if f == "사이즈" and cmp_:
                    m.fields[f].column, m.fields[f].after_delimiter = cmp_
            else:
                m.fields[f] = FieldSource(column=col, after_delimiter=delim)
        return m

    def apply_mapping(self):
        sh = self._sheet()
        if not sh:
            return
        m = self.current_mapping()
        if "바코드번호" not in m.fields:
            QMessageBox.warning(self, "연결 필요", "바코드번호 열을 연결해야 합니다.")
            return
        self.state.mapping = m
        old = {p.barcode: p for p in self.state.products}
        products = products_from_sheet(sh, m)
        unknown: list[str] = []
        if self.state.auto_english_color:
            from ..data.colors import apply_english
            _n, unknown = apply_english(products, self.state.color_dict())
        # 같은 바코드의 사용자 수정값은 유지한다
        for p in products:
            if p.barcode in old:
                for k, v in old[p.barcode].overrides.items():
                    p.set(k, v)
                p.eps_file = old[p.barcode].eps_file
        self.state.set_products(products)
        if unknown:
            self.status_message.emit(f"영문색상 자동 변환: 색상 사전에 없는 색 {', '.join(unknown)} → 엑셀 값 그대로 둠(설정의 색상 사전에 추가하세요)")

    def save_mapping(self):
        f, _ = QFileDialog.getSaveFileName(self, "연결 설정 저장", "열연결.json", "JSON (*.json)")
        if f:
            self.current_mapping().save(f)

    def load_mapping(self):
        f, _ = QFileDialog.getOpenFileName(self, "연결 설정 불러오기", "", "JSON (*.json)")
        if not f:
            return
        m = Mapping.load(f)
        sh = self._sheet()
        if sh:
            if m.sheet and m.sheet in [s.name for s in self.state.workbook.sheets]:
                self.sheet.setCurrentText(m.sheet)
                sh = self._sheet()
            self.header_row.blockSignals(True)
            self.header_row.setValue(m.header_row + 1)
            self.header_row.blockSignals(False)
            self._show_mapping(m, sh.rows[m.header_row])
            self.apply_mapping()

    # 표 ---------------------------------------------------------------
    def _row_changed(self, cur, _prev):
        if cur.isValid():
            src = self.proxy.mapToSource(cur)
            self.state.set_current(src.row())
            self._show_detail()

    def _show_detail(self):
        p = self.state.current
        if not p:
            self.detail.setText("")
            return
        lines = [f"엑셀 {p.row_number}행 · 상태: {p.status}"]
        lines += [f"[{i.level}] {i.message}" for i in p.issues]
        if p.overrides:
            lines.append("수정한 항목: " + ", ".join(f"{k}='{v}' (원본 '{p.original.get(k, '')}')" for k, v in p.overrides.items()))
        self.detail.setText("\n".join(lines))

    def _after_change(self):
        self.table.resizeColumnsToContents()
        self._show_detail()
        s = self.state.summary()
        self.status_message.emit(
            f"전체 {s['전체']} · 정상 {s[OK]} · 확인 필요 {s[CHECK]} · 오류 {s[ERROR]} · 전체 출력수량 {s['출력수량']}")

    def _check_all(self, on: bool):
        for p in self.state.products:
            p.selected = on
        self.model._reset()

    def _check_ok(self):
        for p in self.state.products:
            p.selected = p.status == OK
        self.model._reset()

    def auto_english(self, quiet: bool = False):
        from ..data.colors import apply_english
        targets = [p for p in self.state.products if p.selected] or list(self.state.products)
        if not targets:
            return
        n, unknown = apply_english(targets, self.state.color_dict())
        self.state.revalidate()
        msg = f"영문색상 {n}개를 바꿨습니다."
        if unknown:
            msg += f"\n색상 사전에 없어 바꾸지 않은 색: {', '.join(unknown)}\n파일 → 설정 → 색상 사전에서 추가하거나 표에서 직접 고치세요."
        self.status_message.emit(msg.replace("\n", " "))
        if unknown and not quiet:
            QMessageBox.information(self, "영문색상 자동 변환", msg)

    def delete_checked(self, confirm: bool = True):
        targets = [p for p in self.state.products if p.selected]
        if not targets:
            QMessageBox.information(self, "삭제", "먼저 삭제할 상품을 체크하세요.")
            return
        if confirm and QMessageBox.question(
                self, "체크한 상품 삭제",
                f"체크한 {len(targets)}개 상품을 작업 목록에서 뺄까요?\n엑셀 원본 파일은 바뀌지 않으며, 엑셀을 다시 불러오면 되살아납니다.") != QMessageBox.Yes:
            return
        n = self.state.remove_products(targets)
        self.status_message.emit(f"{n}개 상품을 목록에서 뺐습니다. 남은 상품 {len(self.state.products)}개.")

    def clear_all(self, confirm: bool = True):
        if not self.state.products and not self.state.workbook:
            return
        if confirm and QMessageBox.question(
                self, "데이터 모두 지우기",
                "불러온 데이터와 수정한 값을 모두 지우고 새로 시작할까요?\n엑셀·EPS 원본 파일, 템플릿, 설정은 그대로입니다.") != QMessageBox.Yes:
            return
        self.state.clear_all()
        self.file_label.setText("엑셀(XLSX, XLS, CSV) 파일을 선택하거나 이 화면으로 끌어 놓으세요.")
        self.sheet.blockSignals(True)
        self.sheet.clear()
        self.sheet.blockSignals(False)
        self.status_message.emit("데이터를 모두 지웠습니다. 엑셀을 불러오세요.")

    def split_brand(self, brand: str | None = None):
        from collections import Counter

        from PySide6.QtWidgets import QInputDialog

        from ..data.products import split_brand
        targets = [p for p in self.state.products if p.selected] or list(self.state.products)
        if not targets:
            return 0
        if brand is None:
            first = Counter(p.get("상품명").split(" ")[0] for p in targets if " " in p.get("상품명").strip())
            guess = first.most_common(1)[0][0] if first else ""
            brand, ok = QInputDialog.getText(self, "상품명에서 브랜드 분리",
                                             "상품명 앞에서 뺄 브랜드 글자를 확인하세요.\n이 글자로 시작하는 상품만 바뀝니다(체크한 상품이 없으면 전체).",
                                             text=guess)
            if not ok:
                return 0
        n = split_brand(targets, brand)
        self.state.revalidate()
        self.status_message.emit(f"브랜드 분리: {n}개 상품의 상품명 앞 '{brand.strip()}'을(를) 브랜드 칸으로 옮겼습니다. 원래 값은 보존됩니다.")
        return n

    def bulk_edit(self):
        targets = [p for p in self.state.products if p.selected]
        if not targets:
            QMessageBox.information(self, "일괄 수정", "먼저 바꿀 상품을 체크하세요.")
            return
        d = BulkEditDialog(self, len(targets))
        if d.exec() == QDialog.Accepted:
            f, v = d.field.currentText(), d.value.text().strip()
            if d.mode.currentData() == "replace":
                if f == "바코드번호":
                    QMessageBox.warning(self, "일괄 수정", "바코드번호는 찾아 바꾸기로 바꿀 수 없습니다.")
                    return
                from ..data.products import replace_text
                n = replace_text(targets, f, d.find.text(), d.repl.text())
                self.state.revalidate()
                self.status_message.emit(f"{f}: {n}개 상품에서 '{d.find.text()}'을(를) 바꿨습니다. 원래 값은 보존됩니다.")
                return
            if f == "바코드번호" and len(targets) > 1:
                QMessageBox.warning(self, "일괄 수정", "바코드번호는 여러 상품에 같은 값을 넣을 수 없습니다.")
                return
            for p in targets:
                p.set(f, v)
            self.state.revalidate()


class EpsResultDialog(QDialog):
    def __init__(self, parent, scans, res):
        super().__init__(parent)
        self.setWindowTitle("EPS 판독·매칭 결과")
        self.resize(1000, 520)
        lay = QVBoxLayout(self)
        n_codes = sum(len(s.barcodes) for s in scans)
        lay.addWidget(QLabel(f"EPS {len(scans)}개에서 바코드 {n_codes}개를 판독했습니다. 엑셀과 연결된 상품 {res.matched}개, "
                             f"EPS가 없는 상품 {len(res.products_without_eps)}개, 엑셀에 없는 EPS 바코드 {len(res.unmatched_codes)}개."))
        t = QTableWidget(0, 8)
        t.setHorizontalHeaderLabels(["EPS 파일", "판독 번호", "엑셀 행", "X-dimension", "배율", "바 높이", "여백", "문제"])
        rows_by_code = {}
        for p in parent.state.products:
            rows_by_code.setdefault(p.barcode, []).append(str(p.row_number))
        from PySide6.QtWidgets import QTableWidgetItem
        for s in scans:
            items = s.barcodes or [None]
            for b in items:
                r = t.rowCount()
                t.insertRow(r)
                if b is None:
                    vals = [s.display_name, "", "", "", "", "", "", " / ".join(s.errors)]
                else:
                    vals = [s.display_name, b.code, ", ".join(rows_by_code.get(b.code, [])) or "엑셀에 없음",
                            f"{b.x_dim_mm:.3f}mm" if b.x_dim_mm else "", f"{b.magnification * 100:.1f}%" if b.magnification else "",
                            f"{b.bar_height_mm:.2f}mm" if b.bar_height_mm else "", {True: "정상", False: "부족", None: ""}[b.quiet_zone_ok],
                            " / ".join(b.problems + ([f"같은 파일: {s.duplicate_file_of}"] if s.duplicate_file_of else []) + s.errors)]
                for c, v in enumerate(vals):
                    t.setItem(r, c, QTableWidgetItem(v))
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(t, 1)
        note = QLabel("측정값은 600dpi 렌더링 기준이며 약간의 오차가 있습니다. EPS 원본은 수정하지 않았습니다.")
        note.setStyleSheet("color:#666")
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
