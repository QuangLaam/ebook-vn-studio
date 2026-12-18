"""Offline regression suite for unified zero-error PDF-to-EPUB workflow."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import zipfile

from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.pdf_docling_epub import (
    _rejoin_split_paragraphs,
    _strip_running_headers_footers,
    _structure_flat_headings_heuristically,
    _tag_footnotes,
)
from kit.pdf_to_epub_auto import (
    check_epub_readability_sanity,
    choose_conversion_route,
    detect_book_language,
)
from kit.polish_typography import clean_ocr_quote_gibberish, rejoin_ellipsis_splits


def _make_synthetic_epub(path: str, chapters: list[list[str]]) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for idx, paras in enumerate(chapters, 1):
            body = "\n".join(f"<p>{p}</p>" for p in paras)
            xhtml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch</title></head>'
                f"<body><h1>Chapter {idx}</h1>{body}</body></html>"
            )
            zf.writestr(f"EPUB/text/ch{idx:03d}.xhtml", xhtml)


def run_tests() -> dict:
    results: dict[str, dict] = {}

    # 1. Language detection
    vi_1 = detect_book_language("/tmp/Sáu chiếc mũ tư duy.pdf")
    vi_2 = detect_book_language("/tmp/Cam Nang Tu Duy Dat Cau Hoi Ban Chat - Richard Paul.pdf")
    en_1 = detect_book_language("/tmp/Bayesian Models of Cognition.pdf")
    results["test_1_language_detection"] = {
        "ok": vi_1 == "vi" and vi_2 == "vi" and en_1 == "en",
        "vi_accented": vi_1,
        "vi_ascii": vi_2,
        "en": en_1,
    }

    # 2. Deterministic PDF routing
    r_digital = choose_conversion_route(
        {
            "verdict": "READY_FOR_DIRECT_TRANSLATION",
            "needs_clean_pre_epub": False,
            "scanned_ratio": 0.007,
            "watermark_pages": 0,
            "expected_tables": 0,
            "vector_figure_pages": 0,
        }
    )
    r_scanned = choose_conversion_route(
        {
            "verdict": "BLOCK_SCANNED_NEEDS_OCR",
            "needs_clean_pre_epub": True,
            "scanned_ratio": 1.0,
        }
    )
    r_diagrams = choose_conversion_route(
        {
            "verdict": "BLOCK_NEEDS_CLEAN_PRE_EPUB",
            "needs_clean_pre_epub": True,
            "scanned_ratio": 0.0,
            "vector_figure_pages": 12,
        }
    )
    results["test_2_conversion_routing"] = {
        "ok": (
            r_digital["route"] == "calibre_direct"
            and r_scanned["route"] == "docling_ocr"
            and r_diagrams["route"] == "docling_ocr"
        ),
        "digital": r_digital["route"],
        "scanned": r_scanned["route"],
        "diagrams": r_diagrams["route"],
    }

    # 3. Vietnamese flat heading hierarchy prevents 100+ single-page chapters
    body = etree.Element("body")
    majors = [
        "Mục lục",
        "Lời Giới thiệu",
        "Lời Nói đầu",
        "Dẫn nhập",
        "Phần 1: Những câu hỏi phân tích",
        "Phần 2: Những câu hỏi đánh giá",
        "Phần 3: Câu hỏi trong chuyên ngành",
        "Kết luận",
    ]
    for m in majors:
        h = etree.SubElement(body, "h2")
        h.text = m
        for j in range(9):
            sub = etree.SubElement(body, "h2")
            sub.text = f"Tiểu mục con {j + 1}"
            p = etree.SubElement(body, "p")
            p.text = "Nội dung đoạn văn mẫu."
    heur = _structure_flat_headings_heuristically(body)
    h1_count = len(body.findall("h1"))
    h2_count = len(body.findall("h2"))
    results["test_3_vietnamese_heading_hierarchy"] = {
        "ok": bool(heur.get("applied")) and h1_count == len(majors) and h2_count == len(majors) * 9,
        "applied": heur.get("applied"),
        "h1_count": h1_count,
        "h2_count": h2_count,
    }

    # 4. Readability sanity gate catches mega-paragraphs and single-page chapter explosions
    with tempfile.TemporaryDirectory(prefix="test_pdf_auto_") as tmp:
        good_epub = os.path.join(tmp, "good.epub")
        _make_synthetic_epub(good_epub, [["Đoạn văn ngắn gọn dễ đọc." * 8] * 12 for _ in range(8)])
        s_good = check_epub_readability_sanity(good_epub)

        blob_epub = os.path.join(tmp, "blob.epub")
        _make_synthetic_epub(blob_epub, [["A" * 6500] * 3])
        s_blob = check_epub_readability_sanity(blob_epub)

        exploded_epub = os.path.join(tmp, "exploded.epub")
        _make_synthetic_epub(exploded_epub, [["Đoạn ngắn."] * 2 for _ in range(75)])
        s_exploded = check_epub_readability_sanity(exploded_epub)

    results["test_4_readability_sanity_gate"] = {
        "ok": s_good["ok"] and (not s_blob["ok"]) and (not s_exploded["ok"]),
        "good_ok": s_good["ok"],
        "blob_issues": s_blob["issues"],
        "exploded_issues": s_exploded["issues"],
    }

    # 5. Running header/footer stripping + footnote preservation + sentence rejoining across stripped headers
    body2 = etree.Element("body")
    blocks = [
        ("h1", "Phần 1: Khởi đầu"),
        ("p", "Cẩm nang tư duy đặt câu hỏi — 11"),
        ("p", "Khi bạn đặt một câu hỏi đúng trọng tâm, tư duy sẽ tự động mở ra theo"),
        ("p", "Trang 12"),
        ("p", "Cẩm nang tư duy đặt câu hỏi — 12"),
        ("p", "hướng phân tích bản chất thay vì chỉ phản xạ theo thói quen cũ."),
        ("p", "[1] Theo Paul & Elder, tư duy phản biện bắt đầu từ chất lượng câu hỏi."),
        ("p", "Cẩm nang tư duy đặt câu hỏi — 13"),
        ("p", "- 14 -"),
        ("p", "Chú thích: Xem thêm sơ đồ tổng hợp ở cuối chương."),
    ]
    for tag, txt in blocks:
        el = etree.SubElement(body2, tag)
        el.text = txt

    stripped = _strip_running_headers_footers(body2)
    footnotes = _tag_footnotes(body2)
    rejoined = _rejoin_split_paragraphs(body2)
    remaining_ps = ["".join(el.itertext()).strip() for el in body2.findall("p")]
    fn_divs = body2.findall("div[@class='footnote']")
    results["test_5_running_headers_and_footnotes"] = {
        "ok": (
            stripped == 5
            and footnotes == 2
            and rejoined == 1
            and len(remaining_ps) == 1
            and "mở ra theo hướng phân tích bản chất" in remaining_ps[0]
            and len(fn_divs) == 2
        ),
        "stripped": stripped,
        "footnotes": footnotes,
        "rejoined": rejoined,
        "remaining_p_count": len(remaining_ps),
    }

    # 6. OCR quote gibberish + Vietnamese ơ/ở/ợ apostrophe repairs + (...) split rejoin
    ns = "http://www.w3.org/1999/xhtml"
    body3 = etree.Element(f"{{{ns}}}body")
    sec3 = etree.SubElement(body3, f"{{{ns}}}section")
    p1 = etree.SubElement(sec3, f"{{{ns}}}p")
    p1.text = 'tiếng Anh:ồẬồto teach" — Cẩm nang đư\' c kết hợ\'p b\' lẽ chất lư\' ng rất tốt.ạẠạạ'
    p2 = etree.SubElement(sec3, f"{{{ns}}}p")
    p2.text = "Giá trị của giáo dục (...)"
    p3 = etree.SubElement(sec3, f"{{{ns}}}p")
    p3.text = "không phải là học thuộc lòng."
    fixes_ocr = clean_ocr_quote_gibberish(body3)
    merged_el = rejoin_ellipsis_splits(body3)
    ps3 = ["".join(el.itertext()).strip() for el in sec3.findall(f"{{{ns}}}p")]
    results["test_6_ocr_quote_and_vi_apos_repairs"] = {
        "ok": (
            fixes_ocr >= 6
            and merged_el == 1
            and len(ps3) == 2
            and 'tiếng Anh: "to teach"' in ps3[0]
            and "được kết hợp bởi lẽ chất lượng rất tốt.\"" in ps3[0]
            and "giáo dục (...) không phải là học thuộc lòng." in ps3[1]
        ),
        "fixes_ocr": fixes_ocr,
        "merged_ellipsis": merged_el,
    }

    passed = all(v.get("ok") for v in results.values())
    return {"passed": passed, "tests": results}


if __name__ == "__main__":
    out = run_tests()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out["passed"] else 1)
