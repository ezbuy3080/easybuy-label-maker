"""일괄 생성: 상품 × 출력 유형 × 파일 형식, 파일명·폴더 규칙, 출력 전 검증, 결과 보고서."""
from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..data.products import ERROR, Product
from ..layout.engine import DisplayList, render_label
from ..layout.template import Template
from ..render import qt_render, vector
from ..verify import reread

KIND_FOLDER = {"sticker": "바코드스티커", "tag": "상품택"}
DEFAULT_NAME_PATTERN = ["상품코드", "상품명", "영문색상", "사이즈", "바코드번호"]
_FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_part(s: str) -> str:
    s = _FORBIDDEN.sub("", s)
    s = re.sub(r"\s+", "", s)
    return s.strip(".") or "_"


def file_stem(p: Product, pattern: list[str] = DEFAULT_NAME_PATTERN) -> str:
    return "_".join(safe_part(p.get(f)) for f in pattern if p.get(f))


def unique_path(path: Path) -> Path:
    """같은 이름 파일이 있으면 덮어쓰지 않고 _2, _3 … 을 붙인다."""
    if not path.exists():
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not cand.exists():
            return cand
        n += 1


@dataclass
class OutputRecord:
    product: Product
    kind: str
    status: str  # 출력 완료 | 출력 차단 | 실패
    files: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    checks: list[reread.CheckResult] = field(default_factory=list)


@dataclass
class BatchOptions:
    formats: tuple[str, ...] = ("eps", "pdf", "svg", "png")
    png_dpi: int = 600
    name_pattern: list[str] = field(default_factory=lambda: list(DEFAULT_NAME_PATTERN))
    verify_files: bool = True  # 저장한 PNG/PDF/SVG/EPS 재판독
    png_cut_lines: bool = True  # PNG에 택 모양·펀칭(재단선)을 회색 선으로 표시
    cut_style: str = "spot"  # PDF·EPS·SVG 재단선: spot=별색 CutContour(인쇄 안 됨) | print=회색 인쇄선


def preflight(t: Template, p: Product) -> tuple[DisplayList, list[str]]:
    """출력 전 검사. 오류 목록이 비어 있어야 출력한다."""
    errors = [f"[데이터] {i.message}" for i in p.issues if i.level == ERROR]
    dl = render_label(t, p.values())
    errors += [i.message for i in dl.issues if i.level == "오류"]
    return dl, errors


def generate(products: list[Product], templates: dict[str, Template], out_dir: str | Path,
             opts: BatchOptions | None = None,
             progress: Callable[[int, int, str], bool] | None = None) -> list[OutputRecord]:
    """templates: {'sticker': Template, 'tag': Template} 중 출력할 것만.
    progress(done, total, msg)가 False를 돌려주면 취소한다."""
    opts = opts or BatchOptions()
    out = Path(out_dir)
    records: list[OutputRecord] = []
    jobs = [(p, k, t) for p in products if p.selected for k, t in templates.items()]
    total = len(jobs)
    for n, (p, kind, t) in enumerate(jobs):
        if progress and progress(n, total, f"{p.get('상품코드')} {p.get('한글색상')} {p.get('사이즈')}") is False:
            break
        rec = OutputRecord(p, kind, "출력 차단")
        records.append(rec)
        try:
            dl, errors = preflight(t, p)
            if errors:
                rec.errors = errors
                continue
            rec.checks += reread.check_structure(dl)
            rec.checks.append(reread.reread_displaylist(dl, 600))
            if any(c.result == reread.FAIL for c in rec.checks):
                rec.errors = [f"[검증] {c.name}: {c.detail}" for c in rec.checks if c.result == reread.FAIL]
                continue
            stem = file_stem(p, opts.name_pattern)
            base = out / KIND_FOLDER.get(t.kind, t.kind) / safe_part(p.get("상품코드") or "미분류")
            title = stem
            if opts.cut_style == "print":
                from ..layout.engine import cut_as_print
                vdl = cut_as_print(dl)
            else:
                vdl = dl
            for fmt in opts.formats:
                d = base / fmt.upper()
                d.mkdir(parents=True, exist_ok=True)
                path = unique_path(d / f"{stem}.{fmt}")
                if fmt == "pdf":
                    vector.write_pdf(vdl, path, title)
                    if opts.verify_files:
                        rec.checks.append(reread.reread_pdf(path, reread.expected_values(dl)))
                elif fmt == "svg":
                    vector.write_svg(vdl, path, title)
                    if opts.verify_files:
                        rec.checks.append(reread.reread_svg(path, reread.expected_values(dl)))
                elif fmt == "eps":
                    vector.write_eps(vdl, path, title)
                    if opts.verify_files:
                        rec.checks.append(reread.reread_eps(path, reread.expected_values(dl)))
                elif fmt == "png":
                    qt_render.write_png(dl, path, opts.png_dpi, opts.png_cut_lines)
                    if opts.verify_files:
                        rec.checks.append(reread.reread_png(path, reread.expected_values(dl)))
                rec.files.append(path)
            failed = [c for c in rec.checks if c.result == reread.FAIL]
            if failed:
                rec.status = "실패"
                rec.errors = [f"[검증] {c.name}: {c.detail}" for c in failed]
            else:
                rec.status = "출력 완료"
        except Exception as e:  # noqa: BLE001 — 한 상품 실패가 전체를 멈추지 않게
            rec.status = "실패"
            rec.errors.append(f"[예외] {type(e).__name__}: {e}")
    if progress:
        progress(total, total, "완료")
    return records


def write_report(products: list[Product], records: list[OutputRecord], path: str | Path,
                 source_name: str = "") -> Path:
    """매칭·오류·출력 결과 XLSX 보고서."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    head = ["엑셀 행", "상태", "브랜드", "상품명", "상품코드", "한글색상", "영문색상", "사이즈", "판매가격", "바코드번호",
            "출력수량", "EPS 파일", "수정한 항목", "오류·확인 내용"]

    def sheet(title, rows, header=head):
        ws = wb.create_sheet(title)
        ws.append(header)
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDDDDD")
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(60, max(8, width * 1.3))
        return ws

    def prow(p: Product):
        v = p.values()
        return [p.row_number, p.status, v["브랜드"], v["상품명"], v["상품코드"], v["한글색상"], v["영문색상"], v["사이즈"],
                v["판매가격"], v["바코드번호"], p.quantity, p.eps_file, ", ".join(p.overrides),
                " / ".join(f"[{i.level}] {i.message}" for i in p.issues)]

    sheet("전체 매칭 결과", [prow(p) for p in products])
    sheet("정상", [prow(p) for p in products if p.status == "정상"])
    sheet("확인 필요·오류", [prow(p) for p in products if p.status != "정상"])
    dup = [p for p in products if any("중복" in i.message or "같은 바코드" in i.message for i in p.issues)]
    sheet("중복 바코드", [prow(p) for p in dup])
    bc = [p for p in products if any(i.field == "바코드번호" for i in p.issues)]
    sheet("규격 오류", [prow(p) for p in bc])
    oh = ["엑셀 행", "출력 유형", "결과", "바코드번호", "파일", "검증", "오류 내용"]
    rows = []
    for r in records:
        rows.append([r.product.row_number, KIND_FOLDER.get(r.kind, r.kind), r.status, r.product.barcode,
                     "\n".join(str(f) for f in r.files),
                     " / ".join(f"{c.name}:{c.result}" for c in r.checks),
                     " / ".join(r.errors)])
    sheet("디자인·출력 결과", rows, oh)
    sheet("출력 완료 목록", [x for x in rows if x[2] == "출력 완료"], oh)
    info = wb["Sheet"]
    info.title = "작업 정보"
    info.append(["원본 파일", source_name])
    info.append(["작성 시각", _dt.datetime.now().isoformat(timespec="seconds")])
    info.append(["안내", "소프트웨어 판독 성공은 실제 인쇄 품질 인증이 아닙니다. 생산 전 시험 인쇄와 바코드 검증기/스캐너 검사를 권장합니다."])
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    wb.save(p)
    return p


def write_collections(records: list[OutputRecord], templates: dict[str, Template], out_dir: str | Path,
                      sheet_opts=None) -> list[Path]:
    """출력 완료된 상품만 모아 유형별 전체 모음(PDF/EPS/SVG/PNG)을 만든다. 출력수량만큼 반복 배치."""
    from .sheet import SheetOptions, layout_sheet, sort_products, write_sheet_files

    sheet_opts = sheet_opts or SheetOptions()
    paths = []
    for kind, t in templates.items():
        done = [r.product for r in records if r.kind == kind and r.status == "출력 완료"]
        if not done:
            continue
        items = []
        for p in sort_products(done):
            dl = render_label(t, p.values())
            if sheet_opts.cut_style == "print":
                from ..layout.engine import cut_as_print
                dl = cut_as_print(dl)
            items += [(p, dl)] * p.quantity
        if not items:
            continue
        lay = layout_sheet(items, sheet_opts)
        name = f"{KIND_FOLDER.get(kind, kind)}_전체모음_{'실제크기' if sheet_opts.paper == 'FIT' else sheet_opts.paper}"
        paths += write_sheet_files(lay, Path(out_dir) / "전체모음" / name, sheet_opts)
    return paths
