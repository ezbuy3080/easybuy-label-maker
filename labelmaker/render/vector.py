"""벡터 출력: SVG, PDF(ReportLab), EPS(직접 작성한 PostScript).

모두 DisplayList(mm, 좌측 상단 원점)를 그대로 옮긴다. 텍스트는 이미 윤곽선이다.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from ..layout.engine import BarItem, DisplayList, ImageItem, PathItem, RectItem, ShapeItem

MM_TO_PT = 72.0 / 25.4
CUT_SPOT = "CutContour"  # 재단선 별색 이름(커팅 플로터·인쇄소에서 흔히 쓰는 이름)
CUT_PREVIEW_RGB = "#EC008C"  # 화면·SVG 표시용 마젠타
CUT_LINE_MM = 0.1


def _svg_d(ops) -> str:
    return "".join("Z" if op[0] == "Z" else op[0] + " ".join(_f(v) for v in op[1:]) for op in ops)


def _f(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _hex_to_rgb(c: str) -> tuple[float, float, float]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


# ------------------------------------------------------------------ SVG

def to_svg(dl: DisplayList, title: str = "") -> str:
    w, h = dl.width_mm, dl.height_mm
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{_f(w)}mm" height="{_f(h)}mm" viewBox="0 0 {_f(w)} {_f(h)}">',
    ]
    if title:
        out.append(f"<title>{_xml(title)}</title>")
    for it in dl.items:
        if isinstance(it, RectItem):
            attrs = f'x="{_f(it.x)}" y="{_f(it.y)}" width="{_f(it.w)}" height="{_f(it.h)}"'
            fill = it.fill or "none"
            stroke = f' stroke="{it.stroke}" stroke-width="{_f(it.stroke_width)}"' if it.stroke else ""
            out.append(f'<rect {attrs} fill="{fill}"{stroke}/>')
        elif isinstance(it, BarItem):
            out.append(f'<rect x="{_f(it.x)}" y="{_f(it.y)}" width="{_f(it.w)}" height="{_f(it.h)}" fill="{it.color}"/>')
        elif isinstance(it, PathItem):
            d = []
            for op in it.ops:
                if op[0] == "Z":
                    d.append("Z")
                else:
                    d.append(op[0] + " ".join(_f(v) for v in op[1:]))
            stroke = ""
            if it.stroke_width > 0:
                stroke = (f' stroke="{it.stroke_color or it.color}" stroke-width="{_f(it.stroke_width)}" '
                          f'stroke-linejoin="miter" stroke-miterlimit="10" stroke-linecap="butt"')
            fill = it.color if it.fill else "none"
            out.append(f'<path d="{"".join(d)}" fill="{fill}" fill-rule="{"evenodd" if it.evenodd else "nonzero"}"{stroke}/>')
        elif isinstance(it, ShapeItem):
            if it.role == "guide":
                continue
            if it.role == "cut":
                out.append(f'<g id="{CUT_SPOT}"><path d="{_svg_d(it.ops)}" fill="none" stroke="{CUT_PREVIEW_RGB}" '
                           f'stroke-width="{_f(CUT_LINE_MM)}"/></g>')
            else:
                stroke = f' stroke="{it.stroke}" stroke-width="{_f(it.stroke_width)}"' if it.stroke else ""
                if it.stroke and it.dash:
                    stroke += f' stroke-dasharray="{" ".join(_f(d) for d in it.dash)}"'
                out.append(f'<path d="{_svg_d(it.ops)}" fill="{it.fill or "none"}"{stroke}/>')
        elif isinstance(it, ImageItem):
            import base64
            data = base64.b64encode(Path(it.path).read_bytes()).decode()
            mime = "image/png" if it.path.lower().endswith(".png") else "image/jpeg"
            out.append(f'<image x="{_f(it.x)}" y="{_f(it.y)}" width="{_f(it.w)}" height="{_f(it.h)}" '
                       f'xlink:href="data:{mime};base64,{data}" preserveAspectRatio="xMidYMid meet"/>')
    out.append("</svg>")
    return "\n".join(out)


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ------------------------------------------------------------------ PDF

def draw_on_reportlab(c, dl: DisplayList, ox_pt: float = 0.0, oy_pt: float = 0.0) -> None:
    """ReportLab 캔버스에 그린다. (ox, oy) = 라벨 좌측 하단의 페이지 좌표(pt)."""
    H = dl.height_mm

    def X(x):
        return ox_pt + x * MM_TO_PT

    def Y(y):
        return oy_pt + (H - y) * MM_TO_PT

    for it in dl.items:
        if isinstance(it, RectItem):
            if it.fill:
                c.setFillColorRGB(*_hex_to_rgb(it.fill))
            if it.stroke:
                c.setStrokeColorRGB(*_hex_to_rgb(it.stroke))
                c.setLineWidth(it.stroke_width * MM_TO_PT)
            c.rect(X(it.x), Y(it.y + it.h), it.w * MM_TO_PT, it.h * MM_TO_PT,
                   fill=1 if it.fill else 0, stroke=1 if it.stroke else 0)
        elif isinstance(it, BarItem):
            c.setFillColorRGB(*_hex_to_rgb(it.color))
            c.rect(X(it.x), Y(it.y + it.h), it.w * MM_TO_PT, it.h * MM_TO_PT, fill=1, stroke=0)
        elif isinstance(it, PathItem):
            c.setFillColorRGB(*_hex_to_rgb(it.color))
            if it.stroke_width > 0:
                c.setStrokeColorRGB(*_hex_to_rgb(it.stroke_color or it.color))
                c.setLineWidth(it.stroke_width * MM_TO_PT)
                c.setLineJoin(0)
                c.setLineCap(0)
                c.setMiterLimit(10)
            p = c.beginPath()
            for op in it.ops:
                if op[0] == "M":
                    p.moveTo(X(op[1]), Y(op[2]))
                elif op[0] == "L":
                    p.lineTo(X(op[1]), Y(op[2]))
                elif op[0] == "C":
                    p.curveTo(X(op[1]), Y(op[2]), X(op[3]), Y(op[4]), X(op[5]), Y(op[6]))
                elif op[0] == "Z":
                    p.close()
            c.drawPath(p, fill=1 if it.fill else 0, stroke=1 if it.stroke_width > 0 else 0,
                       fillMode=1 if it.evenodd else 0)  # 0 = nonzero winding, 1 = even-odd
        elif isinstance(it, ShapeItem):
            if it.role == "guide":
                continue
            p = c.beginPath()
            for op in it.ops:
                if op[0] == "M":
                    p.moveTo(X(op[1]), Y(op[2]))
                elif op[0] == "L":
                    p.lineTo(X(op[1]), Y(op[2]))
                elif op[0] == "C":
                    p.curveTo(X(op[1]), Y(op[2]), X(op[3]), Y(op[4]), X(op[5]), Y(op[6]))
                elif op[0] == "Z":
                    p.close()
            if it.role == "cut":
                from reportlab.lib.colors import CMYKColorSep
                c.saveState()
                c.setStrokeColor(CMYKColorSep(0, 1, 0, 0, spotName=CUT_SPOT, density=1))
                c.setLineWidth(CUT_LINE_MM * MM_TO_PT)
                c.drawPath(p, fill=0, stroke=1)
                c.restoreState()
            else:
                if it.fill:
                    c.setFillColorRGB(*_hex_to_rgb(it.fill))
                c.saveState()
                if it.stroke:
                    c.setStrokeColorRGB(*_hex_to_rgb(it.stroke))
                    c.setLineWidth(it.stroke_width * MM_TO_PT)
                    if it.dash:
                        c.setLineCap(0)
                        c.setDash([d * MM_TO_PT for d in it.dash], 0)
                c.drawPath(p, fill=1 if it.fill else 0, stroke=1 if it.stroke else 0, fillMode=0)
                c.restoreState()
        elif isinstance(it, ImageItem):
            c.drawImage(it.path, X(it.x), Y(it.y + it.h), it.w * MM_TO_PT, it.h * MM_TO_PT,
                        preserveAspectRatio=True, mask="auto")


def write_pdf(dl: DisplayList, path: str | Path, title: str = "") -> None:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(dl.width_mm * MM_TO_PT, dl.height_mm * MM_TO_PT), pageCompression=1)
    c.setTitle(title or Path(path).stem)
    c.setCreator("EASYBUY LABEL MAKER")
    draw_on_reportlab(c, dl)
    c.showPage()
    c.save()


# ------------------------------------------------------------------ EPS

def to_eps(dl: DisplayList, title: str = "") -> str:
    W, H = dl.width_mm * MM_TO_PT, dl.height_mm * MM_TO_PT
    hdr = [
        "%!PS-Adobe-3.0 EPSF-3.0",
        f"%%BoundingBox: 0 0 {int(round(W))} {int(round(H))}",
        f"%%HiResBoundingBox: 0 0 {_f(W)} {_f(H)}",
        f"%%Title: {title or 'label'}",
        "%%Creator: EASYBUY LABEL MAKER",
        f"%%CreationDate: {_dt.datetime.now():%Y-%m-%d %H:%M:%S}",
        "%%LanguageLevel: 3",
        "%%Pages: 1",
        "%%EndComments",
        "%%BeginProlog",
        "/m {moveto} bind def /l {lineto} bind def /c {curveto} bind def /h {closepath} bind def",
        "/re {4 2 roll moveto 1 index 0 rlineto 0 exch rlineto neg 0 rlineto closepath} bind def",
        "%%EndProlog",
        "%%Page: 1 1",
        "gsave",
        # mm 좌표계, 좌측 상단 원점, y 아래쪽
        f"0 {_f(H)} translate {_f(MM_TO_PT)} {_f(-MM_TO_PT)} scale",
    ]
    body = []
    for it in dl.items:
        if isinstance(it, RectItem):
            if it.fill:
                body.append("%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.fill)))
                body.append(f"newpath {_f(it.x)} {_f(it.y)} {_f(it.w)} {_f(it.h)} re fill")
            if it.stroke:
                body.append("%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.stroke)))
                body.append(f"{_f(it.stroke_width)} setlinewidth newpath {_f(it.x)} {_f(it.y)} {_f(it.w)} {_f(it.h)} re stroke")
        elif isinstance(it, BarItem):
            body.append("%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.color)))
            body.append(f"newpath {_f(it.x)} {_f(it.y)} {_f(it.w)} {_f(it.h)} re fill")
        elif isinstance(it, PathItem):
            body.append("%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.color)))
            body.append("newpath")
            line = []
            for op in it.ops:
                if op[0] == "Z":
                    line.append("h")
                else:
                    line.append(" ".join(_f(v) for v in op[1:]) + " " + op[0].lower())
                if len(line) >= 6:
                    body.append(" ".join(line)); line = []
            if line:
                body.append(" ".join(line))
            fill_op = "eofill" if it.evenodd else "fill"
            if it.stroke_width > 0:
                sc = "%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.stroke_color or it.color))
                stroke_op = f"{sc} {_f(it.stroke_width)} setlinewidth 0 setlinejoin 0 setlinecap 10 setmiterlimit stroke"
                body.append(f"gsave {fill_op} grestore {stroke_op}" if it.fill else stroke_op)
            elif it.fill:
                body.append(fill_op)
            else:
                body.append("newpath")
        elif isinstance(it, ShapeItem):
            if it.role == "guide":
                continue
            path = " ".join("h" if op[0] == "Z" else " ".join(_f(v) for v in op[1:]) + " " + op[0].lower() for op in it.ops)
            if it.role == "cut":
                body.append(f"gsave [/Separation /{CUT_SPOT} /DeviceCMYK {{0 exch 0 0}}] setcolorspace 1 setcolor")
                body.append(f"{_f(CUT_LINE_MM)} setlinewidth newpath {path} stroke grestore")
            else:
                if it.fill:
                    body.append("%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.fill)))
                    body.append(f"newpath {path} fill")
                if it.stroke:
                    body.append("%s %s %s setrgbcolor" % tuple(_f(v) for v in _hex_to_rgb(it.stroke)))
                    dash = f"[{' '.join(_f(d) for d in it.dash)}] 0 setdash 0 setlinecap " if it.dash else ""
                    body.append(f"gsave {dash}{_f(it.stroke_width)} setlinewidth newpath {path} stroke grestore")
        elif isinstance(it, ImageItem):
            body.extend(_eps_image(it))
    tail = ["grestore", "showpage", "%%Trailer", "%%EOF"]
    return "\n".join(hdr + body + tail) + "\n"


def _eps_image(it: ImageItem) -> list[str]:
    """PNG/JPG를 EPS에 이미지로 넣는다(상자 안에 비율 유지, 가운데). 투명 부분은 흰색으로 합성.
    무채색이면 DeviceGray, 데이터는 Flate 압축 + ASCII85(PostScript Level 3)."""
    import base64
    import zlib

    from PIL import Image

    im = Image.open(it.path)
    im.load()
    if im.mode in ("RGBA", "LA", "P", "PA"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    r, g, b = im.split()
    gray = r.tobytes() == g.tobytes() == b.tobytes()
    if gray:
        im = r
    iw, ih = im.size
    sc = min(it.w / iw, it.h / ih)
    dw, dh = iw * sc, ih * sc
    x0, y0 = it.x + (it.w - dw) / 2, it.y + (it.h - dh) / 2
    data = base64.a85encode(zlib.compress(im.tobytes(), 9)).decode("ascii") + "~>"
    cs, dec = ("/DeviceGray", "[0 1]") if gray else ("/DeviceRGB", "[0 1 0 1 0 1]")
    lines = ["gsave", f"{_f(x0)} {_f(y0)} translate {_f(dw)} {_f(dh)} scale", f"{cs} setcolorspace",
             f"<< /ImageType 1 /Width {iw} /Height {ih} /BitsPerComponent 8 /Decode {dec} "
             f"/ImageMatrix [{iw} 0 0 {ih} 0 0] /DataSource currentfile /ASCII85Decode filter /FlateDecode filter >> image"]
    # 줄 맨 앞이 %로 시작하면 DSC 주석으로 오해될 수 있어 공백을 붙인다(ASCII85는 공백 무시)
    lines += [" " + data[i:i + 127] for i in range(0, len(data), 127)]
    lines.append("grestore")
    return lines


def write_eps(dl: DisplayList, path: str | Path, title: str = "") -> None:
    Path(path).write_text(to_eps(dl, title), encoding="latin-1", errors="replace")


def write_svg(dl: DisplayList, path: str | Path, title: str = "") -> None:
    Path(path).write_text(to_svg(dl, title), encoding="utf-8")
