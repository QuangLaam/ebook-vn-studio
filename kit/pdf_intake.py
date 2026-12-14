"""100% offline Pre-PDF Intake Gate & structural manifest inspector (independent of ebook-convert).

Runs directly under Python 3 with PyMuPDF (`fitz`), or auto-delegates to system `python3`
when imported inside Calibre's embedded Python runtime (`calibre-debug`).
Zero network imports; emits deterministic counts, page metrics, and verdicts only (no prose dumps).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter

WATERMARK_KEYWORDS = (
    "member copy",
    "not for distribution",
    "complimentary",
    "do not distribute",
    "confidential",
    "not for resale",
)

FIGURE_RE = re.compile(r"\b(?:Figure|Fig\.)\s+(\d+(?:\.\d+)*)\b", re.IGNORECASE)
TABLE_RE = re.compile(r"\bTable\s+(\d+(?:\.\d+)*)\b", re.IGNORECASE)
IO_DIAGRAM_RE = re.compile(r"\bInput/Output\s+Diagram\b", re.IGNORECASE)


def _find_fitz_python() -> str | None:
    candidates = [
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        shutil.which("python3") or "",
    ]
    seen: set[str] = set()
    for cand in candidates:
        if not cand or cand in seen or not os.path.exists(cand):
            continue
        seen.add(cand)
        if os.path.realpath(cand) == os.path.realpath(sys.executable):
            continue
        return cand
    return None


def _inspect_with_fitz(pdf_path: str) -> dict:
    import fitz

    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    doc = fitz.open(pdf_path)
    try:
        page_count = len(doc)
        toc_entries = len(doc.get_toc() or [])

        # Check PDF tagged status from catalog
        is_tagged = False
        try:
            cat_xref = doc.pdf_catalog()
            if cat_xref:
                cat_obj = doc.xref_object(cat_xref) or ""
                is_tagged = "/StructTreeRoot" in cat_obj and "/Marked true" in cat_obj
        except Exception:
            is_tagged = False

        watermark_pages = 0
        watermark_hits = 0
        rotated_span_pages: Counter[str] = Counter()
        figure_ids: set[str] = set()
        table_ids: set[str] = set()
        io_diagram_pages = 0
        vector_figure_pages = 0
        scanned_pages = 0
        real_raster_xrefs: set[int] = set()
        stencil_mask_xrefs: set[int] = set()
        table_candidate_pages: list[int] = []
        total_text_chars = 0

        for idx in range(page_count):
            page = doc[idx]
            rect = page.rect
            page_area = max(1.0, rect.width * rect.height)
            txt = page.get_text("text") or ""
            txt_clean = " ".join(txt.split())
            total_text_chars += len(txt_clean)
            txt_low = txt_clean.lower()

            # Numbered figures, tables, I/O diagrams
            for m in FIGURE_RE.finditer(txt_clean):
                figure_ids.add(m.group(1))
            for m in TABLE_RE.finditer(txt_clean):
                table_ids.add(m.group(1))
            if IO_DIAGRAM_RE.search(txt_clean):
                io_diagram_pages += 1

            # Watermark keywords + rotated repeating text spans
            page_wm = False
            for kw in WATERMARK_KEYWORDS:
                cnt = txt_low.count(kw)
                if cnt > 0:
                    watermark_hits += cnt
                    page_wm = True

            try:
                tdict = page.get_text("dict")
                seen_rot_on_page: set[str] = set()
                for blk in tdict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    for ln in blk.get("lines", []):
                        dx, dy = ln.get("dir", (1.0, 0.0))
                        if abs(dy) > 0.35:
                            span_txt = " ".join(
                                (sp.get("text") or "").strip() for sp in ln.get("spans", [])
                            ).strip()
                            if len(span_txt) >= 6:
                                key = span_txt[:40].lower()
                                if key not in seen_rot_on_page:
                                    seen_rot_on_page.add(key)
                                    rotated_span_pages[key] += 1
            except Exception:
                pass

            if page_wm:
                watermark_pages += 1

            # Images: distinguish real rasters from tiny 1-bit stencil masks
            page_large_img = False
            try:
                for img in page.get_images(full=True):
                    xref = img[0]
                    w, h, bpc = img[2], img[3], img[4]
                    if bpc == 1 or min(w, h) < 40 or (w * h) < 10000:
                        stencil_mask_xrefs.add(xref)
                    else:
                        real_raster_xrefs.add(xref)
                        if (w * h) >= 150000:
                            page_large_img = True
            except Exception:
                pass

            if len(txt_clean) < 30 and page_large_img:
                scanned_pages += 1

            # Vector drawings: detect diagram pages & candidate table pages
            try:
                drawings = page.get_drawings()
                if len(drawings) >= 12:
                    min_x = min(d["rect"].x0 for d in drawings if d.get("rect"))
                    min_y = min(d["rect"].y0 for d in drawings if d.get("rect"))
                    max_x = max(d["rect"].x1 for d in drawings if d.get("rect"))
                    max_y = max(d["rect"].y1 for d in drawings if d.get("rect"))
                    cov = ((max_x - min_x) * (max_y - min_y)) / page_area
                    if cov >= 0.08:
                        vector_figure_pages += 1
                if len(drawings) >= 8 and (TABLE_RE.search(txt_clean) or len(drawings) >= 20):
                    table_candidate_pages.append(idx)
            except Exception:
                pass

        # Repeating rotated watermark spans across >=20% of pages (at least 5 pages)
        min_repeat = max(5, int(page_count * 0.20))
        repeated_rotated_watermarks = [
            {"token_preview": k[:40], "pages": v}
            for k, v in rotated_span_pages.most_common(5)
            if v >= min_repeat
        ]
        if repeated_rotated_watermarks and watermark_pages < repeated_rotated_watermarks[0]["pages"]:
            watermark_pages = repeated_rotated_watermarks[0]["pages"]

        # Sample candidate pages with PyMuPDF find_tables() to verify real grid tables fast
        detected_grid_tables = 0
        if hasattr(fitz.Page, "find_tables") and table_candidate_pages:
            sample_pages = table_candidate_pages[:45]
            with contextlib.redirect_stdout(io.StringIO()):
                for pidx in sample_pages:
                    try:
                        tf = doc[pidx].find_tables()
                        for tb in getattr(tf, "tables", []) or []:
                            if getattr(tb, "row_count", 0) >= 2 and getattr(tb, "col_count", 0) >= 2:
                                detected_grid_tables += 1
                    except Exception:
                        continue

        scanned_ratio = round(scanned_pages / max(1, page_count), 3)
        expected_visual_figures = max(len(figure_ids) + io_diagram_pages, len(real_raster_xrefs))
        expected_tables = max(len(table_ids), detected_grid_tables)

        block_reasons: list[str] = []
        if scanned_ratio >= 0.25:
            block_reasons.append(f"scanned_pdf_ratio={scanned_ratio}")
        if watermark_pages >= 5:
            block_reasons.append(f"repeated_watermarks_on_{watermark_pages}_pages")
        if (len(figure_ids) >= 3 or io_diagram_pages >= 2 or vector_figure_pages >= 5) and len(real_raster_xrefs) < max(
            3, len(figure_ids) // 2
        ):
            block_reasons.append(
                f"vector_diagrams_at_risk(figures={len(figure_ids)},io_diagrams={io_diagram_pages},vector_pages={vector_figure_pages},real_rasters={len(real_raster_xrefs)})"
            )
        if expected_tables >= 3 and not is_tagged:
            block_reasons.append(f"untagged_tables_at_risk(tables={expected_tables})")

        if scanned_ratio >= 0.25:
            verdict = "BLOCK_SCANNED_NEEDS_OCR"
        elif block_reasons:
            verdict = "BLOCK_NEEDS_CLEAN_PRE_EPUB"
        else:
            verdict = "READY_FOR_DIRECT_TRANSLATION"

        return {
            "pdf": pdf_path,
            "available": True,
            "page_count": page_count,
            "toc_entries": toc_entries,
            "is_tagged": is_tagged,
            "total_text_chars": total_text_chars,
            "scanned_pages": scanned_pages,
            "scanned_ratio": scanned_ratio,
            "watermark_pages": watermark_pages,
            "watermark_hits": watermark_hits,
            "repeated_rotated_watermarks": repeated_rotated_watermarks,
            "numbered_figures": len(figure_ids),
            "io_diagram_pages": io_diagram_pages,
            "vector_figure_pages": vector_figure_pages,
            "real_raster_images": len(real_raster_xrefs),
            "stencil_mask_images": len(stencil_mask_xrefs),
            "expected_visual_figures": expected_visual_figures,
            "numbered_tables": len(table_ids),
            "detected_grid_tables_sampled": detected_grid_tables,
            "expected_tables": expected_tables,
            "needs_clean_pre_epub": verdict != "READY_FOR_DIRECT_TRANSLATION",
            "verdict": verdict,
            "block_reasons": block_reasons,
        }
    finally:
        doc.close()


def inspect_pdf_intake(pdf_path: str) -> dict:
    """Inspect a PDF independently of ebook-convert; auto-delegates to system python3 if fitz is absent."""
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    try:
        import fitz  # noqa: F401
    except ImportError:
        py = _find_fitz_python()
        if not py:
            return {
                "pdf": pdf_path,
                "available": False,
                "verdict": "UNVERIFIED_NO_PYMUPDF",
                "needs_clean_pre_epub": False,
                "block_reasons": ["PyMuPDF (fitz) not installed in current or system python3"],
            }
        clean_env = {
            k: v for k, v in os.environ.items()
            if not k.startswith(("PYTHON", "CALIBRE", "DYLD_", "QT_"))
        }
        script_path = os.path.abspath(__file__)
        proc = subprocess.run(
            [py, script_path, pdf_path, "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=clean_env,
            timeout=120,
            check=False,
        )
        out_txt = proc.stdout.decode("utf-8", errors="ignore").strip()
        json_start = out_txt.find("{")
        if proc.returncode not in (0, 2) or json_start == -1:
            err = proc.stderr.decode("utf-8", errors="ignore")[-250:]
            return {
                "pdf": pdf_path,
                "available": False,
                "verdict": "UNVERIFIED_INTAKE_ERROR",
                "needs_clean_pre_epub": False,
                "block_reasons": [err or "empty subprocess stdout"],
            }
        return json.loads(out_txt[json_start:])
    return _inspect_with_fitz(pdf_path)


def main():
    parser = argparse.ArgumentParser(
        description="Run 100% offline Pre-PDF Intake Gate (independent of ebook-convert)."
    )
    parser.add_argument("pdf_path", help="Path to source PDF file.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 2 if PDF requires clean Pre-EPUB or OCR.")
    parser.add_argument("--json", action="store_true", help="Print JSON manifest.")
    args = parser.parse_args()

    res = inspect_pdf_intake(args.pdf_path)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"PDF_INTAKE [{res['verdict']}]:", json.dumps(res, ensure_ascii=False))
    if args.strict and res.get("needs_clean_pre_epub"):
        sys.exit(2)


if __name__ == "__main__":
    main()
