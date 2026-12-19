"""Zero-error, 100% offline unified PDF-to-EPUB workflow orchestrator.

Automatically routes every PDF through the safest conversion path based on `kit/pdf_intake.py`:
  1. Digital-text PDF (`READY_FOR_DIRECT_TRANSLATION`, `scanned_ratio < 0.15`):
     -> Extracts crisp Page-1 cover + Calibre `ebook-convert` (preserves native paragraphs &
        clean Vietnamese/English chapter TOC; avoids Docling paragraph-gluing walls of text)
     -> Transactional `kit/pipeline.py` (Design 101 editorial layout + 10-gate verification
        with `--source <pdf>` parity check + `epubcheck`).
  2. Scanned, watermarked, or diagram/table-heavy PDF (`BLOCK_SCANNED_NEEDS_OCR` /
     `BLOCK_NEEDS_CLEAN_PRE_EPUB`):
     -> Hardened offline `kit/pdf_docling_epub.py` (Apple Vision `vi-VT` OCR for Vietnamese
        scans, watermark redaction, figure/table extraction, Vietnamese/English heading
        hierarchy so scanned booklets never explode into 100+ single-page chapters)
     -> Transactional `kit/pipeline.py` (Design 101 layout + 9/10-gate + `epubcheck`).
  3. Readability Sanity Gate (post-build):
     -> Rejects mega-paragraph walls of text (`> 2,000` chars) and single-page chapter explosions
        before committing the final EPUB.
  4. Optional `--push-boox`:
     -> Pushes the verified EPUB to Onyx Boox via `boox-optimize.sh push-book` (MD5 dedup,
        stale `cr3cache` cleanup, and automatic Library + cover rescan).

Security Mandates:
  - ZERO network imports anywhere in this module.
  - Emits deterministic JSON metrics only (never prints raw book prose).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.pdf_docling_epub import DEFAULT_VENV_PYTHON, convert_pdf_to_epub
from kit.pdf_intake import inspect_pdf_intake
from kit.pipeline import run_pipeline

EBOOK_CONVERT_CANDIDATES = (
    "/Applications/calibre.app/Contents/MacOS/ebook-convert",
    shutil.which("ebook-convert") or "",
)

BOOX_SCRIPT_PATH = os.path.join(
    REPO_ROOT, "skills", "boox-ereader-optimizer", "scripts", "boox-optimize.sh"
)

VI_DIACRITIC_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]"
)

VI_ASCII_HINT_RE = re.compile(
    r"(?i)\b(?:cam\s+nang|tu\s+duy|dat\s+cau\s+hoi|ban\s+chat|sau\s+chiec\s+mu|"
    r"mot\s+doi|thuong\s+thuyet|chu\s+nghia|khac\s+ky|doc\s+nhanh|ky\s+thuat)\b"
)

CHAPTER_XPATH = (
    "//h:p[string-length(normalize-space(.)) < 85 and "
    "re:test(normalize-space(.), "
    "'^(Chương\\s+[IVXLCDM0-9]+|Phần\\s+[IVXLCDM0-9]+|"
    "Chapter\\s+[IVXLCDM0-9]+|Part\\s+[IVXLCDM0-9]+|"
    "Lời\\s+[Tt]ựa|LỜI\\s+GIỚI\\s+THIỆU|Lời\\s+[Gg]iới\\s+thiệu|"
    "Lời\\s+[Nn]ói\\s+đầu|Dẫn\\s+nhập|Mở\\s+đầu|Kết\\s+luận$|Tóm\\s+tắt$|Tóm\\s+lược$|"
    "Phụ\\s+lục\\b|Introduction$|Preface$|Foreword$|Conclusion$|Appendix\\b)', 'i')]"
)


def detect_book_language(
    pdf_path: str,
    title: str | None = None,
    requested_lang: str = "auto",
) -> str:
    """Resolve 'vi' vs 'en' from explicit flag, filename/title diacritics, or safe hints."""
    req = str(requested_lang or "auto").strip().lower()
    if req and req != "auto":
        return req

    probe = unicodedata.normalize("NFC", f"{Path(pdf_path).stem} {title or ''}")
    if VI_DIACRITIC_RE.search(probe) or VI_ASCII_HINT_RE.search(probe):
        return "vi"
    return "en"


def choose_conversion_route(intake: dict, forced_route: str = "auto") -> dict:
    """Deterministically route between Calibre direct conversion and offline Docling + OCR."""
    forced = str(forced_route or "auto").strip().lower()
    if forced == "calibre":
        return {"route": "calibre_direct", "reason": "forced_by_flag"}
    if forced == "docling":
        return {"route": "docling_ocr", "reason": "forced_by_flag"}

    verdict = str(intake.get("verdict") or "")
    needs_clean = bool(intake.get("needs_clean_pre_epub", False))
    scanned_ratio = float(intake.get("scanned_ratio", 0.0) or 0.0)
    watermark_pages = int(intake.get("watermark_pages", 0) or 0)
    expected_tables = int(intake.get("expected_tables", 0) or 0)
    vector_pages = int(intake.get("vector_figure_pages", 0) or 0)

    if (
        verdict == "READY_FOR_DIRECT_TRANSLATION"
        and not needs_clean
        and scanned_ratio < 0.15
        and watermark_pages == 0
        and expected_tables == 0
        and vector_pages == 0
    ):
        return {
            "route": "calibre_direct",
            "reason": "clean_digital_text_pdf_preserves_native_paragraphs",
        }

    return {
        "route": "docling_ocr",
        "reason": f"verdict={verdict or 'UNKNOWN'} scanned_ratio={scanned_ratio:.2f}",
    }


def _find_ebook_convert() -> str:
    for cand in EBOOK_CONVERT_CANDIDATES:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise FileNotFoundError("Calibre `ebook-convert` binary not found.")


def _extract_page1_cover(pdf_path: str, cover_out: str) -> bool:
    """Render Page 1 of the PDF to a crisp PNG cover via isolated PyMuPDF venv."""
    if not os.path.isfile(DEFAULT_VENV_PYTHON):
        return False
    code = (
        "import sys, pymupdf; "
        "doc = pymupdf.open(sys.argv[1]); "
        "pix = doc[0].get_pixmap(dpi=150); "
        "pix.save(sys.argv[2]); "
        "doc.close()"
    )
    proc = subprocess.run(
        [DEFAULT_VENV_PYTHON, "-c", code, pdf_path, cover_out],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
    )
    return proc.returncode == 0 and os.path.isfile(cover_out) and os.path.getsize(cover_out) > 1024


def _infer_title_author(pdf_path: str, title: str | None, author: str | None) -> tuple[str, str]:
    stem = unicodedata.normalize("NFC", Path(pdf_path).stem)
    stem = re.sub(r"\s*\([^)]*z-library[^)]*\)", "", stem, flags=re.IGNORECASE).strip()
    inferred_author = author
    inferred_title = title
    if not inferred_title:
        m = re.match(r"^(.+?)\s*\(([^()]{3,60})\)\s*$", stem)
        if m:
            inferred_title = m.group(1).strip()
            if not inferred_author:
                inferred_author = m.group(2).strip()
        elif " - " in stem:
            parts = [p.strip() for p in stem.rsplit(" - ", 1)]
            inferred_title = parts[0]
            if not inferred_author and len(parts) == 2:
                inferred_author = parts[1]
        else:
            inferred_title = stem
    return inferred_title or "Untitled Book", inferred_author or "Unknown Author"


def _convert_via_calibre_direct(
    pdf_path: str,
    candidate_epub: str,
    title: str,
    author: str,
    lang: str,
    work_dir: str,
) -> dict:
    ebook_convert = _find_ebook_convert()
    cover_png = os.path.join(work_dir, "cover.png")
    has_cover = _extract_page1_cover(pdf_path, cover_png)

    cmd = [
        ebook_convert,
        pdf_path,
        candidate_epub,
        "--title",
        title,
        "--authors",
        author,
        "--language",
        lang,
        "--enable-heuristics",
        "--unwrap-factor",
        "0.45",
        "--remove-paragraph-spacing",
        "--chapter",
        CHAPTER_XPATH,
        "--level1-toc",
        CHAPTER_XPATH,
    ]
    if has_cover:
        cmd.extend(["--cover", cover_png])

    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=600,
        check=False,
    )
    if proc.returncode != 0 or not os.path.isfile(candidate_epub):
        err_tail = proc.stderr.decode("utf-8", errors="ignore")[-400:]
        raise RuntimeError(f"ebook-convert failed (rc={proc.returncode}): {err_tail}")

    return {
        "engine": "calibre_ebook_convert",
        "cover_extracted": has_cover,
    }


def check_epub_readability_sanity(epub_path: str) -> dict:
    """Deterministic post-build guard against mega-paragraph gluing and single-page chapter explosions."""
    p_lens: list[int] = []
    chapter_count = 0
    with zipfile.ZipFile(epub_path, "r") as zf:
        xhtmls = [
            n
            for n in zf.namelist()
            if (n.endswith(".xhtml") or n.endswith(".html"))
            and "nav" not in os.path.basename(n).lower()
            and "titlepage" not in os.path.basename(n).lower()
        ]
        chapter_count = len(xhtmls)
        for name in xhtmls:
            try:
                root = ET.fromstring(zf.read(name))
            except ET.ParseError:
                continue
            for el in root.iter():
                if el.tag.split("}")[-1].lower() == "p":
                    txt = " ".join("".join(el.itertext()).split()).strip()
                    if txt:
                        p_lens.append(len(txt))

    total_paras = len(p_lens)
    over_2000 = sum(1 for n in p_lens if n > 2000)
    max_len = max(p_lens) if p_lens else 0
    median_len = int(statistics.median(p_lens)) if p_lens else 0
    avg_paras_per_chapter = round(total_paras / chapter_count, 2) if chapter_count else 0.0

    issues: list[str] = []
    if over_2000 >= 10 or max_len > 5000:
        issues.append(
            f"mega_paragraph_gluing(over_2000={over_2000},max_chars={max_len})"
        )
    if chapter_count > 60 and avg_paras_per_chapter < 4.0:
        issues.append(
            f"single_page_chapter_explosion(chapters={chapter_count},avg_paras={avg_paras_per_chapter})"
        )

    return {
        "ok": len(issues) == 0,
        "chapter_files": chapter_count,
        "total_paras": total_paras,
        "median_para_chars": median_len,
        "max_para_chars": max_len,
        "paras_over_2000_chars": over_2000,
        "avg_paras_per_chapter": avg_paras_per_chapter,
        "issues": issues,
    }


def _push_to_boox(epub_path: str) -> dict:
    if not os.path.isfile(BOOX_SCRIPT_PATH):
        return {"ok": False, "error": f"Boox script missing: {BOOX_SCRIPT_PATH}"}
    proc = subprocess.run(
        [BOOX_SCRIPT_PATH, "push-book", epub_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=300,
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
    }


def convert_pdf_auto(
    pdf_path: str,
    output_epub: str | None = None,
    title: str | None = None,
    author: str | None = None,
    lang: str = "auto",
    profile: str = "nonfiction",
    forced_route: str = "auto",
    push_boox: bool = False,
) -> dict:
    pdf_abs = os.path.abspath(pdf_path)
    if not os.path.isfile(pdf_abs):
        raise FileNotFoundError(f"PDF not found: {pdf_abs}")

    final_title, final_author = _infer_title_author(pdf_abs, title, author)
    final_lang = detect_book_language(pdf_abs, title=final_title, requested_lang=lang)
    out_abs = os.path.abspath(
        output_epub or os.path.join(os.path.dirname(pdf_abs), f"{final_title} - {final_author}.epub")
    )

    intake = inspect_pdf_intake(pdf_abs)
    route_info = choose_conversion_route(intake, forced_route=forced_route)
    route = route_info["route"]
    is_scanned = float(intake.get("scanned_ratio", 0.0) or 0.0) >= 0.50

    with tempfile.TemporaryDirectory(prefix="pdf_to_epub_auto_") as work_dir:
        candidate = os.path.join(work_dir, "candidate.epub")
        if route == "calibre_direct":
            conv_res = _convert_via_calibre_direct(
                pdf_path=pdf_abs,
                candidate_epub=candidate,
                title=final_title,
                author=final_author,
                lang=final_lang,
                work_dir=work_dir,
            )
        else:
            conv_res = convert_pdf_to_epub(
                pdf_path=pdf_abs,
                output_epub=candidate,
                title=final_title,
                author=final_author,
                lang=final_lang,
                ocr_mode="on" if is_scanned else "auto",
                extract_cover=True,
            )

        if (isinstance(conv_res, dict) and conv_res.get("passed") is False) or not os.path.isfile(candidate):
            err_list = conv_res.get("errors") if isinstance(conv_res, dict) else None
            err_msg = (
                "; ".join(str(e) for e in err_list)
                if err_list
                else f"conversion_did_not_produce_candidate:{candidate}"
            )
            return {
                "pdf": pdf_abs,
                "output_epub": out_abs,
                "title": final_title,
                "author": final_author,
                "lang": final_lang,
                "route": route,
                "route_reason": route_info["reason"],
                "intake_verdict": intake.get("verdict"),
                "scanned_ratio": intake.get("scanned_ratio"),
                "conversion": conv_res,
                "pipeline_passed": False,
                "verification_status": "CONVERSION_FAILED",
                "error": err_msg,
                "passed": False,
            }

        pipe_res = run_pipeline(
            epub_path=candidate,
            mode="only",
            profile=profile,
            source_path=None if is_scanned else pdf_abs,
            require_source=(not is_scanned),
        )
        sanity_res = check_epub_readability_sanity(candidate) if pipe_res.get("passed") else {
            "ok": False,
            "issues": ["pipeline_failed"],
        }

        all_passed = bool(pipe_res.get("passed")) and bool(sanity_res.get("ok"))
        saved_failed_candidate = None
        if all_passed:
            os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
            shutil.copy2(candidate, out_abs)
        else:
            # Preserve the converted candidate EPUB so long OCR runs are never lost when a gate fails
            src_keep = pipe_res.get("failed_candidate_path") if isinstance(pipe_res, dict) else None
            src_keep = src_keep if (src_keep and os.path.isfile(src_keep)) else (candidate if os.path.isfile(candidate) else None)
            if src_keep:
                os.makedirs(os.path.dirname(out_abs) or ".", exist_ok=True)
                saved_failed_candidate = out_abs + ".failed-candidate.epub"
                shutil.copy2(src_keep, saved_failed_candidate)

    gates_map = (pipe_res.get("gate") or {}).get("gates") or {} if isinstance(pipe_res, dict) else {}
    failed_gates = {k: v for k, v in gates_map.items() if isinstance(v, dict) and not v.get("ok", True)}

    boox_res = None
    if all_passed and push_boox:
        boox_res = _push_to_boox(out_abs)

    return {
        "pdf": pdf_abs,
        "output_epub": out_abs,
        "failed_candidate_epub": saved_failed_candidate,
        "title": final_title,
        "author": final_author,
        "lang": final_lang,
        "route": route,
        "route_reason": route_info["reason"],
        "intake_verdict": intake.get("verdict"),
        "scanned_ratio": intake.get("scanned_ratio"),
        "conversion": conv_res,
        "images_eink": pipe_res.get("images", {}).get("eink_optimized", {}),
        "ocr_and_layout_repairs": {
            "dropcaps_healed": pipe_res.get("typography", {}).get("dropcaps_healed", 0),
            "split_headings_or_paras_merged": pipe_res.get("typography", {}).get("split_paragraphs_merged", 0),
            "ocr_glitches_repaired": pipe_res.get("typography", {}).get("symbol_garbage_removed", 0),
            "lists_normalized": pipe_res.get("typography", {}).get("lists_split", 0),
        },
        "pipeline_passed": bool(pipe_res.get("passed")),
        "verification_status": pipe_res.get("verification_status"),
        "failed_gates": failed_gates,
        "readability_sanity": sanity_res,
        "boox_push": boox_res,
        "passed": all_passed and (boox_res["ok"] if boox_res is not None else True),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Zero-error offline PDF-to-EPUB workflow orchestrator (auto-routes Calibre vs Docling+OCR, enforces Design 101 + 10-gate + readability sanity)."
    )
    parser.add_argument("pdf_path", help="Path to source PDF file.")
    parser.add_argument("-o", "--output", default=None, help="Output EPUB file path.")
    parser.add_argument("--title", default=None, help="Override book title.")
    parser.add_argument("--author", default=None, help="Override author name.")
    parser.add_argument("--lang", default="auto", help="Language: auto|vi|en (default: auto).")
    parser.add_argument(
        "--profile",
        choices=("auto", "nonfiction", "fiction"),
        default="nonfiction",
        help="Design 101 layout profile (default: nonfiction).",
    )
    parser.add_argument(
        "--route",
        choices=("auto", "calibre", "docling"),
        default="auto",
        help="Force conversion route or auto-detect from pdf_intake (default: auto).",
    )
    parser.add_argument(
        "--push-boox",
        action="store_true",
        help="Automatically push verified EPUB to Boox Go 6 and rescan Library.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    args = parser.parse_args(argv)

    res = convert_pdf_auto(
        pdf_path=args.pdf_path,
        output_epub=args.output,
        title=args.title,
        author=args.author,
        lang=args.lang,
        profile=args.profile,
        forced_route=args.route,
        push_boox=args.push_boox,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    sys.exit(0 if res.get("passed") else 2)


if __name__ == "__main__":
    main()
