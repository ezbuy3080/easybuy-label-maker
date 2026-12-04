"""엑셀(XLS/XLSX)·CSV 불러오기.

모든 셀을 문자열로 읽어 앞자리 0, 지수 표기, 원본 표기 손실을 막는다.
원본 파일은 읽기만 하고 수정하지 않는다.
"""
from __future__ import annotations

import csv
import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Sheet:
    name: str
    rows: list[list[str]]  # 원본 그대로의 모든 행(0부터)
    warnings: list[str] = field(default_factory=list)

    def guess_header_row(self) -> int:
        """비어 있지 않은 문자열 칸이 가장 많은 앞쪽 행을 헤더로 추정(0부터). 사용자가 바꿀 수 있다."""
        best, best_score = 0, -1
        for i, row in enumerate(self.rows[:30]):
            score = sum(1 for c in row if c.strip() and not c.strip().replace(".", "").isdigit())
            if score > best_score:
                best, best_score = i, score
        return best


@dataclass
class Workbook:
    path: Path
    sheets: list[Sheet]

    def sheet(self, name: str | None = None) -> Sheet:
        if name is None:
            return self.sheets[0]
        for s in self.sheets:
            if s.name == name:
                return s
        raise KeyError(f"시트를 찾을 수 없습니다: {name}")


def _num_to_str(v: float) -> str:
    if float(v).is_integer():
        return str(int(v))
    return repr(v)


def _load_xls(path: Path) -> list[Sheet]:
    import xlrd

    book = xlrd.open_workbook(str(path), on_demand=True)
    sheets = []
    for sh in book.sheets():
        rows, warnings = [], []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_NUMBER:
                    s = _num_to_str(cell.value)
                    if len(s) > 15:
                        warnings.append(f"{r + 1}행 {c + 1}열: 숫자 형식의 긴 번호는 정밀도가 손실될 수 있습니다. 텍스트 형식을 권장합니다.")
                    row.append(s)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    row.append("TRUE" if cell.value else "FALSE")
                elif cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(xlrd.xldate_as_datetime(cell.value, book.datemode).isoformat(sep=" "))
                    except Exception:
                        row.append(_num_to_str(cell.value))
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append("")
                else:
                    row.append(str(cell.value))
            rows.append(row)
        sheets.append(Sheet(sh.name, rows, warnings))
    return sheets


def _load_xlsx(path: Path) -> list[Sheet]:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    sheets = []
    for ws in wb.worksheets:
        rows, warnings = [], []
        for r, values in enumerate(ws.iter_rows(values_only=True)):
            row = []
            for c, v in enumerate(values):
                if v is None:
                    row.append("")
                elif isinstance(v, bool):
                    row.append("TRUE" if v else "FALSE")
                elif isinstance(v, (int, float)):
                    s = _num_to_str(v)
                    if len(s) > 15:
                        warnings.append(f"{r + 1}행 {c + 1}열: 숫자 형식의 긴 번호는 정밀도가 손실될 수 있습니다.")
                    row.append(s)
                elif isinstance(v, (_dt.datetime, _dt.date)):
                    row.append(v.isoformat())
                else:
                    row.append(str(v))
            rows.append(row)
        sheets.append(Sheet(ws.title, rows, warnings))
    wb.close()
    return sheets


def _load_csv(path: Path) -> list[Sheet]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("CSV 인코딩을 인식할 수 없습니다(UTF-8 또는 CP949).")
    rows = [list(r) for r in csv.reader(text.splitlines())]
    return [Sheet(path.stem, rows)]


def load_workbook(path: str | Path) -> Workbook:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".xls":
        sheets = _load_xls(p)
    elif ext in (".xlsx", ".xlsm"):
        sheets = _load_xlsx(p)
    elif ext == ".csv":
        sheets = _load_csv(p)
    else:
        raise ValueError(f"지원하지 않는 파일 형식입니다: {ext}")
    # 열 수 맞추기
    for s in sheets:
        width = max((len(r) for r in s.rows), default=0)
        s.rows = [r + [""] * (width - len(r)) for r in s.rows]
    return Workbook(p, sheets)
