#!/usr/bin/env python3
"""Build the searchable Gregg Shorthand Dictionary site.

Steps (each is skipped if its output already exists):
  1. split   - render PDF pages 13..end to individual images
               work/ocr/page-NNN.png (300 dpi, for OCR)
               docs/pages/page-NNN.png (200 dpi, 16-gray PNG, for the web)
  2. ocr     - run tesseract on each page twice (--psm 4 and --psm 11),
               work/tsv/page-NNN.psm{4,11}.tsv
  3. index   - merge the two OCR passes, drop shorthand noise, cross-check
               against the scan's existing OCR layer, and write docs/index.json
  4. static  - crawlable per-page HTML, sitemap and browse list for search
               engines (scripts/static_pages.py)

NNN is the printed page number (PDF page 13 = printed page 1).

Requires: poppler-utils (pdftoppm, pdfinfo), tesseract (eng), Pillow.
"""
import csv
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "gregg-shorthand-dictionary.pdf"
WORK = ROOT / "work"
OCR_DIR = WORK / "ocr"
TSV_DIR = WORK / "tsv"
TEXT_LAYER = WORK / "textlayer.html"
COMMON_WORDS = ROOT / "data" / "common-words.txt"
QUIZ_SIZE = 3000
SITE = ROOT / "docs"
PAGES_DIR = SITE / "pages"

FIRST_PDF_PAGE = 13
PAGE_OFFSET = FIRST_PDF_PAGE - 1  # printed page = pdf page - 12
OCR_DPI = 300
WEB_DPI = 200
PSMS = (4, 11)

# Running header on each page; would otherwise match every page.
HEADER_WORDS = {"GREGG", "SHORTHAND", "DICTIONARY"}
# Dictionary entries: lower-case words, optional capital (Zion, Zeppelin),
# hyphens, apostrophes, diaereses (zoölogy) and accents.
WORD_RE = re.compile(r"^[A-Za-z][a-zäëïöüéèàçâêîôû'’\-]*[a-zäëïöüéè]$")
# Real two-letter entries. Shorthand strokes are often misread as two letters
# (ce, co, le), so these are also checked for position and size on the page.
TWO_LETTER_WORDS = {"ah", "am", "an", "as", "at", "ax", "be", "by", "do", "go", "he", "if", "in",
                    "is", "it", "me", "my", "no", "of", "oh", "on", "or", "ox", "so", "to", "up",
                    "us", "we", "ye"}
STRIP = "‘’'\".,;:!?()[]{}*"


def pdf_page_count():
    out = subprocess.run(["pdfinfo", str(PDF)], capture_output=True, text=True, check=True).stdout
    return int(re.search(r"^Pages:\s+(\d+)", out, re.M).group(1))


def name(printed):
    return f"page-{printed:03d}"


# ---------------------------------------------------------------- split
def split_page(pdf_page):
    printed = pdf_page - PAGE_OFFSET
    ocr_img = OCR_DIR / f"{name(printed)}.png"
    web_img = PAGES_DIR / f"{name(printed)}.png"
    if not ocr_img.exists():
        prefix = OCR_DIR / f"tmp-{printed}"
        subprocess.run(["pdftoppm", "-f", str(pdf_page), "-l", str(pdf_page), "-r", str(OCR_DPI),
                        "-gray", "-png", "-singlefile", str(PDF), str(prefix)], check=True)
        Path(f"{prefix}.png").rename(ocr_img)
    if not web_img.exists():
        prefix = PAGES_DIR / f"tmp-{printed}"
        subprocess.run(["pdftoppm", "-f", str(pdf_page), "-l", str(pdf_page), "-r", str(WEB_DPI),
                        "-gray", "-singlefile", str(PDF), str(prefix)], check=True)
        tmp = Path(f"{prefix}.pgm")
        Image.open(tmp).quantize(16).save(web_img, optimize=True)
        tmp.unlink()
    return printed


# ---------------------------------------------------------------- ocr
def ocr_page(printed):
    img = OCR_DIR / f"{name(printed)}.png"
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    for psm in PSMS:
        base = TSV_DIR / f"{name(printed)}.psm{psm}"
        if not Path(f"{base}.tsv").exists():
            subprocess.run(["tesseract", str(img), str(base), "--psm", str(psm), "-l", "eng", "tsv"],
                           check=True, capture_output=True, env=env)
    return printed


# ---------------------------------------------------------------- index
def read_tsv(path, img_w, img_h):
    """Tesseract word boxes, normalized to fractions of the page."""
    words = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if row["level"] != "5" or not row["text"].strip():
                continue
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            words.append({
                "text": row["text"].strip(),
                "conf": float(row["conf"]),
                "box": (x / img_w, y / img_h, w / img_w, h / img_h),
            })
    return words


def read_text_layer():
    """Word boxes from the scan's existing (2010 Acrobat) OCR layer, keyed by
    printed page and normalized to fractions of the page. Used only to
    cross-check our own OCR."""
    if TEXT_LAYER.exists():
        html = TEXT_LAYER.read_text(encoding="utf-8")
    else:
        html = subprocess.run(["pdftotext", "-f", str(FIRST_PDF_PAGE), "-bbox", str(PDF), "-"],
                              capture_output=True, text=True, check=True).stdout
        TEXT_LAYER.write_text(html, encoding="utf-8")
    pages = {}
    page_re = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S)
    word_re = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>')
    for i, m in enumerate(page_re.finditer(html)):
        pw, ph = float(m.group(1)), float(m.group(2))
        words = []
        for x0, y0, x1, y1, text in word_re.findall(m.group(3)):
            x0, y0, x1, y1 = map(float, (x0, y0, x1, y1))
            text = text.replace("&amp;", "&").replace("&apos;", "'").replace("&quot;", '"')
            words.append({"text": text, "box": (x0 / pw, y0 / ph, (x1 - x0) / pw, (y1 - y0) / ph)})
        pages[FIRST_PDF_PAGE + i - PAGE_OFFSET] = words
    return pages


def load_english():
    for path in ("/usr/share/dict/words", "/usr/share/dict/american-english"):
        if Path(path).exists():
            return {w.strip().lower() for w in open(path, encoding="utf-8", errors="ignore")}
    print("warning: no system word list; skipping text-layer cross-check", file=sys.stderr)
    return None


def overlap(a, b):
    """Intersection area as a fraction of the smaller box."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / min(aw * ah, bw * bh) if inter else 0.0


def normalize(text):
    """Return the text if it is shaped like a printed dictionary entry."""
    text = text.strip(STRIP)
    if text.isupper() and text in HEADER_WORDS:
        return None
    if not WORD_RE.match(text):
        return None
    # Two-letter tokens are almost always shorthand strokes read as letters
    # (ce, co, le); the dictionary omits short simple words anyway.
    if len(text) == 2 and text.lower() not in TWO_LETTER_WORDS:
        return None
    return text


def looks_like_entry(word, kept):
    """A two-letter token counts as a dictionary entry only if it is read
    confidently, is the size of printed type, and starts at the same left edge
    as at least two longer entries (a column or an indented sub-entry), or has
    an indented sub-entry right below it ("by" above "bygone")."""
    if word["conf"] < 90:
        return False
    longer = [k for k in kept if len(k["text"]) >= 4]
    if not longer:
        return False
    heights = sorted(k["box"][3] for k in longer)
    median_h = heights[len(heights) // 2]
    if not 0.5 * median_h <= word["box"][3] <= 1.4 * median_h:  # no ascenders: "on", "no"
        return False
    x, y = word["box"][:2]
    aligned = sum(abs(k["box"][0] - x) < 0.006 for k in longer)
    indented_below = any(0.015 < k["box"][0] - x < 0.03 and 0 < k["box"][1] - y < 0.04 for k in longer)
    return aligned >= 2 or indented_below


def page_words(printed, img_size, layer_words, english):
    # 1. Our OCR: union of both tesseract passes, dropping duplicates.
    kept = []
    for psm in PSMS:
        for w in read_tsv(TSV_DIR / f"{name(printed)}.psm{psm}.tsv", *img_size):
            text = normalize(w["text"])
            # Shorthand strokes are often read as short tokens with low confidence.
            if not text or w["conf"] < (85 if len(text) <= 3 else 60):
                continue
            if any(overlap(w["box"], k["box"]) > 0.5 for k in kept):
                continue
            kept.append({**w, "text": text, "raw": w["text"]})
    kept = [k for k in kept if len(k["text"]) > 2 or looks_like_entry(k, kept)]
    if english is None:
        return kept

    layer = [dict(w, text=t) for w in layer_words
             if (t := normalize(w["text"])) and len(t) >= 3 and t.lower() in english]
    # 2. Where our reading is not an English word but the old layer has an
    #    English word in the same place, take its spelling (e.g. a word
    #    clipped by a shorthand stroke: "monopolizatio" -> "monopolization").
    for k in kept:
        if k["text"].lower() in english:
            continue
        for w in layer:
            if overlap(k["box"], w["box"]) > 0.5:
                k["text"] = w["text"]
                break
    # 3. Add English words the old layer found where we found nothing.
    for w in layer:
        if not any(overlap(w["box"], k["box"]) > 0.3 for k in kept):
            kept.append(w)
    return merge_split_words(kept)


def merge_split_words(words):
    """Join words OCR split in two: a two-word entry ("watch tower",
    "terra cotta") or a single word broken by a shorthand stroke
    ("nitroglyc" + "erin"). Two words are joined when they sit on the same
    line almost touching, and the second does not start a column. Words
    printed as a pair sharing one outline ("bill, built") stay separate."""
    def starts_column(w):
        return sum(abs(o["box"][0] - w["box"][0]) < 0.006 for o in words if o is not w) >= 2

    words = sorted(words, key=lambda w: (w["box"][0]))
    merged = True
    while merged:
        merged = False
        for a in words:
            ax, ay, aw, ah = a["box"]
            for b in words:
                if b is a or b["text"] == a["text"] or a.get("raw", "").endswith(","):
                    continue
                bx, by, bw, bh = b["box"]
                gap = bx - (ax + aw)
                same_line = abs((ay + ah) - (by + bh)) < 0.006
                if same_line and -0.002 < gap < 0.013 and not starts_column(b):
                    joiner = "" if gap < 0.003 else " "
                    x0, y0 = min(ax, bx), min(ay, by)
                    x1, y1 = max(ax + aw, bx + bw), max(ay + ah, by + bh)
                    a.update(text=a["text"] + joiner + b["text"], raw=b.get("raw", ""),
                             box=(x0, y0, x1 - x0, y1 - y0))
                    words.remove(b)
                    merged = True
                    break
            if merged:
                break
    return words


def quiz_words(index):
    """The QUIZ_SIZE most frequent English words that are in the index."""
    if not COMMON_WORDS.exists():
        return []
    words = [w.strip() for w in COMMON_WORDS.read_text(encoding="utf-8").splitlines()
             if w.strip() and not w.startswith("#")]
    return [w for w in words if w in index][:QUIZ_SIZE]


def build_index(pages):
    layer = read_text_layer()
    english = load_english()
    index = {}
    aspect = None
    for printed in pages:
        img_size = Image.open(OCR_DIR / f"{name(printed)}.png").size
        aspect = aspect or img_size[0] / img_size[1]
        for w in page_words(printed, img_size, layer.get(printed, []), english):
            # Fractions of the page (4 decimals) so the web images can be any resolution.
            index.setdefault(w["text"].lower(), []).append([printed, *(round(v, 4) for v in w["box"])])
    out = {
        "pages": [pages[0], pages[-1]],
        "pageImage": "pages/page-{n}.png",
        "aspect": round(aspect, 4),
        "words": dict(sorted(index.items())),
        "quiz": quiz_words(index),
    }
    (SITE / "index.json").write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    occurrences = sum(len(v) for v in index.values())
    print(f"index: {len(index)} distinct words, {occurrences} occurrences, {len(pages)} pages")


def main():
    for d in (OCR_DIR, TSV_DIR, PAGES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    pdf_pages = range(FIRST_PDF_PAGE, pdf_page_count() + 1)
    with ProcessPoolExecutor() as pool:
        pages = sorted(pool.map(split_page, pdf_pages))
        print(f"split: {len(pages)} pages", flush=True)
        for i, _ in enumerate(pool.map(ocr_page, pages), 1):
            if i % 20 == 0:
                print(f"ocr: {i}/{len(pages)}", flush=True)
    build_index(pages)
    import static_pages
    static_pages.main()


if __name__ == "__main__":
    sys.exit(main())
