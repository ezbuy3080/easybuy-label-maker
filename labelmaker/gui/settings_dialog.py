"""설정 화면: 기본 저장 폴더·출력 형식·해상도·모음 용지·기본 템플릿·Ghostscript 위치·자동 저장 간격.

값은 Windows 사용자 설정(QSettings)에 저장되며, 출력 규격(바코드 크기·Quiet Zone 등)은 여기서 바꿀 수 없다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..verify import reread

SETTINGS_REV = 2  # 2: 전체 모음 기본을 실제 크기(색상별 한 줄)로 변경
PAPER_CHOICES = [("실제 크기(색상별 한 줄, 용지 크기 무관)", "FIT"), ("A4 용지에 맞춰 배치", "A4"), ("A3 용지에 맞춰 배치", "A3")]

COLOR_BREAKS = [("색상 구분 없음", "none"), ("색상이 바뀌면 새 줄", "row"), ("색상이 바뀌면 새 페이지", "page")]


@dataclass
class AppSettings:
    out_dir: str = str(Path.home() / "Documents" / "EASYBUY_라벨")
    formats: list = field(default_factory=lambda: ["eps", "pdf", "svg", "png"])
    png_dpi: int = 600
    paper: str = "FIT"
    gap_mm: str = "3"
    color_break: str = "row"
    crop_marks: bool = True
    sticker_template: str = "기본_가로형_바코드스티커_80x40"
    tag_template: str = "기본_세로형_상품택"
    ghostscript: str = ""
    autosave_sec: int = 60
    auto_english_color: bool = True
    size_from_detail: bool = False  # 기본은 사이즈코드 열(사용자 선택 2026-12-17: 095가 아니라 95)
    png_cut_lines: bool = True
    cut_style: str = "spot"
    settings_rev: int = SETTINGS_REV

    @classmethod
    def load(cls, qs: QSettings) -> "AppSettings":
        s = cls()
        for f in fields(cls):
            v = qs.value(f"settings/{f.name}")
            if v is None:
                continue
            cur = getattr(s, f.name)
            try:
                if isinstance(cur, bool):
                    v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes")
                elif isinstance(cur, int):
                    v = int(v)
                elif isinstance(cur, list):
                    v = v if isinstance(v, list) else [x for x in str(v).split(",") if x]
                else:
                    v = str(v)
            except (TypeError, ValueError):
                continue
            setattr(s, f.name, v)
        try:
            saved_rev = int(qs.value("settings/settings_rev", 0))
        except (TypeError, ValueError):
            saved_rev = 0
        if saved_rev < SETTINGS_REV:
            # 이전 버전에서 저장된 A4/A3 기본값은 새 기본(실제 크기, 색상별 한 줄)으로 옮긴다.
            s.paper = "FIT"
            s.settings_rev = SETTINGS_REV
        return s

    def save(self, qs: QSettings) -> None:
        for k, v in asdict(self).items():
            qs.setValue(f"settings/{k}", v)
        qs.sync()

    def apply_runtime(self) -> None:
        reread.GS_OVERRIDE = self.ghostscript or None


class ColorDictDialog(QDialog):
    """사용자 색상 사전(한글 → 영문). 내장 사전보다 우선한다."""

    def __init__(self, parent: QWidget, path: Path):
        from ..data.colors import DEFAULT, load_user_dict
        super().__init__(parent)
        self.setWindowTitle("색상 사전")
        self.resize(560, 520)
        self.path = path
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("한글 색상 → 영문 색상. 여기 적은 값이 내장 사전보다 우선합니다.\n"
                             "낱말을 넣으면 조합에도 쓰입니다(예: '글로시' → GLOSSY 이면 글로시블랙 → GLOSSY BLACK).\n"
                             f"내장 사전 {len(DEFAULT)}개 낱말: 블랙, 화이트, 그레이, 네이비, 웜, 쿨, 네온, 라이트, 다크 …"))
        self.t = QTableWidget(0, 2)
        self.t.setHorizontalHeaderLabels(["한글 색상", "영문 색상"])
        self.t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for k, v in load_user_dict(path).items():
            self._add(k, v)
        lay.addWidget(self.t, 1)
        row = QHBoxLayout()
        b_add = QPushButton("줄 추가")
        b_add.clicked.connect(lambda: self._add("", ""))
        b_del = QPushButton("선택 줄 삭제")
        b_del.clicked.connect(lambda: [self.t.removeRow(r) for r in sorted({i.row() for i in self.t.selectedIndexes()}, reverse=True)])
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _add(self, k: str, v: str):
        r = self.t.rowCount()
        self.t.insertRow(r)
        self.t.setItem(r, 0, QTableWidgetItem(k))
        self.t.setItem(r, 1, QTableWidgetItem(v))

    def entries(self) -> dict[str, str]:
        out = {}
        for r in range(self.t.rowCount()):
            k = (self.t.item(r, 0).text() if self.t.item(r, 0) else "").strip()
            v = (self.t.item(r, 1).text() if self.t.item(r, 1) else "").strip().upper()
            if k and v:
                out[k] = v
        return out

    def _save(self):
        from ..data.colors import save_user_dict
        save_user_dict(self.path, self.entries())
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget, s: AppSettings, template_names: dict[str, list[str]],
                 color_dict_path: Path | None = None):
        super().__init__(parent)
        self.setWindowTitle("설정")
        self.resize(620, 420)
        self.s = s
        f = QFormLayout(self)
        self.out = QLineEdit(s.out_dir)
        b = QPushButton("찾아보기…")
        b.clicked.connect(self._browse_out)
        row = QHBoxLayout()
        row.addWidget(self.out, 1)
        row.addWidget(b)
        f.addRow("기본 저장 폴더", row)
        fr = QHBoxLayout()
        self.fmt = {}
        for k in ("eps", "pdf", "svg", "png"):
            c = QCheckBox(k.upper())
            c.setChecked(k in s.formats)
            self.fmt[k] = c
            fr.addWidget(c)
        fr.addStretch(1)
        f.addRow("기본 파일 형식", fr)
        self.dpi = QComboBox()
        self.dpi.addItems(["300", "600", "1200"])
        self.dpi.setCurrentText(str(s.png_dpi))
        f.addRow("PNG 해상도(dpi)", self.dpi)
        self.png_cut = QCheckBox("PNG에 택 모양·펀칭 선(회색) 표시")
        self.png_cut.setChecked(s.png_cut_lines)
        f.addRow("", self.png_cut)
        self.cut_style = QComboBox()
        self.cut_style.addItem("재단선(별색 CutContour, 인쇄 안 됨)", "spot")
        self.cut_style.addItem("회색 인쇄선(종이에 인쇄됨)", "print")
        self.cut_style.setCurrentIndex(1 if s.cut_style == "print" else 0)
        f.addRow("EPS·PDF·SVG 택 모양 선", self.cut_style)
        self.paper = QComboBox()
        for lbl, v in PAPER_CHOICES:
            self.paper.addItem(lbl, v)
        self.paper.setCurrentIndex(max(0, self.paper.findData(s.paper)))
        f.addRow("전체 모음 용지", self.paper)
        self.gap = QComboBox()
        self.gap.addItems(["2", "3", "5", "0"])
        self.gap.setCurrentText(s.gap_mm)
        f.addRow("전체 모음 라벨 간격(mm)", self.gap)
        self.cb = QComboBox()
        for lbl, v in COLOR_BREAKS:
            self.cb.addItem(lbl, v)
        self.cb.setCurrentIndex([v for _, v in COLOR_BREAKS].index(s.color_break) if s.color_break in [v for _, v in COLOR_BREAKS] else 1)
        f.addRow("전체 모음 색상 구분", self.cb)
        self.crop = QCheckBox("재단선 표시")
        self.crop.setChecked(s.crop_marks)
        f.addRow("", self.crop)
        self.tpl = {}
        for kind, label, cur in (("sticker", "기본 바코드스티커 템플릿", s.sticker_template), ("tag", "기본 상품택 템플릿", s.tag_template)):
            c = QComboBox()
            c.addItems(template_names.get(kind, []))
            if cur in template_names.get(kind, []):
                c.setCurrentText(cur)
            self.tpl[kind] = c
            f.addRow(label, c)
        self.gs = QLineEdit(s.ghostscript)
        self.gs.setPlaceholderText("비워 두면 자동으로 찾습니다 (예: C:\\Program Files\\gs\\gs10.04.0\\bin\\gswin64c.exe)")
        bg = QPushButton("찾아보기…")
        bg.clicked.connect(self._browse_gs)
        row2 = QHBoxLayout()
        row2.addWidget(self.gs, 1)
        row2.addWidget(bg)
        f.addRow("Ghostscript 위치", row2)
        found = reread.find_ghostscript()
        self.gs_info = QLabel(f"현재 사용: {found}" if found else "Ghostscript를 찾지 못했습니다. EPS 불러오기·EPS 재판독은 '미검증'으로 표시됩니다.")
        self.gs_info.setWordWrap(True)
        f.addRow("", self.gs_info)
        self.auto_en = QCheckBox("엑셀을 불러올 때 영문색상을 한글색상에서 자동 변환 (예: 웜그레이 → WARM GRAY)")
        self.auto_en.setChecked(s.auto_english_color)
        f.addRow("영문색상", self.auto_en)
        self.size_detail = QCheckBox("사이즈를 사이즈(코드) 열 대신 상세상품명 끝에서 가져오기 (예: '…(M8ST25) 네이비 110' → 110)")
        self.size_detail.setChecked(s.size_from_detail)
        self.size_detail.setToolTip("상세상품명 열이 있는 엑셀에만 적용됩니다. 사이즈 열과 값이 다르면 '확인 필요'로 표시합니다.\n"
                                    "다음에 엑셀을 불러오거나 시트·헤더 행을 바꿀 때 적용되며, 데이터 화면의 열 연결에서 언제든 바꿀 수 있습니다.")
        f.addRow("사이즈", self.size_detail)
        if color_dict_path is not None:
            bd = QPushButton("색상 사전 편집…")
            bd.clicked.connect(lambda: ColorDictDialog(self, color_dict_path).exec())
            f.addRow("", bd)
        self.auto = QSpinBox()
        self.auto.setRange(0, 3600)
        self.auto.setSuffix(" 초 (0 = 끔)")
        self.auto.setValue(s.autosave_sec)
        f.addRow("자동 저장 간격", self.auto)
        note = QLabel("바코드 크기·Quiet Zone·가드바 등 표준 규격은 설정에서 바꿀 수 없습니다.")
        note.setStyleSheet("color:#666")
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "기본 저장 폴더", self.out.text())
        if d:
            self.out.setText(d)

    def _browse_gs(self):
        p, _ = QFileDialog.getOpenFileName(self, "Ghostscript 실행 파일", "", "실행 파일 (gswin64c.exe gswin32c.exe gs*)")
        if p:
            self.gs.setText(p)

    def result_settings(self) -> AppSettings:
        return AppSettings(out_dir=self.out.text().strip(), formats=[k for k, c in self.fmt.items() if c.isChecked()] or ["pdf"],
                           png_dpi=int(self.dpi.currentText()), paper=self.paper.currentData(), gap_mm=self.gap.currentText(),
                           color_break=self.cb.currentData(), crop_marks=self.crop.isChecked(),
                           sticker_template=self.tpl["sticker"].currentText() or self.s.sticker_template,
                           tag_template=self.tpl["tag"].currentText() or self.s.tag_template,
                           ghostscript=self.gs.text().strip(), autosave_sec=self.auto.value(),
                           auto_english_color=self.auto_en.isChecked(), size_from_detail=self.size_detail.isChecked(),
                           png_cut_lines=self.png_cut.isChecked(),
                           cut_style=self.cut_style.currentData())
