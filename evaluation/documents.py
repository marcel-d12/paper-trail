"""Rendering helpers: small HTML pages, record CSVs, text PDFs and image-only "scan" PDFs.

Standard library only. Output depends on nothing but the arguments, so the
same seed always gives the same bytes.
"""

from __future__ import annotations

import csv
import io
import zlib
from html import escape
from random import Random
from typing import Iterable, Sequence

CSS = (
    "body{font:13px/1.45 Georgia,'Times New Roman',serif;color:#1d1f23;max-width:780px;margin:26px auto;padding:0 18px}"
    "h1{font-size:23px;margin:16px 0 2px}h2{font-size:14px;margin:18px 0 4px}"
    ".org{font-weight:700;font-size:15px}.sub{color:#666b73;font-size:11.5px}"
    "table{border-collapse:collapse;margin:8px 0}table.kv th{text-align:left;font-weight:400;color:#666b73;"
    "padding:2px 16px 2px 0;vertical-align:top}table.kv td{padding:2px 0}"
    "table.lines{width:100%}table.lines th{text-align:left;font-size:11px;text-transform:uppercase;"
    "border-bottom:1px solid #1d1f23;padding:4px 6px}table.lines td{border-bottom:1px solid #d6d9de;padding:4px 6px}"
    ".r{text-align:right}.msg{border-top:1px solid #d6d9de;margin-top:10px;padding-top:6px}"
    ".foot{margin-top:28px;color:#9a9ea5;font-size:10px}"
)
FOOTER = "Synthetic evaluation record"


def page(title: str, body: Sequence[str]) -> str:
    """A complete HTML page. Every element of ``body`` sits on its own physical line."""
    return "\n".join([
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">', f"<title>{escape(title)}</title>",
        f"<style>{CSS}</style>", "</head>", "<body>", *body, f'<p class="foot">{FOOTER}</p>', "</body>", "</html>", "",
    ])


def letterhead(name: str, lines: Iterable[str]) -> list[str]:
    return [f'<div class="org">{escape(name)}</div>', f'<div class="sub">{escape(" · ".join(lines))}</div>']


def h1(text: str, under: str = "") -> list[str]:
    out = [f"<h1>{escape(text)}</h1>"]
    if under:
        out.append(f'<div class="sub">{escape(under)}</div>')
    return out


def h2(text: str) -> list[str]:
    return [f"<h2>{escape(text)}</h2>"]


def para(text: str) -> list[str]:
    return [f"<p>{escape(text)}</p>"]


def kv(rows: Iterable[tuple[str, str]]) -> list[str]:
    return ['<table class="kv">', *[f"<tr><th>{escape(k)}</th><td>{escape(str(v))}</td></tr>" for k, v in rows],
            "</table>"]


def table(headers: Sequence[str], rows: Iterable[Sequence[str]], right: Sequence[int] = ()) -> list[str]:
    cls = lambda i: ' class="r"' if i in right else ""
    out = ['<table class="lines">',
           "<thead><tr>" + "".join(f"<th{cls(i)}>{escape(h)}</th>" for i, h in enumerate(headers)) + "</tr></thead>",
           "<tbody>"]
    for row in rows:
        out.append("<tr>" + "".join(f"<td{cls(i)}>{escape(str(c))}</td>" for i, c in enumerate(row)) + "</tr>")
    return out + ["</tbody>", "</table>"]


def message(sent: str, sender: str, to: str, subject: str, text: str) -> list[str]:
    return ['<div class="msg">', *kv([("From:", sender), ("Sent:", sent), ("To:", to), ("Subject:", subject)]),
            f"<p>{escape(text)}</p>", "</div>"]


def record_csv(meta: Iterable[tuple[str, str]], header: Sequence[str], rows: Iterable[Sequence[str]],
               footer: Iterable[Sequence[str]] = ()) -> str:
    """A client record: ``key,value`` preamble, blank line, header, rows. CRLF line ends like the real exports."""
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    for key, value in meta:
        writer.writerow([key, value])
    out.write("\r\n")
    writer.writerow(header)
    rows = [list(map(str, r)) for r in rows]
    if not rows:
        rows = [["None recorded"] + ["-"] * (len(header) - 1)]
    writer.writerows(rows)
    for row in footer:
        writer.writerow(row)
    return out.getvalue()


# ---- PDF ----------------------------------------------------------------------------------

def _pdf(objects: list[bytes]) -> bytes:
    """Assemble numbered objects (1-based, object 1 is the catalog) into a PDF file."""
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _stream(dictionary: str, data: bytes) -> bytes:
    return f"<< {dictionary} /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"


def text_pdf(lines: Sequence[str]) -> bytes:
    """A one-page PDF with a real text layer (Courier, so columns stay aligned)."""
    def esc(text: str) -> str:
        text = text.encode("latin-1", "replace").decode("latin-1")
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops = ["BT", "/F1 9.5 Tf", "12 TL", "48 748 Td"]
    for line in lines[:58]:
        ops.append(f"({esc(line)}) Tj T*")
    ops.append("ET")
    content = "\n".join(ops).encode("latin-1")
    return _pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R "
        b"/Resources << /Font << /F1 4 0 R >> >> >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
        _stream("", content),
    ])


_GLYPHS = {
    "A": ".###.#...##...#######...##...##...#", "B": "####.#...##...#####.#...##...#####.",
    "C": ".###.#...##....#....#....#...#.###.", "D": "####.#...##...##...##...##...#####.",
    "E": "######....#....####.#....#....#####", "F": "######....#....####.#....#....#....",
    "G": ".###.#...##....#.####...##...#.###.", "H": "#...##...##...#######...##...##...#",
    "I": ".###...#....#....#....#....#...###.", "J": "..###...#....#....#....#.#..#..##..",
    "K": "#...##..#.#.#..##...#.#..#..#.#...#", "L": "#....#....#....#....#....#....#####",
    "M": "#...###.###.#.##.#.##...##...##...#", "N": "#...###..##.#.##..###...##...##...#",
    "O": ".###.#...##...##...##...##...#.###.", "P": "####.#...##...#####.#....#....#....",
    "Q": ".###.#...##...##...##.#.##..#..##.#", "R": "####.#...##...#####.#.#..#..#.#...#",
    "S": ".#####....#.....###.....#....#####.", "T": "#####..#....#....#....#....#....#..",
    "U": "#...##...##...##...##...##...#.###.", "V": "#...##...##...##...##...#.#.#...#..",
    "W": "#...##...##...##.#.##.#.###.###...#", "X": "#...##...#.#.#...#...#.#.#...##...#",
    "Y": "#...##...#.#.#...#....#....#....#..", "Z": "#####....#...#...#...#...#....#####",
    "0": ".###.#...##..###.#.###..##...#.###.", "1": "..#...##....#....#....#....#...###.",
    "2": ".###.#...#....#...#...#...#...#####", "3": "#####...#...#.....#.....##...#.###.",
    "4": "...#...##..#.#.#..#.#####...#....#.", "5": "######....####.....#....##...#.###.",
    "6": "..##..#...#....####.#...##...#.###.", "7": "#####....#...#...#...#....#....#...",
    "8": ".###.#...##...#.###.#...##...#.###.", "9": ".###.#...##...#.####....#...#..##..",
    ".": ".........................##...##...", ",": "....................##....#...#....",
    ":": "......##...##........##...##.......", "-": "...............#####...............",
    "/": "....#....#...#...#...#...#....#....", "(": "...#...#...#....#....#.....#.....#.",
    ")": ".#.....#.....#....#....#...#...#...", "#": ".#.#..#.#.#####.#.#.#####.#.#..#.#.",
    "&": ".##..#..#.#.#...#...#.#.##..#..##.#", "'": "..#....#...#.......................",
    "%": "##..###..#...#...#...#...#..###..##", "+": "......#....#..#####..#....#........",
}


def _raster(lines: Sequence[str], scale: int, width: int, height: int, left: int, top: int) -> bytearray:
    """Black text on white, 8 bits per pixel, drawn with a 5x7 dot font (upper case only)."""
    canvas = bytearray(b"\xff" * (width * height))
    step_x, step_y = 6 * scale, 10 * scale
    for row, text in enumerate(lines):
        y0 = top + row * step_y
        if y0 + 7 * scale >= height:
            break
        for column, char in enumerate(text.upper()):
            glyph = _GLYPHS.get(char)
            x0 = left + column * step_x
            if glyph is None or x0 + 5 * scale >= width:
                continue
            for index, bit in enumerate(glyph):
                if bit == "#":
                    gx, gy = x0 + (index % 5) * scale, y0 + (index // 5) * scale
                    for dy in range(scale):
                        start = (gy + dy) * width + gx
                        canvas[start:start + scale] = b"\x00" * scale
    return canvas


def scan_pdf(lines: Sequence[str], rng: Random, unreadable: bool = False) -> bytes:
    """A one-page PDF that holds nothing but a picture of the text: there is no text layer.

    ``unreadable`` gives a scan nobody can read: tiny dots, washed-out contrast and heavy speckle.
    """
    width, height = 620, 800
    if unreadable:
        faint = _raster(lines, 1, width, height, 60, 70).translate(bytes(150 if value else 128 for value in range(256)))
        speckle = bytes((96, 118, 140, 163, 185)[value % 5] for value in range(256))
        canvas = bytearray(speckle[noise] if noise < 85 else pixel
                           for pixel, noise in zip(faint, rng.randbytes(width * height)))
        for _ in range(26):  # streaks, as from a dirty scanner glass
            y, x, length = rng.randrange(height), rng.randrange(width), rng.randrange(60, 420)
            start = y * width + x
            canvas[start:min(start + length, (y + 1) * width)] = bytes([rng.choice((70, 90, 200))]) * min(length, width - x)
    else:
        canvas = _raster(lines, 2, width, height, 34, 40)
        for _ in range(width * height // 70):
            canvas[rng.randrange(width * height)] = rng.choice((0, 40, 200, 235))
    image = zlib.compress(bytes(canvas), 6)
    content = b"q 612 0 0 792 0 0 cm /Im0 Do Q"
    return _pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R "
        b"/Resources << /XObject << /Im0 4 0 R >> >> >>",
        _stream(f"/Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /DeviceGray "
                "/BitsPerComponent 8 /Filter /FlateDecode", image),
        _stream("", content),
    ])
