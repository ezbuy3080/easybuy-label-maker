"""일괄 생성 화면: 출력 유형·형식·대상 선택, 진행률·취소, 결과 표, 보고서."""
from __future__ import annotations

import datetime as _dt
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QProgressBar, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..data.products import ERROR, OK
from ..output.batch import BatchOptions, KIND_FOLDER, generate, write_collections, write_report
from ..output.sheet import SheetOptions
from .settings_dialog import PAPER_CHOICES
from .state import KIND_LABEL, AppState


class Worker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(list)

    def __init__(self, products, templates, out, opts, sheet_opts=None):
        super().__init__()
        self.products, self.templates, self.out, self.opts = products, templates, out, opts
        self.sheet_opts = sheet_opts
        self.cancel = False
        self.sheet_paths = []
        self.sheet_error = ""

    def run(self):
        def cb(done, total, msg):
            self.progress.emit(done, total, msg)
            return not self.cancel
        recs = generate(self.products, self.templates, self.out, self.opts, cb)
        if self.sheet_opts is not None and not self.cancel:
            try:
                self.progress.emit(1, 1, "전체 모음 페이지 만드는 중…")
                self.sheet_paths = write_collections(recs, self.templates, self.out, self.sheet_opts)
            except Exception as ex:  # noqa: BLE001
                self.sheet_error = str(ex)
        self.finished.emit(recs)


class BatchPage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.thread: QThread | None = None
        self.worker: Worker | None = None
        root = QVBoxLayout(self)

        g = QGroupBox("출력 설정")
        gl = QVBoxLayout(g)
        r1 = QHBoxLayout()
        self.chk_sticker = QCheckBox("바코드스티커")
        self.chk_tag = QCheckBox("상품택")
        self.chk_sticker.setChecked(True)
        self.chk_tag.setChecked(True)
        self.tpl_label = QLabel()
        r1.addWidget(QLabel("출력 유형:"))
        r1.addWidget(self.chk_sticker)
        r1.addWidget(self.chk_tag)
        r1.addWidget(self.tpl_label, 1)
        gl.addLayout(r1)
        r2 = QHBoxLayout()
        self.fmt = {f: QCheckBox(f.upper()) for f in ("eps", "pdf", "svg", "png")}
        r2.addWidget(QLabel("파일 형식:"))
        for c in self.fmt.values():
            c.setChecked(True)
            r2.addWidget(c)
        self.dpi = QComboBox()
        self.dpi.addItems(["300", "600", "1200"])
        self.dpi.setCurrentText("600")
        r2.addWidget(QLabel("  PNG 해상도(dpi)"))
        r2.addWidget(self.dpi)
        self.png_cut = QCheckBox("PNG에 택 모양·펀칭 선 표시")
        self.png_cut.setChecked(True)
        self.png_cut.setToolTip("재단선(택 외곽선, 끈 구멍)을 PNG 이미지에 회색 선으로 함께 그립니다. PDF·EPS·SVG에는 항상 별색 재단선으로 들어갑니다.")
        r2.addWidget(self.png_cut)
        self.cut_style = QComboBox()
        self.cut_style.addItem("EPS·PDF·SVG 택 모양: 재단선(별색, 인쇄 안 됨)", "spot")
        self.cut_style.addItem("EPS·PDF·SVG 택 모양: 회색 인쇄선", "print")
        self.cut_style.setToolTip("재단선: 커팅기용 별색 CutContour 선(종이에 찍히지 않음). 회색 인쇄선: 택 모양이 종이에 실제로 인쇄됩니다.")
        r2.addWidget(self.cut_style)
        r2.addStretch(1)
        gl.addLayout(r2)
        r3 = QHBoxLayout()
        self.scope = QComboBox()
        self.scope.addItems(["체크한 상품", "정상 상품 전체", "전체 상품"])
        r3.addWidget(QLabel("대상:"))
        r3.addWidget(self.scope)
        r3.addWidget(QLabel("  저장 폴더"))
        self.out = QLineEdit(str(Path.home() / "Documents" / "EASYBUY_라벨"))
        b_browse = QPushButton("찾아보기…")
        b_browse.clicked.connect(self._browse)
        r3.addWidget(self.out, 1)
        r3.addWidget(b_browse)
        gl.addLayout(r3)
        r6 = QHBoxLayout()
        self.chk_sheet = QCheckBox("전체 모음도 만들기(위에서 고른 형식으로, 출력수량만큼 반복, 원래 크기)")
        self.chk_sheet.setChecked(True)
        self.paper = QComboBox()
        for lbl, v in PAPER_CHOICES:
            self.paper.addItem(lbl, v)
        self.landscape = QCheckBox("가로 방향")
        self.gap = QComboBox()
        self.gap.addItems(["2", "3", "5", "0"])
        self.gap.setCurrentText("3")
        self.color_break = QComboBox()
        self.color_break.addItem("색상 구분 없음", "none")
        self.color_break.addItem("색상이 바뀌면 새 줄", "row")
        self.color_break.addItem("색상이 바뀌면 새 페이지", "page")
        self.color_break.setCurrentIndex(1)
        self.crop = QCheckBox("재단선")
        self.crop.setChecked(True)
        for wdg in (self.chk_sheet, QLabel("용지"), self.paper, self.landscape, QLabel("라벨 간격(mm)"), self.gap, self.color_break, self.crop):
            r6.addWidget(wdg)
        r6.addStretch(1)
        self.paper.currentIndexChanged.connect(self._paper_changed)
        self._paper_changed()
        gl.addLayout(r6)
        r4 = QHBoxLayout()
        self.job = QLineEdit(_dt.datetime.now().strftime("작업_%Y%m%d_%H%M"))
        r4.addWidget(QLabel("작업 이름(하위 폴더)"))
        r4.addWidget(self.job, 1)
        gl.addLayout(r4)
        root.addWidget(g)

        r5 = QHBoxLayout()
        self.btn_run = QPushButton("생성 시작")
        self.btn_run.setMinimumHeight(36)
        self.btn_run.clicked.connect(self.run)
        self.btn_cancel = QPushButton("취소")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_open = QPushButton("결과 폴더 열기")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_folder)
        r5.addWidget(self.btn_run)
        r5.addWidget(self.btn_cancel)
        r5.addWidget(self.btn_open)
        root.addLayout(r5)
        self.bar = QProgressBar()
        root.addWidget(self.bar)
        self.msg = QLabel("엑셀을 불러오고 데이터를 확인한 뒤 생성하세요. 오류가 있는 상품은 출력하지 않습니다.")
        self.msg.setWordWrap(True)
        root.addWidget(self.msg)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["엑셀 행", "유형", "결과", "바코드번호", "검증", "오류 내용"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)
        note = QLabel("안내: 소프트웨어 판독 성공은 실제 인쇄 품질 인증이 아닙니다. 생산 전에 시험 인쇄 후 바코드 검증기나 스캐너로 확인하세요.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#666")
        root.addWidget(note)
        self.last_dir: Path | None = None

    def _paper_changed(self, *_):
        # 실제 크기는 용지와 상관없이 색상(품번+색상)마다 한 줄이므로 방향·색상 구분 선택이 필요 없다.
        fit = self.paper.currentData() == "FIT"
        self.landscape.setEnabled(not fit)
        self.color_break.setEnabled(not fit)
        self.paper.setToolTip("색상마다 한 줄에 모든 사이즈를 나란히 놓고, 용지 크기를 내용에 맞춥니다." if fit
                              else "고른 용지 안에 배치합니다. 한 색상의 사이즈가 많으면 다음 줄로 넘어갈 수 있습니다.")

    def apply_settings(self, s):
        """설정 화면의 기본값을 반영(이번 작업에서 화면에서 바꾼 값은 다음 설정 저장 때까지 유지)."""
        self.out.setText(s.out_dir)
        for k, c in self.fmt.items():
            c.setChecked(k in s.formats)
        self.dpi.setCurrentText(str(s.png_dpi))
        i = self.paper.findData(s.paper)
        if i >= 0:
            self.paper.setCurrentIndex(i)
        self.gap.setCurrentText(s.gap_mm)
        i = self.color_break.findData(s.color_break)
        if i >= 0:
            self.color_break.setCurrentIndex(i)
        self.crop.setChecked(s.crop_marks)
        self.png_cut.setChecked(s.png_cut_lines)
        i = self.cut_style.findData(s.cut_style)
        if i >= 0:
            self.cut_style.setCurrentIndex(i)

    def showEvent(self, e):
        super().showEvent(e)
        a = self.state.active_templates
        self.tpl_label.setText(f"  사용 템플릿: 스티커 '{a['sticker']}', 상품택 '{a['tag']}' (디자인 편집에서 변경)")

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "저장 폴더", self.out.text())
        if d:
            self.out.setText(d)

    def _targets(self):
        ps = self.state.products
        s = self.scope.currentText()
        if s == "체크한 상품":
            chosen = [p for p in ps if p.selected]
        elif s == "정상 상품 전체":
            chosen = [p for p in ps if p.status == OK]
        else:
            chosen = list(ps)
        return chosen

    def run(self):
        if not self.state.products:
            QMessageBox.information(self, "일괄 생성", "먼저 데이터 화면에서 엑셀을 불러오세요.")
            return
        kinds = [k for k, c in (("sticker", self.chk_sticker), ("tag", self.chk_tag)) if c.isChecked()]
        fmts = tuple(f for f, c in self.fmt.items() if c.isChecked())
        if not kinds or not fmts:
            QMessageBox.information(self, "일괄 생성", "출력 유형과 파일 형식을 하나 이상 고르세요.")
            return
        targets = self._targets()
        if not targets:
            QMessageBox.information(self, "일괄 생성", "대상 상품이 없습니다.")
            return
        errs = sum(1 for p in targets if p.status == ERROR)
        if errs:
            QMessageBox.information(self, "일괄 생성", f"대상 중 {errs}개는 데이터 오류가 있어 출력되지 않고 보고서에 기록됩니다.")
        # generate()는 selected 표시를 보므로 대상만 표시한 복사본 목록을 넘긴다
        import copy
        work = []
        for p in targets:
            q = copy.copy(p)
            q.selected = True
            work.append(q)
        out = Path(self.out.text()) / self.job.text().strip()
        self.last_dir = out
        templates = {k: self.state.template(k) for k in kinds}
        opts = BatchOptions(formats=fmts, png_dpi=int(self.dpi.currentText()), png_cut_lines=self.png_cut.isChecked(),
                            cut_style=self.cut_style.currentData())
        self.thread = QThread(self)
        sheet_opts = None
        if self.chk_sheet.isChecked():
            g = float(self.gap.currentText())
            sheet_opts = SheetOptions(paper=self.paper.currentData(), landscape=self.landscape.isChecked(),
                                      gap_x=g, gap_y=g, crop_marks=self.crop.isChecked(),
                                      color_break=self.color_break.currentData(), formats=fmts,
                                      png_dpi=int(self.dpi.currentText()), png_cut_lines=self.png_cut.isChecked(),
                            cut_style=self.cut_style.currentData())
        self.worker = Worker(work, templates, out, opts, sheet_opts)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._progress)
        self.worker.finished.connect(self._done)
        self.worker.finished.connect(self.thread.quit)
        self.btn_run.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.table.setRowCount(0)
        self.thread.start()

    def _cancel(self):
        if self.worker:
            self.worker.cancel = True
            self.msg.setText("취소 중… 지금 처리 중인 상품까지만 저장합니다.")

    def _progress(self, done, total, msg):
        self.bar.setMaximum(max(total, 1))
        self.bar.setValue(done)
        self.msg.setText(f"{done} / {total} · {msg}")

    def _done(self, recs):
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        ok = sum(r.status == "출력 완료" for r in recs)
        blocked = sum(r.status == "출력 차단" for r in recs)
        failed = sum(r.status == "실패" for r in recs)
        report = None
        try:
            src = self.state.workbook.path.name if self.state.workbook else ""
            report = write_report(self.state.products, recs, self.last_dir / "매칭결과" / "매칭_오류_보고서.xlsx", src)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.warning(self, "보고서", f"보고서를 저장하지 못했습니다: {ex}")
        cancelled = self.worker.cancel if self.worker else False
        extra = ""
        if self.worker and self.worker.sheet_paths:
            extra = " · 전체 모음 " + ", ".join(p.name for p in self.worker.sheet_paths)
        if self.worker and self.worker.sheet_error:
            extra = f" · 전체 모음 실패: {self.worker.sheet_error}"
        self.msg.setText(f"{'취소됨 · ' if cancelled else ''}출력 완료 {ok} · 출력 차단 {blocked} · 실패 {failed}"
                         + (f" · 보고서: {report}" if report else "") + extra)
        self.state.history.append({"at": _dt.datetime.now().isoformat(timespec="seconds"), "out_dir": str(self.last_dir),
                                   "ok": ok, "blocked": blocked, "failed": failed})
        self.table.setRowCount(len(recs))
        for i, r in enumerate(recs):
            vals = [str(r.product.row_number), KIND_FOLDER.get(r.kind, r.kind), r.status, r.product.barcode,
                    " / ".join(f"{c.name}:{c.result}" for c in r.checks), " / ".join(r.errors)]
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        self.btn_open.setEnabled(True)

    def _open_folder(self):
        if self.last_dir and self.last_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_dir)))
