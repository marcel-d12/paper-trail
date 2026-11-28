"""Turn documents we hold as HTML or CSV into "photos" with a known truth.

For each source document this script
  1. renders it with the headless Chrome on this machine (a CSV is first laid out as a plain page),
  2. records where every piece of text stands on the page (so a crop has an exact truth),
  3. writes degraded variants with Pillow: clean, mild, medium, hard and a variant cut through a line,
  4. writes the truth: the fields the deterministic reader takes from the original file, and for the
     cut variant which of them are fully visible, cut through or hidden.

Nothing leaves the machine here. The pictures go to ``evaluation_vision/work/`` (not committed).

Usage: uv run python -m evaluation_vision.make_photos FILE [FILE ...]
"""

from __future__ import annotations

import html
import json
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter

from engine.documents import read_document
from engine.parse import parse_record_csv

WORK = Path(__file__).resolve().parent / "work"
CHROME = "google-chrome"
WIDTH, SCALE = 900, 2          # CSS pixels and device scale: the clean picture is 1800 px wide
VARIANTS = ("clean", "mild", "medium", "hard", "cut")

BOXES_SCRIPT = """<script>
(function () {
  var out = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), node;
  while ((node = walker.nextNode())) {
    var text = node.nodeValue.replace(/\\s+/g, " ").trim();
    if (!text || node.parentNode.closest("script,style,#pt-boxes")) continue;
    var range = document.createRange(); range.selectNodeContents(node);
    var r = range.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) out.push({t: text, x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height});
  }
  var pre = document.createElement("pre"); pre.id = "pt-boxes"; pre.style.display = "none";
  pre.textContent = JSON.stringify({boxes: out, height: document.documentElement.scrollHeight});
  document.body.appendChild(pre);
})();
</script>"""

CSV_STYLE = """<style>
body { font: 15px/1.5 Georgia, 'Times New Roman', serif; color: #111; margin: 48px 56px; background: #fff; }
h1 { font-size: 22px; margin: 0 0 18px; }
table { border-collapse: collapse; margin: 0 0 22px; }
td, th { border: 1px solid #999; padding: 5px 10px; text-align: left; vertical-align: top; }
table.meta td:first-child { font-weight: bold; background: #f3f3f3; }
th { background: #e9e9e9; }
</style>"""


def csv_as_page(text: str) -> str:
    """A CSV record laid out as a plain printed page: the label lines as a two-column table, then the table."""
    record = parse_record_csv(text)
    esc = html.escape
    meta = "".join(f"<tr><td>{esc(key)}</td><td>{esc(value)}</td></tr>" for _, key, value in record.meta if key.strip())
    head = "".join(f"<th>{esc(h)}</th>" for h in record.header)
    rows = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in cells) + "</tr>" for _, cells in record.rows)
    title = next((value for _, key, value in record.meta if key.strip().lower() == "record"), "Record")
    table = f"<table><tr>{head}</tr>{rows}</table>" if record.header else ""
    return f"<!doctype html><html><head><meta charset='utf-8'>{CSV_STYLE}</head><body><h1>{esc(title)}</h1><table class='meta'>{meta}</table>{table}</body></html>"


def page_for(source: Path) -> str:
    text = source.read_text(encoding="utf-8-sig", errors="replace")
    page = csv_as_page(text) if source.suffix.lower() == ".csv" else text
    page = re.sub(r"(?is)<script\b.*?</script>", "", page)           # a stored document runs no script of its own
    return page.replace("</body>", BOXES_SCRIPT + "</body>") if "</body>" in page else page + BOXES_SCRIPT


def render(page: str, out_png: Path) -> dict:
    """Screenshot and text geometry of one page. The browser gets no network."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "page.html"
        src.write_text(page, encoding="utf-8")
        common = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp}/profile", "--hide-scrollbars",
                  "--host-resolver-rules=MAP * ^NOTFOUND", f"--force-device-scale-factor={SCALE}", "--virtual-time-budget=3000"]
        dom = subprocess.run(common + [f"--window-size={WIDTH},1400", "--dump-dom", src.as_uri()], capture_output=True, text=True, timeout=90).stdout
        found = re.search(r'<pre id="pt-boxes"[^>]*>(.*?)</pre>', dom, re.S)
        geometry = json.loads(html.unescape(found.group(1))) if found else {"boxes": [], "height": 1400}
        height = int(min(max(geometry["height"], 300), 6000)) + 20
        subprocess.run(common + [f"--window-size={WIDTH},{height}", f"--screenshot={out_png}", src.as_uri()], capture_output=True, timeout=90)
    return geometry


def compact(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", text.lower())


def photo(image: Image.Image, variant: str, rng: random.Random) -> Image.Image:
    """What a phone or a scanner would do to the page."""
    image = image.convert("RGB")
    if variant in ("clean", "cut"):
        return image
    shrink, angle, blur = {"mild": (0.8, 1.5, 0.0), "medium": (0.6, -3.0, 0.9), "hard": (0.45, 4.0, 1.3)}[variant]
    w, h = image.size
    image = image.resize((int(w * shrink), int(h * shrink)), Image.LANCZOS)
    if variant == "hard":   # a page photographed at an angle: the far edge is narrower
        w, h = image.size
        d = int(w * 0.07)
        image = image.transform((w, h), Image.QUAD, (-d, 0, 0, h, w, h, w + d, 0), Image.BICUBIC, fillcolor=(236, 233, 226))
    image = image.rotate(angle, expand=True, resample=Image.BICUBIC, fillcolor=(236, 233, 226))
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if variant == "hard":   # uneven light and sensor noise
        px = image.load()
        w, h = image.size
        for y in range(h):
            shade = 1.0 - 0.18 * (y / h)
            for x in range(0, w):
                r, g, b = px[x, y]
                n = rng.randint(-9, 9)
                px[x, y] = (max(0, min(255, int(r * shade) + n)), max(0, min(255, int(g * shade) + n)), max(0, min(255, int(b * shade) + n)))
    return image


def build(source: Path) -> dict:
    name = re.sub(r"^doc-[0-9a-f]+__", "", source.name)
    folder = WORK / re.sub(r"[^A-Za-z0-9._-]", "_", name)
    folder.mkdir(parents=True, exist_ok=True)
    geometry = render(page_for(source), folder / "render.png")
    full = Image.open(folder / "render.png").convert("RGB")
    boxes = [{**b, "c": compact(b["t"])} for b in geometry["boxes"]]
    bottom = int(max((b["y"] + b["h"]) for b in boxes) * SCALE) + 60 if boxes else full.size[1]
    full = full.crop((0, 0, full.size[0], min(bottom, full.size[1])))

    truth_doc = read_document(source)
    fields = [{"key": f.key, "value": f.value, "kind": f.kind} for f in truth_doc.fields if f.kind in ("pair", "cell")]

    # the cut: through the middle of the line that holds the value about 60 percent down the page
    lines = sorted({round(b["y"] + b["h"] / 2) for b in boxes})
    cut_css = lines[int(len(lines) * 0.6)] if lines else full.size[1] // SCALE
    cut_px = int(cut_css * SCALE)
    used: set[int] = set()
    for f in fields:
        want = compact(f["value"])
        hit = next((i for i, b in enumerate(boxes) if i not in used and want and (want == b["c"] or want in b["c"])), None)
        if hit is None:     # a value spread over several text pieces: take the first piece that starts it
            hit = next((i for i, b in enumerate(boxes) if i not in used and b["c"] and want.startswith(b["c"]) and len(b["c"]) >= 3), None)
        if hit is None:
            f["cut_state"] = "unknown"
            continue
        if want == boxes[hit]["c"]:
            used.add(hit)
        top, bottom_edge = boxes[hit]["y"], boxes[hit]["y"] + boxes[hit]["h"]
        f["cut_state"] = "visible" if bottom_edge <= cut_css - 1 else "hidden" if top >= cut_css + 1 else "cut"

    rng = random.Random(7)
    files = {}
    for variant in VARIANTS:
        image = full.crop((0, 0, full.size[0], cut_px)) if variant == "cut" else full
        image = photo(image, variant, rng)
        target = folder / (f"{variant}.png" if variant in ("clean", "cut") else f"{variant}.jpg")
        if target.suffix == ".png":
            image.save(target, optimize=True)
        else:
            image.save(target, quality={"mild": 70, "medium": 45, "hard": 30}[variant])
        files[variant] = str(target)
    truth = {"source": str(source), "name": name, "title": truth_doc.title, "fields": fields, "files": files,
             "cut_at_css_px": cut_css, "sizes": {v: Image.open(p).size for v, p in files.items()}}
    (folder / "truth.json").write_text(json.dumps(truth, indent=1, ensure_ascii=False), encoding="utf-8")
    return truth


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        t = build(Path(arg))
        states = {}
        for f in t["fields"]:
            states[f.get("cut_state")] = states.get(f.get("cut_state"), 0) + 1
        print(f"{t['name']}: {len(t['fields'])} truth fields; cut variant: {states}; sizes {t['sizes']}")
