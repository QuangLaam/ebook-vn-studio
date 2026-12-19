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
from kit.heal_images import optimize_image_for_eink
from kit.polish_typography import (
    clean_ocr_quote_gibberish,
    clean_ocr_stutter_doubles,
    heal_ocr_list_structures,
    rejoin_ellipsis_splits,
)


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

    # 7. OCR doubled-initial consonant stutter repair + Cyrillic lookalike + apostrophe + dropcap-space + split headings
    from kit.polish_typography import heal_split_dropcap_spaces, merge_split_headings

    body4 = etree.Element(f"{{{ns}}}body")
    p4 = etree.SubElement(body4, f"{{{ns}}}p")
    p4.text = (
        "B ạn khi đĐặt câu hỏi và Đđặt mục tiêu, Lloyd không bị ảnh hưởng nhưng tTại sao? "
        "QQuyển sách ghi 43-2015/CХBІPН/22-283/THТРНСМ, bất chấp ‚ vì l' i ích và l'a chọn d' a theo s' ưu tiên."
    )
    sec_a = etree.SubElement(body4, f"{{{ns}}}section")
    etree.SubElement(sec_a, f"{{{ns}}}h2").text = "Một số câu hỏi cần đặt ra"
    sec_b = etree.SubElement(body4, f"{{{ns}}}section")
    etree.SubElement(sec_b, f"{{{ns}}}h2").text = "về một cuốn sách:"
    stutter_fixes = clean_ocr_stutter_doubles(body4)
    apos_fixes = clean_ocr_quote_gibberish(body4)
    dc_fixes = heal_split_dropcap_spaces(body4)
    hd_fixes = merge_split_headings(body4)
    txt4 = "".join(p4.itertext())
    h2s4 = ["".join(h.itertext()) for h in body4.findall(f".//{{{ns}}}h2")]
    results["test_7_ocr_stutter_doubles_repair"] = {
        "ok": (
            stutter_fixes >= 6
            and apos_fixes >= 4
            and dc_fixes == 1
            and hd_fixes == 1
            and "đĐặt" not in txt4
            and "Đđặt" not in txt4
            and "QQuyển" not in txt4
            and "Bạn khi đặt câu hỏi và Đặt mục tiêu" in txt4
            and "Lloyd" in txt4
            and "nhưng tại sao" in txt4
            and "Quyển sách ghi 43-2015/CXBIPH/22-283/THTPHCM" in txt4
            and "bất chấp ," in txt4
            and "lợi ích và lựa chọn dựa theo sự ưu tiên" in txt4
            and h2s4 == ["Một số câu hỏi cần đặt ra về một cuốn sách:"]
        ),
        "stutter_fixes": stutter_fixes,
        "apos_fixes": apos_fixes,
        "dc_fixes": dc_fixes,
        "hd_fixes": hd_fixes,
    }

    # 8. OCR broken list structure healing (topic+subquestions + lowercase continuation + CIP single-item unwrap)
    body5 = etree.Element(f"{{{ns}}}body")
    sec5 = etree.SubElement(body5, f"{{{ns}}}section")
    ol_cip = etree.SubElement(sec5, f"{{{ns}}}ol")
    li_cip = etree.SubElement(ol_cip, f"{{{ns}}}li")
    li_cip.text = "Bản chất luận (Triết học). I. Elder, Linda, 1962-. II. Nhan đề. ISBN 978-604-583088-8."
    h5 = etree.SubElement(sec5, f"{{{ns}}}h2")
    h5.text = "Đặt Câu hỏi về Cấu trúc Tư duy"
    ol_1 = etree.SubElement(sec5, f"{{{ns}}}ol")
    etree.SubElement(ol_1, f"{{{ns}}}li").text = (
        "Đặt Câu hỏi về các Mục tiêu và Mục đích: Mọi tư tưởng đều phản ánh một mục đích hay một nghị trình nào đó. "
        "Những câu hỏi tập trung vào mục đích trong tư duy gồm:"
    )
    ul_1 = etree.SubElement(sec5, f"{{{ns}}}ul")
    etree.SubElement(ul_1, f"{{{ns}}}li").text = "Chúng ta đang cố gắng hoàn thành điều gì?"
    etree.SubElement(ul_1, f"{{{ns}}}li").text = "Câu hỏi này có phải là tốt nhất để"
    etree.SubElement(ul_1, f"{{{ns}}}li").text = "cần đặt ra?"
    p_2 = etree.SubElement(sec5, f"{{{ns}}}p")
    p_2.text = (
        "2. Đặt Câu hỏi về Các câu hỏi. Mọi tư tưởng đều phản ánh một câu hỏi. "
        "Những câu hỏi tập trung vào các câu hỏi trong tư duy gồm:"
    )
    fig_2 = etree.SubElement(sec5, f"{{{ns}}}figure")
    etree.SubElement(fig_2, f"{{{ns}}}img", src="../media/file5.png")
    ul_2 = etree.SubElement(sec5, f"{{{ns}}}ul")
    etree.SubElement(ul_2, f"{{{ns}}}li").text = "Bạn có thể giải thích được không?"
    etree.SubElement(ul_2, f"{{{ns}}}li").text = (
        "Đặt Câu hỏi về Thông tin, Dữ kiện và Kinh nghiệm. Mọi tư tưởng đều cần thông tin "
        "và đòi hỏi phải đưa ra những suy luận, rút ra kết luận, tạo"
    )
    p_cont = etree.SubElement(sec5, f"{{{ns}}}p")
    p_cont.text = "ra ý nghĩa. Những câu hỏi tập trung vào thông tin trong tư duy gồm:"
    ul_3 = etree.SubElement(sec5, f"{{{ns}}}ul")
    etree.SubElement(ul_3, f"{{{ns}}}li").text = "Bạn dựa trên thông tin gì?"
    ol_4 = etree.SubElement(sec5, f"{{{ns}}}ol")
    etree.SubElement(ol_4, f"{{{ns}}}li").text = (
        "Đặt Câu hỏi về các Hàm ý và Hệ luận. Mọi tư tưởng đều có hàm ý và hệ quả. "
        "Những câu hỏi tập trung vào hàm ý trong tư duy gồm:"
    )
    etree.SubElement(ol_4, f"{{{ns}}}li").text = "Nếu làm vậy, kết quả sẽ ra sao?"

    lst_stats = heal_ocr_list_structures(body5)
    topics = sec5.findall(f"{{{ns}}}p[@class='list-topic']")
    uls_after = sec5.findall(f"{{{ns}}}ul")
    ols_after = sec5.findall(f"{{{ns}}}ol")
    results["test_8_ocr_list_structure_healing"] = {
        "ok": (
            lst_stats["single_lists_unwrapped"] == 1
            and lst_stats["li_merged"] == 1
            and lst_stats["p_list_merged"] == 1
            and len(topics) == 4
            and len(ols_after) == 0
            and len(uls_after) == 4
            and "".join(topics[0].itertext()).startswith("1. Đặt Câu hỏi về các Mục tiêu")
            and "".join(topics[1].itertext()).startswith("2. Đặt Câu hỏi về Các câu hỏi")
            and "".join(topics[2].itertext()).startswith("3. Đặt Câu hỏi về Thông tin")
            and "".join(topics[3].itertext()).startswith("4. Đặt Câu hỏi về các Hàm ý")
            and "đặt ra?" in "".join(uls_after[0].itertext())
            and "ra ý nghĩa." in "".join(topics[2].itertext())
            and len(sec5.findall(f"{{{ns}}}figure")) == 1
        ),
        "stats": lst_stats,
        "topic_count": len(topics),
        "ul_count": len(uls_after),
        "ol_count": len(ols_after),
    }

    # 9. E-Ink image resizing & flat cyan-fill diagram contrast rescue (protecting small logo & cover)
    import io
    from PIL import Image, ImageDraw

    diag = Image.new("RGB", (2400, 2400), (255, 255, 255))
    dr = ImageDraw.Draw(diag)
    dr.ellipse([200, 200, 2200, 2200], fill=(1, 173, 240))
    dr.line([1200, 200, 1200, 2200], fill=(255, 255, 255), width=20)
    dr.rectangle([550, 750, 950, 950], fill=(15, 15, 15))
    dbuf = io.BytesIO()
    diag.save(dbuf, format="PNG")
    opt_diag, st_diag = optimize_image_for_eink(dbuf.getvalue(), "EPUB/media/file5.png")

    logo = Image.new("RGB", (340, 340), (0, 160, 224))
    dl = ImageDraw.Draw(logo)
    dl.rectangle([90, 90, 250, 250], fill=(255, 255, 255))
    lbuf = io.BytesIO()
    logo.save(lbuf, format="PNG")
    _opt_logo, st_logo = optimize_image_for_eink(lbuf.getvalue(), "EPUB/media/file1.png")

    _opt_cov, st_cov = optimize_image_for_eink(dbuf.getvalue(), "EPUB/media/cover.png")
    with Image.open(io.BytesIO(opt_diag)) as out_im:
        out_w, out_h = out_im.size
        sample_fill = out_im.convert("L").getpixel((1700 * out_w // 2400, 1200 * out_h // 2400))

    results["test_9_eink_image_optimization"] = {
        "ok": (
            st_diag["resized"]
            and st_diag["contrast_rescued"]
            and max(out_w, out_h) == 1600
            and sample_fill >= 235
            and (not st_logo["resized"])
            and (not st_logo["contrast_rescued"])
            and (not st_cov["resized"])
            and (not st_cov["contrast_rescued"])
        ),
        "diag": st_diag,
        "sample_fill_luma": sample_fill,
        "logo": st_logo,
        "cover": st_cov,
    }

    # 10. Pre-Pandoc image optimization inside _resolve_safe_local_image + expanded Book-1 Vi apostrophe rules
    import base64
    from kit.pdf_docling_epub import _resolve_safe_local_image

    with tempfile.TemporaryDirectory(prefix="test_pre_pandoc_") as tmp_p:
        art_dir = os.path.join(tmp_p, "artifacts")
        os.makedirs(art_dir, exist_ok=True)
        big_png = os.path.join(art_dir, "fig1.png")
        with open(big_png, "wb") as f_out:
            f_out.write(dbuf.getvalue())
        res_img = _resolve_safe_local_image("artifacts/fig1.png", tmp_p, tmp_p)
        assert res_img is not None
        _rel, data_uri = res_img
        raw_b64 = base64.b64decode(data_uri.split(",", 1)[1])
        with Image.open(io.BytesIO(raw_b64)) as im_pre:
            pre_w, pre_h = im_pre.size
            pre_fill = im_pre.convert("L").getpixel((1700 * pre_w // 2400, 1200 * pre_h // 2400))

    body10 = etree.Element(f"{{{ns}}}body")
    p10 = etree.SubElement(body10, f"{{{ns}}}p")
    p10.text = "Theo h' p đồng g'i ra m' t nhóm chuẩn m' c trong lĩnh v' c có áp l' c dư lu' n ở ch' ng nào."
    fixes10 = clean_ocr_quote_gibberish(body10)
    txt10 = "".join(p10.itertext())
    results["test_10_pre_pandoc_img_and_extended_apos"] = {
        "ok": (
            max(pre_w, pre_h) == 1600
            and pre_fill >= 235
            and fixes10 == 8
            and "Theo hợp đồng gợi ra một nhóm chuẩn mực trong lĩnh vực có áp lực dư luận ở chừng nào." == txt10
        ),
        "pre_pandoc_size": [pre_w, pre_h],
        "pre_pandoc_fill_luma": pre_fill,
        "fixes10": fixes10,
    }

    passed = all(v.get("ok") for v in results.values())
    return {"passed": passed, "tests": results}


if __name__ == "__main__":
    out = run_tests()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out["passed"] else 1)
