"""명령줄 실행(테스트·자동화용). 일반 사용자는 GUI를 사용한다.

예) python -m labelmaker check 상품정보.xls
    python -m labelmaker generate 상품정보.xls -o 결과 --kinds sticker tag --set 판매가격=39000
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .data.excel_io import load_workbook
from .data.mapping import Mapping, auto_detect
from .data.products import products_from_sheet, summary, validate_products
from .layout.template import TemplateStore, load_builtin
from .output.batch import BatchOptions, generate, write_report

DEFAULTS = {"sticker": "기본_가로형_바코드스티커_80x40", "tag": "기본_세로형_상품택"}


def _load(args):
    wb = load_workbook(args.excel)
    sh = wb.sheet(args.sheet)
    if args.mapping:
        m = Mapping.load(args.mapping)
    else:
        hr = sh.guess_header_row() if args.header_row is None else args.header_row - 1
        m = auto_detect(sh.rows[hr], sh.rows[hr + 1: hr + 51], size_from_detail=args.size_from == "detail")
        m.header_row = hr
    products = products_from_sheet(sh, m)
    if args.english_color == "auto":
        from .data.colors import apply_english
        _n, unknown = apply_english(products)
        if unknown:
            print("영문색상 사전에 없는 색(엑셀 값 유지):", ", ".join(unknown))
    for kv in args.set or []:
        k, v = kv.split("=", 1)
        for p in products:
            if not p.get(k):
                p.set(k, v)
    validate_products(products)
    return wb, sh, m, products


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="labelmaker", description="EASYBUY LABEL MAKER 명령줄")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "generate"):
        s = sub.add_parser(name)
        s.add_argument("excel")
        s.add_argument("--sheet")
        s.add_argument("--header-row", type=int, help="헤더 행 번호(1부터)")
        s.add_argument("--mapping", help="열 매핑 JSON")
        s.add_argument("--set", action="append", help="빈 값 채우기 예: 판매가격=39000 (테스트용)")
        s.add_argument("--english-color", choices=["auto", "excel"], default="auto",
                       help="영문색상: auto=한글색상에서 자동 변환(기본), excel=엑셀 값 그대로")
        s.add_argument("--size-from", choices=["column", "detail"], default="column",
                       help="사이즈: column=사이즈(코드) 열(기본), detail=상세상품명 끝에서(상세상품명 열이 있을 때)")
        if name == "generate":
            s.add_argument("-o", "--out", required=True)
            s.add_argument("--kinds", nargs="+", default=["sticker", "tag"], choices=["sticker", "tag"])
            s.add_argument("--formats", nargs="+", default=["eps", "pdf", "svg", "png"])
            s.add_argument("--dpi", type=int, default=600)
            s.add_argument("--template-dir")
            s.add_argument("--sticker-template", help="바코드스티커 템플릿 이름(기본: 기본_가로형_바코드스티커_80x40)")
            s.add_argument("--tag-template", help="상품택 템플릿 이름(예: 김영주스포츠_상품택_35x110)")
            s.add_argument("--collection", nargs="?", const="FIT", choices=["FIT", "A4", "A3"],
                           help="전체 모음도 만들기(--formats 형식으로). 값 없이 쓰면 FIT=실제 크기, 색상별 한 줄")
            s.add_argument("--color-break", choices=["none", "row", "page"], default="row",
                           help="전체 모음: 색상이 바뀌면 새 줄(row) / 새 페이지(page)")
    args = ap.parse_args(argv)
    wb, sh, m, products = _load(args)
    print(f"시트: {sh.name}, 헤더 {m.header_row + 1}행")
    for f, src in m.fields.items():
        print(f"  {f:6} ← {src.describe()}")
    for p in products:
        msgs = " / ".join(i.message for i in p.issues)
        print(f"{p.row_number:4}행 [{p.status}] {p.barcode} {p.get('상품코드')} {p.get('한글색상')}/{p.get('영문색상')} {p.get('사이즈')} {msgs}")
    print("요약:", summary(products))
    if args.cmd == "check":
        return 0
    store = TemplateStore(args.template_dir) if args.template_dir else None
    names = dict(DEFAULTS)
    if args.sticker_template:
        names["sticker"] = args.sticker_template
    if args.tag_template:
        names["tag"] = args.tag_template
    templates = {k: (store.load(names[k]) if store else load_builtin(names[k])) for k in args.kinds}
    opts = BatchOptions(formats=tuple(args.formats), png_dpi=args.dpi)

    def prog(done, total, msg):
        print(f"\r[{done}/{total}] {msg}        ", end="", file=sys.stderr)
        return True

    out = Path(args.out)
    records = generate(products, templates, out, opts, prog)
    print(file=sys.stderr)
    if args.collection:
        from .output.batch import write_collections
        from .output.sheet import SheetOptions
        for sp in write_collections(records, templates, out, SheetOptions(paper=args.collection, color_break=args.color_break, formats=tuple(args.formats), png_dpi=args.dpi)):
            print(f"전체 모음: {sp}")
    report = write_report(products, records, out / "매칭결과" / "매칭_오류_보고서.xlsx", Path(args.excel).name)
    ok = sum(r.status == "출력 완료" for r in records)
    print(f"출력 완료 {ok} / 전체 {len(records)}. 보고서: {report}")
    for r in records:
        if r.status != "출력 완료":
            print(f"  {r.product.row_number}행 {r.kind} {r.status}: {' / '.join(r.errors)}")
    return 0 if ok == len(records) else 2


if __name__ == "__main__":
    raise SystemExit(main())
