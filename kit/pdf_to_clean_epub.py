"""Deterministic, security-hardened PDF-to-Clean-Source-EPUB builder for technical books (BABOK Guide v3).

Features:
- Strips rotated outer-margin watermarks ("Complimentary IIBA® Member Copy...", etc.),
  running page headers/footers, and chapter-opener vertical side-tabs.
- Extracts vector figures & Input/Output diagrams as crisp 200-DPI PNGs clipped strictly
  inside content margins (zero watermark bleed), plus upright-rotated Appendix B mapping sheets.
- Extracts real tables via PyMuPDF find_tables() (plus unruled continuation tables) while
  filtering out false-positive boxes inside figures and suppressing duplicate raw prose lines.
- Merges left-margin section numbers with heading titles, builds hierarchical <h1>-<h4> tags,
  groups bullet lists into <ul><li>, unwraps mid-sentence PDF line wraps (including cross-page
  continuations), and generates full EPUB2/EPUB3 navigation (toc.ncx + nav.xhtml) matching PDF TOC.
"""

import argparse
import html
import json
import os
import posixpath
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
import fitz

XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"

WATERMARK_PATTERNS = (
    "complimentary iiba",
    "member copy",
    "not for distribution",
)

CLEAN_CSS = """@page {
  margin-top: 18pt;
  margin-bottom: 18pt;
  margin-left: 16pt;
  margin-right: 16pt;
}
body {
  font-family: serif;
  line-height: 1.6;
  margin: 0;
  padding: 0 2%;
  widows: 2;
  orphans: 2;
}
h1, h2, h3, h4 {
  font-family: sans-serif;
  line-height: 1.25;
  page-break-after: avoid;
  break-after: avoid;
  margin-top: 1.3em;
  margin-bottom: 0.45em;
}
h1 { font-size: 1.7em; border-bottom: 1px solid #888; padding-bottom: 0.25em; }
h2 { font-size: 1.35em; }
h3 { font-size: 1.15em; }
h4 { font-size: 1.02em; }
p {
  margin-top: 0;
  margin-bottom: 0.7em;
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
}
ul, ol {
  margin-top: 0.3em;
  margin-bottom: 0.8em;
  padding-left: 1.4em;
}
li {
  margin-bottom: 0.35em;
}
figure {
  margin: 1.1em 0;
  text-align: center;
  page-break-inside: avoid;
  break-inside: avoid;
}
figure img {
  max-width: 100%;
  max-height: 82vh;
  height: auto;
  object-fit: contain;
}
figcaption, p.table-caption {
  font-size: 0.88em;
  font-style: italic;
  line-height: 1.4;
  margin-top: 0.35em;
  margin-bottom: 0.45em;
  text-align: center;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 0.8em 0 1.1em 0;
  font-size: 0.9em;
  line-height: 1.4;
}
th, td {
  border: 1px solid #999;
  padding: 0.4em 0.55em;
  text-align: left;
  vertical-align: top;
}
th {
  font-weight: bold;
}
aside.margin-note {
  font-size: 0.9em;
  font-style: italic;
  line-height: 1.45;
  margin: 0.8em 0;
  padding: 0.45em 0.85em;
  border-left: 3px solid #888;
}
nav#toc ol {
  list-style-type: none;
  padding-left: 1.1em;
}
nav#toc > ol {
  padding-left: 0;
}
.cover-wrap {
  text-align: center;
  margin: 0;
  padding: 0;
}
.cover-wrap img {
  max-width: 100%;
  max-height: 95vh;
}
"""


def _is_watermark_text(txt: str) -> bool:
    low = txt.lower()
    return any(p in low for p in WATERMARK_PATTERNS)


def _rect_overlaps_any(bbox: tuple[float, float, float, float], boxes: list[tuple[float, float, float, float]], min_frac: float = 0.35) -> bool:
    x0, y0, x1, y1 = bbox
    area = max(1.0, (x1 - x0) * (y1 - y0))
    for bx0, by0, bx1, by1 in boxes:
        ix0, iy0 = max(x0, bx0), max(y0, by0)
        ix1, iy1 = min(x1, bx1), min(y1, by1)
        if ix1 > ix0 and iy1 > iy0:
            inter = (ix1 - ix0) * (iy1 - iy0)
            if inter / area >= min_frac:
                return True
    return False


def _y_overlaps_any(y0: float, y1: float, y_boxes: list[tuple[float, float]], margin: float = 2.0) -> bool:
    for by0, by1 in y_boxes:
        if y1 >= by0 - margin and y0 <= by1 + margin:
            return True
    return False


def _clean_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    s = s.replace("\u00a0", " ").replace("\xad", "")
    return re.sub(r"\s+", " ", s).strip()


def _spans_to_html(spans: list[dict]) -> str:
    """Convert line spans into inline HTML preserving bold/italic cleanly."""
    parts: list[tuple[str, str]] = []  # (style_tag, text) where style_tag in ('', 'strong', 'em', 'strong_em')
    for sp in spans:
        raw = sp.get("text", "")
        if not raw:
            continue
        fn = (sp.get("font") or "").lower()
        flags = sp.get("flags", 0)
        is_bold = ("bold" in fn or "black" in fn or bool(flags & 16))
        is_ital = ("ital" in fn or "oblique" in fn or bool(flags & 2))
        tag = "strong_em" if (is_bold and is_ital) else ("strong" if is_bold else ("em" if is_ital else ""))
        if parts and parts[-1][0] == tag:
            parts[-1] = (tag, parts[-1][1] + raw)
        else:
            parts.append((tag, raw))

    out = []
    for tag, txt in parts:
        esc = html.escape(unicodedata.normalize("NFC", txt).replace("\u00a0", " "))
        if not esc.strip():
            out.append(esc)
            continue
        if tag == "strong_em":
            out.append(f"<strong><em>{esc}</em></strong>")
        elif tag == "strong":
            out.append(f"<strong>{esc}</strong>")
        elif tag == "em":
            out.append(f"<em>{esc}</em>")
        else:
            out.append(esc)
    return "".join(out)


def _join_html_lines(prev_html: str, next_html: str, prev_plain: str) -> str:
    """Join two wrapped HTML line fragments smoothly (respecting compound trailing hyphens)."""
    p_plain = prev_plain.rstrip()
    # Strip trailing whitespace on prev_html, leading whitespace on next_html
    p_h = prev_html.rstrip()
    n_h = next_html.lstrip()
    if p_plain.endswith("-") and len(p_plain) >= 3 and p_plain[-2].isalpha():
        # Compound prefix split across line wrap (e.g. "self-" + "organizing", "higher-" + "level")
        return p_h + n_h
    return p_h + " " + n_h


def _strip_leading_bullet_html(line_html: str) -> str:
    """Remove leading bullet glyph (•) from HTML line fragment even if wrapped in tags."""
    # Try plain start first
    cleaned = re.sub(r"^(\s*(?:<(?:strong|em)>)*)\s*[•‣◦▪▫]\s*", r"\1", line_html, count=1)
    # Clean empty tags left behind
    cleaned = re.sub(r"<(strong|em)>\s*</\1>", "", cleaned)
    return cleaned.strip()


def _normalize_cell_html(raw_cell: str | None) -> str:
    if not raw_cell:
        return ""
    txt = unicodedata.normalize("NFC", raw_cell).replace("\u00a0", " ")
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in txt.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return ""
    # Rejoin wrapped lines inside table cells while preserving bullet breaks
    out_parts: list[str] = []
    for ln in lines:
        if ln.startswith(("•", "-", "*")) and out_parts:
            out_parts.append("<br/>" + html.escape(ln))
        elif out_parts and not out_parts[-1].endswith((".", "?", "!", ":", ";")):
            if out_parts[-1].endswith("-") and len(out_parts[-1]) >= 2 and out_parts[-1][-2].isalpha():
                out_parts[-1] = out_parts[-1] + html.escape(ln)
            else:
                out_parts[-1] = out_parts[-1] + " " + html.escape(ln)
        else:
            out_parts.append((" " if out_parts else "") + html.escape(ln))
    return "".join(out_parts).strip()


def _extract_p30_continued_table(page: fitz.Page, cap_y1: float, end_y: float) -> list[list[str]] | None:
    """Fallback extractor for unruled 2-column continuation table (Table 2.5.1 Continued on p30)."""
    lines = []
    for b in page.get_text("dict").get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            if y0 < cap_y1 or y1 > end_y:
                continue
            txt = _clean_text("".join(s.get("text", "") for s in ln.get("spans", [])))
            if not txt or _is_watermark_text(txt):
                continue
            lines.append((round(y0, 1), round(ln["bbox"][0], 1), txt))
    if not lines:
        return None
    lines.sort()
    # Group by horizontal rows (split left x<370 and right x>=370)
    rows: list[list[str]] = []
    cur_y = None
    cur_l, cur_r = [], []
    for y0, x0, txt in lines:
        if cur_y is None:
            cur_y = y0
        elif y0 - cur_y > 18.0:
            rows.append([" ".join(cur_l).strip(), " ".join(cur_r).strip()])
            cur_l, cur_r = [], []
        cur_y = y0
        if x0 < 370:
            cur_l.append(txt)
        else:
            cur_r.append(txt)
    if cur_l or cur_r:
        rows.append([" ".join(cur_l).strip(), " ".join(cur_r).strip()])
    return rows if len(rows) >= 2 else None


def _build_chapter_plan(doc: fitz.Document) -> list[dict]:
    """Define clean EPUB chapters aligned with BABOK Guide v3 structure."""
    total_pages = len(doc)
    # Build from PDF L1 TOC entries (1-based pages)
    l1 = [(t, p) for lvl, t, p in doc.get_toc() if lvl == 1]
    # Keep content chapters starting from Introduction (p11) onward; handle Cover + Frontmatter + TOC separately
    chapters = [
        {"id": "cover", "file": "text/ch00_cover.xhtml", "title": "Cover", "p_start": 1, "p_end": 1, "kind": "cover"},
        {"id": "front", "file": "text/ch00_frontmatter.xhtml", "title": "Front Matter & Preface", "p_start": 3, "p_end": 10, "kind": "front"},
        {"id": "toc", "file": "text/nav.xhtml", "title": "Table of Contents", "p_start": 5, "p_end": 8, "kind": "nav"},
    ]
    slug_map = {
        11: ("ch01_introduction", "Chapter 1: Introduction"),
        21: ("ch02_key_concepts", "Chapter 2: Business Analysis Key Concepts"),
        31: ("ch03_bapm", "Chapter 3: Business Analysis Planning and Monitoring"),
        63: ("ch04_elicitation", "Chapter 4: Elicitation and Collaboration"),
        85: ("ch05_rlcm", "Chapter 5: Requirements Life Cycle Management"),
        109: ("ch06_strategy", "Chapter 6: Strategy Analysis"),
        143: ("ch07_radd", "Chapter 7: Requirements Analysis and Design Definition"),
        173: ("ch08_solution_eval", "Chapter 8: Solution Evaluation"),
        197: ("ch09_competencies", "Chapter 9: Underlying Competencies"),
        227: ("ch10_techniques", "Chapter 10: Techniques"),
        377: ("ch11_perspectives", "Chapter 11: Perspectives"),
        451: ("ch12_glossary", "Appendix A: Glossary"),
        467: ("ch13_appendix_b", "Appendix B: Techniques to Task Mapping"),
        483: ("ch14_appendix_c", "Appendix C: Contributors"),
        493: ("ch15_appendix_d", "Appendix D: Summary of Changes from BABOK® Guide v 2.0"),
        503: ("ch16_index", "Index"),
    }
    body_l1 = [(t, p) for t, p in l1 if p >= 11]
    for idx, (title, p_start) in enumerate(body_l1):
        p_end = (body_l1[idx + 1][1] - 1) if idx + 1 < len(body_l1) else total_pages
        slug, nice_title = slug_map.get(p_start, (f"ch{idx+1:02d}", title))
        chapters.append({
            "id": slug,
            "file": f"text/{slug}.xhtml",
            "title": nice_title,
            "toc_title": title,
            "p_start": p_start,
            "p_end": p_end,
            "kind": "body",
        })
    return chapters


def _extract_page_items(
    page: fitz.Page,
    pno_1: int,
    images_out: dict[str, bytes],
    skip_printed_toc_pages: bool = True,
) -> list[dict]:
    """Extract ordered structured blocks from a single PDF page.

    Block dicts have keys:
      - kind: 'h1'|'h2'|'h3'|'h4'|'p'|'li'|'figure'|'table'
      - y_sort, col (0=left/main, 1=right)
      - ... payload
    """
    W, H = page.rect.width, page.rect.height

    # Printed TOC pages (p5..8) are replaced by hyperlinked EPUB nav.xhtml + toc.ncx
    if skip_printed_toc_pages and 5 <= pno_1 <= 8:
        return []

    # Appendix B landscape matrix pages (p468..482): render crisp upright rotated PNGs
    if 468 <= pno_1 <= 482 and W > H:
        clip = fitz.Rect(42, 42, W - 42, H - 42)
        mat = fitz.Matrix(200 / 72, 200 / 72).prerotate(90)
        pix = page.get_pixmap(clip=clip, matrix=mat, alpha=False)
        img_name = f"images/appb_p{pno_1:03d}.png"
        images_out[img_name] = pix.tobytes("png")
        sheet_num = pno_1 - 467
        return [{
            "kind": "figure",
            "img": img_name,
            "caption": f"Appendix B: Techniques to Task Mapping (Sheet {sheet_num} of 15)",
            "alt": f"Appendix B Techniques to Task Mapping Sheet {sheet_num}",
            "y0": 50.0,
            "y1": H - 50.0,
        }]

    # Collect raw horizontal lines first (filtering watermarks, headers/footers, margin side-tabs)
    raw_lines: list[dict] = []
    for b in page.get_text("dict").get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            x0, y0, x1, y1 = ln["bbox"]
            dir_v = tuple(round(v, 2) for v in ln.get("dir", (1.0, 0.0)))
            spans = ln.get("spans", [])
            txt = _clean_text("".join(s.get("text", "") for s in spans))
            if not txt:
                continue
            if _is_watermark_text(txt):
                continue
            if x1 <= 30.0 or x0 >= W - 30.0:
                continue
            if dir_v != (1.0, 0.0):
                continue
            s0 = spans[0] if spans else {}
            sz = round(s0.get("size", 11.5), 1)
            fn = s0.get("font", "")
            col_hex = hex(s0.get("color", 0))
            # Skip running header & footer page numbers
            if y0 < 40.0 and sz < 20.0:
                continue
            if y1 > H - 42.0:
                continue
            raw_lines.append({
                "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "txt": txt, "spans": spans, "font": fn, "size": sz, "color": col_hex,
            })

    raw_lines.sort(key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))

    # 1. Identify Figure captions (with optional 2nd wrapped caption line)
    fig_captions: list[dict] = []
    tbl_captions: list[dict] = []
    used_caption_idx: set[int] = set()

    for i, ln in enumerate(raw_lines):
        if i in used_caption_idx:
            continue
        txt = ln["txt"]
        if re.match(r"^Figure\s+\d+(?:\.\d+)*:", txt) and ln["x0"] >= 45.0:
            cap_txt = txt
            cap_y1 = ln["y1"]
            used_caption_idx.add(i)
            # Check wrapped 2nd line of caption
            if i + 1 < len(raw_lines):
                nxt = raw_lines[i + 1]
                if (
                    nxt["y0"] - cap_y1 < 7.0
                    and nxt["x0"] >= 140.0
                    and nxt["font"] == ln["font"]
                    and abs(nxt["size"] - ln["size"]) <= 0.5
                    and not re.match(r"^(Figure|Table)\s+\d+", nxt["txt"])
                ):
                    cap_txt = cap_txt + " " + nxt["txt"]
                    cap_y1 = nxt["y1"]
                    used_caption_idx.add(i + 1)
            fig_captions.append({"y0": ln["y0"], "y1": cap_y1, "txt": cap_txt})
        elif re.match(r"^Table\s+\d+(?:\.\d+)*:", txt) and ln["x0"] >= 45.0:
            cap_txt = txt
            cap_y1 = ln["y1"]
            used_caption_idx.add(i)
            if i + 1 < len(raw_lines):
                nxt = raw_lines[i + 1]
                if (
                    nxt["y0"] - cap_y1 < 7.0
                    and nxt["x0"] >= 140.0
                    and nxt["font"] == ln["font"]
                    and abs(nxt["size"] - ln["size"]) <= 0.5
                    and not re.match(r"^(Figure|Table)\s+\d+", nxt["txt"])
                ):
                    cap_txt = cap_txt + " " + nxt["txt"]
                    cap_y1 = nxt["y1"]
                    used_caption_idx.add(i + 1)
            tbl_captions.append({"y0": ln["y0"], "y1": cap_y1, "txt": cap_txt})

    # 2. Extract Figures & build Figure exclusion boxes
    items: list[dict] = []
    fig_excl_boxes: list[tuple[float, float, float, float]] = []
    fig_y_ranges: list[tuple[float, float]] = []

    draws = [
        dr["rect"]
        for dr in page.get_drawings()
        if dr["rect"].y0 > 42.0
        and dr["rect"].y1 < H - 42.0
        and dr["rect"].x0 > 30.0
        and dr["rect"].x1 < W - 30.0
        and (dr["rect"].width > 8.0 or dr["rect"].height > 8.0)
    ]

    for f_idx, fc in enumerate(fig_captions):
        next_cap_y = fig_captions[f_idx + 1]["y0"] if f_idx + 1 < len(fig_captions) else (H - 42.0)
        # Also stop before any Table caption below this figure
        for tc in tbl_captions:
            if fc["y1"] < tc["y0"] < next_cap_y:
                next_cap_y = tc["y0"]
        d_in = [r for r in draws if r.y0 >= fc["y1"] - 5.0 and r.y1 <= next_cap_y + 2.0]
        if not d_in:
            continue
        dx0 = min(r.x0 for r in d_in)
        dy0 = min(r.y0 for r in d_in)
        dx1 = max(r.x1 for r in d_in)
        dy1 = max(r.y1 for r in d_in)
        # Never let figure clip box swallow full-width body prose starting below the diagram
        body_prose_below = [
            ln["y0"]
            for ln in raw_lines
            if abs(ln["x0"] - 162.0) <= 3.0
            and 11.0 <= ln["size"] <= 12.0
            and (ln["x1"] - ln["x0"]) >= 120.0
            and ln["y0"] >= dy1 - 2.0
        ]
        max_clip_y1 = min(H - 42.0, dy1 + 5.0)
        if body_prose_below:
            max_clip_y1 = min(max_clip_y1, min(body_prose_below) - 2.0)
        # Expand slightly to include any edge diagram labels
        clip_rect = fitz.Rect(
            max(34.0, dx0 - 8.0),
            max(42.0, dy0 - 6.0),
            min(W - 34.0, dx1 + 8.0),
            max(dy0 + 10.0, max_clip_y1),
        )
        pix = page.get_pixmap(clip=clip_rect, dpi=200, alpha=False)
        img_name = f"images/fig_p{pno_1:03d}_{f_idx+1}.png"
        images_out[img_name] = pix.tobytes("png")
        items.append({
            "kind": "figure",
            "img": img_name,
            "caption": fc["txt"],
            "alt": fc["txt"],
            "y0": fc["y0"],
            "y1": clip_rect.y1,
        })
        fig_excl_boxes.append((30.0, fc["y0"] - 1.5, W - 30.0, clip_rect.y1 + 0.5))
        fig_y_ranges.append((fc["y0"] - 1.5, clip_rect.y1 + 0.5))

    # 3. Extract Tables (filtering false positives inside Figures)
    tbl_excl_boxes: list[tuple[float, float, float, float]] = []
    tbl_y_ranges: list[tuple[float, float]] = []
    matched_tbl_caps: set[int] = set()

    found_tables = []
    for t in page.find_tables().tables:
        tb = t.bbox
        if _rect_overlaps_any(tb, fig_excl_boxes, min_frac=0.35):
            continue
        if t.row_count <= 1 and (tb[3] - tb[1]) < 35.0:
            continue
        rows = t.extract() or []
        # Remove completely empty rows
        clean_rows = [r for r in rows if any((c or "").strip() for c in r)]
        if not clean_rows:
            continue
        found_tables.append((tb, clean_rows))

    found_tables.sort(key=lambda x: x[0][1])

    for tb, rows in found_tables:
        cap_txt = None
        cap_y0 = tb[1]
        for ci, tc in enumerate(tbl_captions):
            if ci in matched_tbl_caps:
                continue
            if tc["y1"] - 4.0 <= tb[1] <= tc["y1"] + 38.0:
                cap_txt = tc["txt"]
                cap_y0 = tc["y0"]
                matched_tbl_caps.add(ci)
                break
        items.append({
            "kind": "table",
            "caption": cap_txt,
            "rows": rows,
            "y0": cap_y0,
            "y1": tb[3],
        })
        tbl_excl_boxes.append((tb[0] - 4.0, cap_y0 - 2.0, tb[2] + 4.0, tb[3] + 4.0))
        tbl_y_ranges.append((cap_y0 - 2.0, tb[3] + 4.0))

    # Fallback for any Table caption that find_tables() missed (specifically p30 Table 2.5.1 Continued)
    for ci, tc in enumerate(tbl_captions):
        if ci in matched_tbl_caps:
            continue
        next_y = H - 42.0
        for fc in fig_captions:
            if tc["y1"] < fc["y0"] < next_y:
                next_y = fc["y0"]
        # Find where normal body prose at x0=162 starts after the 2-col table
        for ln in raw_lines:
            if ln["y0"] > tc["y1"] + 30.0 and abs(ln["x0"] - 162.0) <= 2.0 and ln["size"] >= 11.5:
                # Check if there is a right-col line at same y
                has_right = any(
                    abs(r["y0"] - ln["y0"]) < 4.0 and r["x0"] >= 350.0
                    for r in raw_lines
                )
                if not has_right and ln["x1"] > 420.0:
                    next_y = min(next_y, ln["y0"] - 4.0)
                    break
        rows = _extract_p30_continued_table(page, tc["y1"] + 2.0, next_y)
        if rows:
            items.append({
                "kind": "table",
                "caption": tc["txt"],
                "rows": rows,
                "y0": tc["y0"],
                "y1": next_y,
            })
            tbl_excl_boxes.append((50.0, tc["y0"] - 2.0, W - 40.0, next_y + 2.0))
            tbl_y_ranges.append((tc["y0"] - 2.0, next_y + 2.0))

    # 4. Filter remaining raw_lines outside Figures and Tables
    rem_lines: list[dict] = []
    for i, ln in enumerate(raw_lines):
        if i in used_caption_idx:
            continue
        is_full_prose = (
            abs(ln["x0"] - 162.0) <= 3.0
            and 11.0 <= ln["size"] <= 12.0
            and (ln["x1"] - ln["x0"]) >= 120.0
        )
        in_fig = _y_overlaps_any(ln["y0"], ln["y1"], fig_y_ranges, margin=0.0 if is_full_prose else 1.0)
        if in_fig:
            continue
        if _rect_overlaps_any((ln["x0"], ln["y0"], ln["x1"], ln["y1"]), tbl_excl_boxes, min_frac=0.35):
            continue
        rem_lines.append(ln)

    # 5. Pair left-margin section numbers (x0 < 150) with right-column heading lines on same baseline (bi-directional)
    rem_lines.sort(key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))
    paired_partners: dict[int, int] = {}  # partner_idx -> margin_num_idx
    used_margin_idx: set[int] = set()
    for i, ln in enumerate(rem_lines):
        if ln["x0"] < 150.0 and ln["size"] >= 11.5 and ("Bold" in ln["font"] or "Black" in ln["font"]):
            best_j = None
            best_dist = 999.0
            for j, cand in enumerate(rem_lines):
                if j == i or j in paired_partners or cand["x0"] < 150.0:
                    continue
                d_y1 = abs(cand["y1"] - ln["y1"])
                d_y0 = abs(cand["y0"] - ln["y0"])
                if d_y1 <= 6.5 or d_y0 <= 8.0:
                    dist = min(d_y1, d_y0)
                    if dist < best_dist:
                        best_dist = dist
                        best_j = j
            if best_j is not None:
                paired_partners[best_j] = i
                used_margin_idx.add(i)

    merged_lines: list[dict] = []
    for idx, ln in enumerate(rem_lines):
        if idx in used_margin_idx:
            continue
        if idx in paired_partners:
            m_ln = rem_lines[paired_partners[idx]]
            combined = dict(ln)
            combined["txt"] = f"{m_ln['txt']} {ln['txt']}"
            combined["spans"] = m_ln["spans"] + [{"text": " ", "font": ln["font"], "size": ln["size"], "flags": 0}] + ln["spans"]
            combined["size"] = max(m_ln["size"], ln["size"])
            combined["from_margin_num"] = True
            merged_lines.append(combined)
            continue
        merged_lines.append(ln)

    # 6. Merge inline superscript/subscript fragments (e.g. ® / ™) on the same visual line
    col_merged: list[dict] = []
    for ln in merged_lines:
        if col_merged:
            prev = col_merged[-1]
            same_y = (ln["y0"] <= prev["y1"] - 2.5 and ln["y1"] >= prev["y0"] - 2.5)
            to_right = ln["x0"] >= prev["x1"] - 4.0 and (ln["x0"] - prev["x1"]) <= 18.0
            if same_y and to_right and not ln.get("from_margin_num"):
                gap_str = "" if (ln["x0"] - prev["x1"]) < 2.0 else " "
                prev["txt"] = prev["txt"] + gap_str + ln["txt"]
                if gap_str:
                    prev["spans"] = prev["spans"] + [{"text": " ", "font": prev["font"], "size": prev["size"], "flags": 0}] + ln["spans"]
                else:
                    prev["spans"] = prev["spans"] + ln["spans"]
                prev["x1"] = max(prev["x1"], ln["x1"])
                prev["y1"] = max(prev["y1"], ln["y1"])
                continue
        col_merged.append(ln)

    # 7. Handle 2-column pages (Contributors p483..492 & Index p503..510), full-width pages (Preface/Back Cover),
    # left-margin sidebars, and inline 2-column bullet lists
    def _reorder_inline_two_col_bullets(lines_in: list[dict]) -> list[dict]:
        """Reorder inline 2-column bullet regions so left column reads completely before right column."""
        ordered = sorted(lines_in, key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))
        # Identify right-column bullet lines (x0 >= 320 starting with bullet)
        right_bullets = [ln for ln in ordered if ln["x0"] >= 320.0 and ln["txt"].startswith(("•", "‣", "◦", "▪", "▫"))]
        if not right_bullets:
            return ordered
        # Build vertical bands from contiguous right-column bullet clusters
        rb_sorted = sorted(right_bullets, key=lambda r: r["y0"])
        bands: list[list[float]] = []
        for rb in rb_sorted:
            if not bands or rb["y0"] - bands[-1][1] > 42.0:
                bands.append([rb["y0"] - 6.0, rb["y1"] + 18.0, rb["x0"]])
            else:
                bands[-1][1] = max(bands[-1][1], rb["y1"] + 18.0)
                bands[-1][2] = min(bands[-1][2], rb["x0"])

        # Refine each band so it only covers lines strictly inside the 2-col bullet block (stop at full-width prose)
        valid_bands: list[tuple[float, float, float]] = []
        for by0, by1, rx0 in bands:
            band_lines = [ln for ln in ordered if by0 <= ln["y0"] <= by1]
            # Trim tail lines after the last bullet/wrapped-bullet (e.g. prose starting at x0 <= 165)
            trimmed = []
            for ln in band_lines:
                if ln["x0"] <= 166.0 and not ln["txt"].startswith(("•", "‣", "◦", "▪", "▫")) and ln["x1"] >= rx0:
                    if trimmed:
                        break
                    continue
                trimmed.append(ln)
            has_left = any(ln["x0"] < rx0 - 20.0 and ln["txt"].startswith(("•", "‣", "◦", "▪", "▫")) for ln in trimmed)
            has_right = any(ln["x0"] >= rx0 - 10.0 and ln["txt"].startswith(("•", "‣", "◦", "▪", "▫")) for ln in trimmed)
            if has_left and has_right and trimmed:
                valid_bands.append((min(ln["y0"] for ln in trimmed) - 1.0, max(ln["y1"] for ln in trimmed) + 1.0, rx0 - 15.0))

        if not valid_bands:
            return ordered

        out_lines: list[dict] = []
        consumed: set[int] = set()
        for idx, ln in enumerate(ordered):
            if idx in consumed:
                continue
            matched_band = None
            for bi, (by0, by1, split_x) in enumerate(valid_bands):
                if by0 <= ln["y0"] <= by1:
                    matched_band = (bi, by0, by1, split_x)
                    break
            if matched_band is None:
                out_lines.append(ln)
                consumed.add(idx)
                continue
            _, by0, by1, split_x = matched_band
            left_b = []
            right_b = []
            for j in range(idx, len(ordered)):
                if j in consumed:
                    continue
                cand = ordered[j]
                if by0 <= cand["y0"] <= by1:
                    # Do not pull full-width prose crossing into right col
                    if cand["x0"] <= 166.0 and not cand["txt"].startswith(("•", "‣", "◦", "▪", "▫")) and cand["x1"] >= split_x + 15.0:
                        break
                    consumed.add(j)
                    if cand["x0"] < split_x:
                        left_b.append(cand)
                    else:
                        right_b.append(cand)
            out_lines.extend(left_b)
            out_lines.extend(right_b)
        return out_lines

    is_two_col = pno_1 >= 483 and sum(1 for ln in col_merged if ln["x0"] >= 350.0) >= 4
    left_body_cnt = sum(
        1 for ln in col_merged if 50.0 <= ln["x0"] <= 90.0 and ln["x1"] > 200.0 and 10.0 <= ln["size"] <= 12.5
    )
    main_body_cnt = sum(
        1 for ln in col_merged if 158.0 <= ln["x0"] <= 210.0 and ln["x1"] > 250.0 and 10.0 <= ln["size"] <= 12.5
    )
    is_full_width = (left_body_cnt >= 2 and main_body_cnt == 0)

    if is_two_col:
        left_col = sorted([ln for ln in col_merged if ln["x0"] < 350.0], key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))
        right_col = sorted([ln for ln in col_merged if ln["x0"] >= 350.0], key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))
        ordered_groups = [(0, left_col), (1, right_col)]
    elif is_full_width:
        main_col = sorted(col_merged, key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))
        ordered_groups = [(0, main_col)]
    else:
        # Separate genuine left-margin callout/sidebar notes (x1 <= 155, non-heading) from main column
        def _is_sidebar_line(ln: dict) -> bool:
            if ln["x1"] > 155.0 or ln.get("from_margin_num"):
                return False
            if ln["size"] >= 13.5 and ("Bold" in ln["font"] or "Black" in ln["font"]):
                return False
            if re.match(r"^\d+(?:\.\d+)*$", ln["txt"]):
                return False
            return True

        sidebar_col = sorted([ln for ln in col_merged if _is_sidebar_line(ln)], key=lambda r: (round(r["y0"], 1), round(r["x0"], 1)))
        main_col = _reorder_inline_two_col_bullets([ln for ln in col_merged if not _is_sidebar_line(ln)])
        ordered_groups = [(0, main_col)]
        if sidebar_col:
            ordered_groups.append((1, sidebar_col))

    # 8. Group lines into headings, list items, and unwrapped paragraphs
    for col_id, col_lines in ordered_groups:
        cur_block: dict | None = None
        is_sidebar_group = (not is_two_col and not is_full_width and col_id == 1)

        def flush_block():
            nonlocal cur_block
            if cur_block is not None:
                if is_sidebar_group and cur_block["kind"] == "p":
                    cur_block["kind"] = "aside"
                items.append(cur_block)
                cur_block = None

        for ln in col_lines:
            txt = ln["txt"]
            sz = ln["size"]
            fn = ln["font"]
            col_hex = ln["color"]
            x0 = ln["x0"]
            line_html = _spans_to_html(ln["spans"])

            # Detect headings
            h_kind = None
            if sz >= 22.0 and ("Bold" in fn or "Black" in fn):
                h_kind = "h1"
            elif sz >= 16.0 and ("Bold" in fn or "Black" in fn):
                h_kind = "h2"
            elif sz >= 13.5 and ("Bold" in fn or "Black" in fn):
                h_kind = "h3"
            elif sz >= 11.0 and "BoldCn" in fn and col_hex == "0x364f4f" and not txt.startswith("•"):
                h_kind = "h4"

            if h_kind:
                # Merge multi-line heading of same level & close y0
                if (
                    cur_block is not None
                    and cur_block["kind"] == h_kind
                    and ln["y0"] - cur_block["y1"] <= 16.0
                ):
                    prev_plain = cur_block["txt"]
                    cur_block["txt"] = prev_plain + " " + txt
                    cur_block["html"] = _join_html_lines(cur_block["html"], html.escape(txt), prev_plain)
                    cur_block["y1"] = max(cur_block["y1"], ln["y1"])
                else:
                    flush_block()
                    cur_block = {
                        "kind": h_kind,
                        "txt": txt,
                        "html": html.escape(txt),
                        "y0": ln["y0"],
                        "y1": ln["y1"],
                        "x0": x0,
                        "col": col_id,
                    }
                continue

            # Detect bullet list item
            if txt.startswith(("•", "‣", "◦", "▪", "▫")):
                flush_block()
                clean_li_txt = re.sub(r"^[•‣◦▪▫]\s*", "", txt).strip()
                clean_li_html = _strip_leading_bullet_html(line_html)
                cur_block = {
                    "kind": "li",
                    "txt": clean_li_txt,
                    "html": clean_li_html,
                    "y0": ln["y0"],
                    "y1": ln["y1"],
                    "x0": x0,
                    "col": col_id,
                }
                continue

            # Normal body / glossary / index line
            y_gap = (ln["y0"] - cur_block["y1"]) if cur_block is not None else 999.0
            is_continuation = False
            if cur_block is not None and cur_block["kind"] in ("p", "li"):
                if cur_block["kind"] == "li":
                    # Hanging indent continuation of bullet item (same column: x0 >= cur_x0 + 4 and within 35pt)
                    if -2.0 <= y_gap <= 6.5 and cur_block["x0"] + 4.0 <= x0 <= cur_block["x0"] + 35.0:
                        is_continuation = True
                else:
                    # Same paragraph continuation
                    if is_two_col and pno_1 >= 503:
                        if 0.0 <= y_gap <= 5.5 and x0 > cur_block["x0"] + 1.5:
                            is_continuation = True
                    elif 451 <= pno_1 <= 466:
                        if 0.0 <= y_gap <= 6.5 and x0 >= 175.0:
                            is_continuation = True
                    elif is_sidebar_group:
                        if -2.0 <= y_gap <= 6.5:
                            is_continuation = True
                    else:
                        if -2.0 <= y_gap <= 7.0:
                            is_continuation = True

            if is_continuation:
                prev_plain = cur_block["txt"]
                if prev_plain.endswith("-") and len(prev_plain) >= 3 and prev_plain[-2].isalpha():
                    cur_block["txt"] = prev_plain + txt
                else:
                    cur_block["txt"] = prev_plain + " " + txt
                cur_block["html"] = _join_html_lines(cur_block["html"], line_html, prev_plain)
                cur_block["y1"] = max(cur_block["y1"], ln["y1"])
            else:
                flush_block()
                cur_block = {
                    "kind": "p",
                    "txt": txt,
                    "html": line_html,
                    "y0": ln["y0"],
                    "y1": ln["y1"],
                    "x0": x0,
                    "col": col_id,
                    "hanging_cont": (x0 in (171.0, 189.0, 207.0) or (170.0 <= x0 <= 212.0 and pno_1 < 451)),
                }

        flush_block()

    # Sort items in reading order:
    # - For two-col pages: figures/tables, then col 0, then col 1.
    # - For single-col pages: preserve the exact order of col 0 (so inline 2-col bullet lists stay left-then-right),
    #   interleaving figures, tables, and genuine sidebar notes cleanly by their y0!
    if is_two_col:
        non_prose = [it for it in items if it["kind"] in ("figure", "table")]
        prose_0 = [it for it in items if it.get("col", 0) == 0 and it["kind"] not in ("figure", "table")]
        prose_1 = [it for it in items if it.get("col", 0) == 1 and it["kind"] not in ("figure", "table")]
        prose_0.sort(key=lambda it: it["y0"])
        prose_1.sort(key=lambda it: it["y0"])
        return non_prose + prose_0 + prose_1
    prose_0 = [it for it in items if it.get("col", 0) == 0 and it["kind"] not in ("figure", "table", "aside")]
    float_items = [it for it in items if it["kind"] in ("figure", "table", "aside")]
    float_items.sort(key=lambda it: it["y0"])
    # Merge float_items into prose_0 at their natural y0 without disturbing inline 2-col bullet order
    result: list[dict] = []
    fi = 0
    for it in prose_0:
        while fi < len(float_items) and float_items[fi]["y0"] <= it["y0"]:
            result.append(float_items[fi])
            fi += 1
        result.append(it)
    while fi < len(float_items):
        result.append(float_items[fi])
        fi += 1
    return result


def _merge_cross_page_blocks(blocks: list[dict]) -> list[dict]:
    """Merge paragraphs/list items split mid-sentence across PDF page boundaries."""
    merged: list[dict] = []
    for blk in blocks:
        if not merged:
            merged.append(blk)
            continue
        prev = merged[-1]
        # Merge page-split <p> -> <p> (including Glossary hanging-indent continuations across pages)
        is_glossary_cont = (451 <= prev.get("_page", 0) <= 466 and blk.get("x0", 0) >= 175.0)
        if (
            prev["kind"] == "p"
            and blk["kind"] == "p"
            and prev.get("_page", 0) + 1 == blk.get("_page", 0)
            and (prev.get("_page", 0) < 451 or is_glossary_cont or prev.get("_page", 0) >= 511)
        ):
            ptxt = prev["txt"].rstrip()
            if (
                len(ptxt) >= 25
                and not ptxt.endswith((".", "?", "!", ":", ";", "”", '"', ")", "]", "®", "™"))
                and not re.match(r"^(Chapter|Part|Table|Figure|Appendix)\b", blk["txt"])
            ):
                if ptxt.endswith("-") and len(ptxt) >= 3 and ptxt[-2].isalpha():
                    prev["txt"] = ptxt + blk["txt"]
                else:
                    prev["txt"] = ptxt + " " + blk["txt"]
                prev["html"] = _join_html_lines(prev["html"], blk["html"], ptxt)
                prev["_page"] = blk["_page"]
                continue

        # Merge page-split <li> -> hanging continuation <p>
        if (
            prev["kind"] == "li"
            and blk["kind"] == "p"
            and blk.get("hanging_cont")
            and prev.get("_page", 0) + 1 == blk.get("_page", 0)
        ):
            ptxt = prev["txt"].rstrip()
            if not ptxt.endswith((".", "?", "!", ":", ";", "”", '"', ")")):
                if ptxt.endswith("-") and len(ptxt) >= 3 and ptxt[-2].isalpha():
                    prev["txt"] = ptxt + blk["txt"]
                else:
                    prev["txt"] = ptxt + " " + blk["txt"]
                prev["html"] = _join_html_lines(prev["html"], blk["html"], ptxt)
                prev["_page"] = blk["_page"]
                continue

        merged.append(blk)
    return merged


def _norm_heading_key(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower()
    s = re.sub(r"[®™©]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _render_blocks_to_xhtml(
    title: str,
    blocks: list[dict],
    toc_targets_on_pages: list[tuple[int, str, str]],  # (page_1, toc_label, anchor_id)
    chapter_h1_title: str | None = None,
) -> str:
    """Render structured chapter blocks into valid XHTML 1.1 / EPUB3 document."""
    # Map TOC entries to matching heading blocks or page-start anchors
    assigned_ids: dict[int, list[str]] = defaultdict(list)
    used_toc_idx: set[int] = set()

    for b_idx, blk in enumerate(blocks):
        if blk["kind"] not in ("h1", "h2", "h3", "h4"):
            continue
        b_key = _norm_heading_key(blk["txt"])
        b_page = blk.get("_page", 0)
        for ti, (tp, tlbl, aid) in enumerate(toc_targets_on_pages):
            if ti in used_toc_idx:
                continue
            if abs(b_page - tp) <= 1:
                t_key = _norm_heading_key(tlbl)
                if t_key == b_key or (len(t_key) >= 6 and (t_key in b_key or b_key in t_key)):
                    if "id" not in blk:
                        blk["id"] = aid
                    else:
                        assigned_ids[b_idx].append(aid)
                    used_toc_idx.add(ti)
                    break

    # Any TOC entry whose heading text didn't match gets a clean anchor placed on its page
    page_first_block: dict[int, int] = {}
    for b_idx, blk in enumerate(blocks):
        p = blk.get("_page", 0)
        if p and p not in page_first_block:
            page_first_block[p] = b_idx

    trailing_anchors: list[str] = []
    for ti, (tp, _tlbl, aid) in enumerate(toc_targets_on_pages):
        if ti in used_toc_idx:
            continue
        if tp in page_first_block:
            assigned_ids[page_first_block[tp]].append(aid)
        else:
            trailing_anchors.append(aid)

    body_lines: list[str] = []
    # Ensure chapter starts with an H1 if first heading isn't h1
    has_h1 = any(b["kind"] == "h1" for b in blocks[:5])
    if chapter_h1_title and not has_h1:
        body_lines.append(f'  <h1>{html.escape(chapter_h1_title)}</h1>')

    in_ul = False
    for b_idx, blk in enumerate(blocks):
        extra_anchors = "".join(f'<span id="{html.escape(a)}"></span>' for a in assigned_ids.get(b_idx, []))
        kind = blk["kind"]
        if kind != "li" and in_ul:
            body_lines.append("  </ul>")
            in_ul = False

        if kind in ("h1", "h2", "h3", "h4"):
            id_attr = f' id="{html.escape(blk["id"])}"' if blk.get("id") else ""
            body_lines.append(f'  <{kind}{id_attr}>{extra_anchors}{blk["html"]}</{kind}>')
        elif kind == "li":
            if not in_ul:
                body_lines.append("  <ul>")
                in_ul = True
            body_lines.append(f'    <li>{extra_anchors}{blk["html"]}</li>')
        elif kind == "p":
            body_lines.append(f'  <p>{extra_anchors}{blk["html"]}</p>')
        elif kind == "aside":
            body_lines.append(f'  <aside class="margin-note">{extra_anchors}<p>{blk["html"]}</p></aside>')
        elif kind == "figure":
            cap = html.escape(blk["caption"])
            alt = html.escape(blk["alt"])
            img = html.escape(blk["img"])
            body_lines.append(f'  <figure>{extra_anchors}')
            body_lines.append(f'    <img src="../{img}" alt="{alt}"/>')
            body_lines.append(f'    <figcaption>{cap}</figcaption>')
            body_lines.append("  </figure>")
        elif kind == "table":
            if blk.get("caption"):
                body_lines.append(f'  <p class="table-caption">{extra_anchors}<strong>{html.escape(blk["caption"])}</strong></p>')
                extra_anchors = ""
            rows = blk["rows"]
            body_lines.append("  <table>")
            if len(rows) >= 2:
                body_lines.append("    <thead><tr>" + "".join(f"<th>{_normalize_cell_html(c)}</th>" for c in rows[0]) + "</tr></thead>")
                body_lines.append("    <tbody>")
                for row in rows[1:]:
                    body_lines.append("      <tr>" + "".join(f"<td>{_normalize_cell_html(c)}</td>" for c in row) + "</tr>")
                body_lines.append("    </tbody>")
            else:
                body_lines.append("    <tbody>")
                for row in rows:
                    body_lines.append("      <tr>" + "".join(f"<td>{_normalize_cell_html(c)}</td>" for c in row) + "</tr>")
                body_lines.append("    </tbody>")
            body_lines.append("  </table>")

    if in_ul:
        body_lines.append("  </ul>")
    if trailing_anchors:
        body_lines.append("  <p>" + "".join(f'<span id="{html.escape(a)}"></span>' for a in trailing_anchors) + "</p>")

    body_str = "\n".join(body_lines)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">\n'
        "<head>\n"
        f"  <title>{html.escape(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../styles/style.css"/>\n'
        "</head>\n"
        "<body>\n"
        f"{body_str}\n"
        "</body>\n"
        "</html>\n"
    )


def _build_toc_tree(doc_toc: list, chapters: list[dict]) -> list[dict]:
    """Map PDF doc.get_toc() entries to chapter files and unique anchor IDs."""
    # Find body chapter for a 1-based page number
    def page_to_file(p: int) -> str:
        if 5 <= p <= 8:
            return "text/nav.xhtml"
        for ch in chapters:
            if ch["kind"] == "body" and ch["p_start"] <= p <= ch["p_end"]:
                return ch["file"]
        return "text/ch01_introduction.xhtml"

    nodes: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for idx, (lvl, title, page_1) in enumerate(doc_toc, start=1):
        target_file = page_to_file(page_1)
        aid = f"toc_{idx:04d}"
        node = {
            "level": lvl,
            "label": _clean_text(title),
            "page": page_1,
            "file": target_file,
            "aid": aid,
            "children": [],
        }
        while stack and stack[-1][0] >= lvl:
            stack.pop()
        if stack:
            stack[-1][1]["children"].append(node)
        else:
            nodes.append(node)
        stack.append((lvl, node))
    return nodes


def _render_nav_xhtml(toc_tree: list[dict], book_title: str) -> str:
    def render_ol(nodes: list[dict], indent: int = 4) -> str:
        pad = " " * indent
        lines = [f"{pad}<ol>"]
        for n in nodes:
            rel = posixpath.basename(n["file"])
            href = rel if n["file"] == "text/nav.xhtml" else f"{rel}#{n['aid']}"
            lbl = html.escape(n["label"])
            if n["children"]:
                lines.append(f'{pad}  <li><a href="{href}">{lbl}</a>')
                lines.append(render_ol(n["children"], indent + 4))
                lines.append(f"{pad}  </li>")
            else:
                lines.append(f'{pad}  <li><a href="{href}">{lbl}</a></li>')
        lines.append(f"{pad}</ol>")
        return "\n".join(lines)

    nav_ol = render_ol(toc_tree, 4)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">\n'
        "<head>\n"
        f"  <title>{html.escape(book_title)} — Table of Contents</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../styles/style.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <nav epub:type="toc" role="doc-toc" id="toc">\n'
        "    <h1>Table of Contents</h1>\n"
        f"{nav_ol}\n"
        "  </nav>\n"
        "</body>\n"
        "</html>\n"
    )


def _render_toc_ncx(toc_tree: list[dict], book_title: str, uid: str) -> str:
    play_order = [0]

    def max_depth(nodes: list[dict], d: int = 1) -> int:
        if not nodes:
            return d - 1
        return max(max_depth(n["children"], d + 1) for n in nodes)

    def render_nps(nodes: list[dict], indent: int = 4) -> str:
        pad = " " * indent
        out = []
        for n in nodes:
            play_order[0] += 1
            po = play_order[0]
            src = n["file"] if n["file"] == "text/nav.xhtml" else f"{n['file']}#{n['aid']}"
            out.append(f'{pad}<navPoint id="np_{po}" playOrder="{po}">')
            out.append(f"{pad}  <navLabel><text>{html.escape(n['label'])}</text></navLabel>")
            out.append(f'{pad}  <content src="{html.escape(src)}"/>')
            if n["children"]:
                out.append(render_nps(n["children"], indent + 2))
            out.append(f"{pad}</navPoint>")
        return "\n".join(out)

    depth = max(1, max_depth(toc_tree))
    nps = render_nps(toc_tree)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="en">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="{html.escape(uid)}"/>\n'
        f'    <meta name="dtb:depth" content="{depth}"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        "  </head>\n"
        f"  <docTitle><text>{html.escape(book_title)}</text></docTitle>\n"
        "  <navMap>\n"
        f"{nps}\n"
        "  </navMap>\n"
        "</ncx>\n"
    )


def convert_pdf_to_clean_epub(pdf_path: str, out_epub_path: str) -> dict:
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    doc = fitz.open(pdf_path)
    book_title = "A Guide to the Business Analysis Body of Knowledge (BABOK Guide) v3"
    author = "International Institute of Business Analysis (IIBA)"
    uid = "urn:uuid:babok-guide-v3-iiba-clean-source"

    chapters = _build_chapter_plan(doc)
    toc_tree = _build_toc_tree(doc.get_toc(), chapters)

    # Flatten TOC nodes by target file for anchor placement
    file_toc_targets: dict[str, list[tuple[int, str, str]]] = defaultdict(list)

    def collect_targets(nodes: list[dict]):
        for n in nodes:
            file_toc_targets[n["file"]].append((n["page"], n["label"], n["aid"]))
            collect_targets(n["children"])

    collect_targets(toc_tree)

    images_out: dict[str, bytes] = {}
    xhtml_out: dict[str, str] = {}

    # 1. Cover image from page 1
    cover_pix = doc[0].get_pixmap(dpi=150, alpha=False)
    images_out["images/cover.jpg"] = cover_pix.tobytes("jpeg", jpg_quality=90)

    xhtml_out["text/ch00_cover.xhtml"] = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" lang="en" xml:lang="en">\n'
        "<head>\n"
        f"  <title>{html.escape(book_title)} — Cover</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../styles/style.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <div class="cover-wrap"><img src="../images/cover.jpg" alt="BABOK Guide v3 Cover"/></div>\n'
        "</body>\n"
        "</html>\n"
    )

    # 2. Nav TOC
    xhtml_out["text/nav.xhtml"] = _render_nav_xhtml(toc_tree, book_title)

    # 3. Extract Front Matter + Body Chapters
    stats = {
        "pages": len(doc),
        "chapters": 0,
        "paragraphs": 0,
        "headings": 0,
        "list_items": 0,
        "figures": 0,
        "tables": 0,
    }

    for ch in chapters:
        if ch["kind"] in ("cover", "nav"):
            continue
        all_blocks: list[dict] = []
        for pno_1 in range(ch["p_start"], ch["p_end"] + 1):
            page_items = _extract_page_items(doc[pno_1 - 1], pno_1, images_out, skip_printed_toc_pages=True)
            for it in page_items:
                it["_page"] = pno_1
            all_blocks.extend(page_items)

        merged_blocks = _merge_cross_page_blocks(all_blocks)
        for b in merged_blocks:
            if b["kind"] == "p":
                stats["paragraphs"] += 1
            elif b["kind"] in ("h1", "h2", "h3", "h4"):
                stats["headings"] += 1
            elif b["kind"] == "li":
                stats["list_items"] += 1
            elif b["kind"] == "figure":
                stats["figures"] += 1
            elif b["kind"] == "table":
                stats["tables"] += 1

        xhtml_out[ch["file"]] = _render_blocks_to_xhtml(
            ch["title"],
            merged_blocks,
            file_toc_targets.get(ch["file"], []),
            chapter_h1_title=ch["title"] if ch["kind"] == "body" else None,
        )

    stats["chapters"] = len(chapters)

    # 4. Build OPF & NCX
    manifest_items = [
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '    <item id="css" href="styles/style.css" media-type="text/css"/>',
        '    <item id="cover-image" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
    ]
    spine_items = []
    for ch in chapters:
        mid = f"item_{ch['id']}"
        props = ' properties="nav"' if ch["kind"] == "nav" else ""
        manifest_items.append(f'    <item id="{mid}" href="{ch["file"]}" media-type="application/xhtml+xml"{props}/>')
        spine_items.append(f'    <itemref idref="{mid}"/>')

    for img_path in sorted(images_out):
        if img_path == "images/cover.jpg":
            continue
        iid = re.sub(r"[^a-zA-Z0-9_]", "_", img_path)
        manifest_items.append(f'    <item id="{iid}" href="{img_path}" media-type="image/png"/>')

    opf_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="BookId">{html.escape(uid)}</dc:identifier>\n'
        f'    <dc:title>{html.escape(book_title)}</dc:title>\n'
        f'    <dc:creator>{html.escape(author)}</dc:creator>\n'
        '    <dc:language>en</dc:language>\n'
        '    <meta property="dcterms:modified">2026-12-13T00:00:00Z</meta>\n'
        '    <meta name="cover" content="cover-image"/>\n'
        '  </metadata>\n'
        '  <manifest>\n'
        + "\n".join(manifest_items)
        + "\n  </manifest>\n"
        '  <spine toc="ncx">\n'
        + "\n".join(spine_items)
        + "\n  </spine>\n"
        "</package>\n"
    )

    ncx_xml = _render_toc_ncx(toc_tree, book_title, uid)

    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )

    # 5. Write EPUB zip safely
    os.makedirs(os.path.dirname(os.path.abspath(out_epub_path)), exist_ok=True)
    tmp_epub = out_epub_path + ".tmp"
    with zipfile.ZipFile(tmp_epub, "w") as zf:
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", ncx_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/styles/style.css", CLEAN_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for path, content in sorted(xhtml_out.items()):
            zf.writestr(f"OEBPS/{path}", content.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for path, raw_bytes in sorted(images_out.items()):
            zf.writestr(f"OEBPS/{path}", raw_bytes, compress_type=zipfile.ZIP_DEFLATED)

    # Validate XML well-formedness before committing
    with zipfile.ZipFile(tmp_epub, "r") as zf:
        for name in zf.namelist():
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                ET.fromstring(zf.read(name))

    os.replace(tmp_epub, out_epub_path)
    stats["output_epub"] = out_epub_path
    stats["size_bytes"] = os.path.getsize(out_epub_path)
    stats["ncx_entries"] = sum(1 for _ in doc.get_toc())
    return stats


def main():
    parser = argparse.ArgumentParser(description="Convert structured technical PDF (BABOK v3) to clean source EPUB.")
    parser.add_argument("pdf_path", help="Input PDF path.")
    parser.add_argument("out_epub", help="Output clean source EPUB path.")
    parser.add_argument("--json", action="store_true", help="Output JSON metrics.")
    args = parser.parse_args()

    res = convert_pdf_to_clean_epub(args.pdf_path, args.out_epub)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
