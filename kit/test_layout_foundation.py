"""100% offline regression test suite for Blitz + Readium + Design 101 v3 Foundation & W3C EPUBCheck Gate."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.css_foundation import FOUNDATION_CSS_FILENAME, is_dark_neutral_color, is_light_neutral_color
from kit.epub_conformance import run_epub_conformance
from kit.epub_gate import run_epub_gate
from kit.polish_typography import clean_source_epub, polish_epub


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise RuntimeError(msg)


def _make_multicss_epub3(path: str) -> str:
    """Create a realistic dirty publisher EPUB3 with multiple CSS files and InDesign layout traps."""
    cover_css = "body { margin: 0; padding: 0; }"
    chapter_css = (
        "body { color: #231f20; background-color: #fafafa; font-size: 10pt !important; line-height: 1.15 !important; }\n"
        "p.indesign { color: rgb(35, 31, 32); line-height: 12pt; width: 650px; text-transform: uppercase; }\n"
        "p.bilingual-src { color: #888888; }\n"
        "blockquote { text-align: justify; }\n"
        "h1.accent { color: #1d4ed8; font-size: 1.6em; }\n"
    )
    nav_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="vi" lang="vi">'
        '<head><title>Mục lục</title><link rel="stylesheet" type="text/css" href="styles/a_cover.css"/></head>'
        '<body><nav epub:type="toc" id="toc"><h1>Mục lục</h1>'
        '<ol><li><a href="ch1.xhtml">Chương 1</a></li><li><a href="ch2.xhtml">Chương 2</a></li></ol>'
        "</nav></body></html>"
    )
    ch1_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        '<head><title>Chương 1</title><link rel="stylesheet" type="text/css" href="styles/chapter.css"/></head>'
        '<body><h1 class="accent">Chương 1: Khởi đầu</h1>'
        '<p class="indesign" lang="vi" style="color: #231f20; background: #f5f5f5; font-size: 10pt; line-height: 1.1;">'
        "Nội dung kiểm thử dấu mũ hai tầng như ể, ẫ, ự cùng chú thích<sup>1</sup> trong sách điện tử tiếng Việt.</p>"
        '<p class="bilingual-src" lang="vi">Đoạn màu xám trung tính cần được giữ nguyên cho bản song ngữ.</p>'
        '<blockquote lang="vi"><p lang="vi">Trích dẫn trong khối hẹp không được giãn đều gây dòng sông trắng.</p></blockquote>'
        "</body></html>"
    )
    ch2_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title></title></head>"
        '<body><h1>Chương 2: Không có CSS gốc</h1>'
        '<p lang="vi">Chương này vốn không liên kết bất kỳ tệp định dạng nào trước khi xử lý.</p>'
        "</body></html>"
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title>Kiểm thử Dàn trang Design 101</dc:title>"
        "<dc:creator>Ebook VN Studio</dc:creator>"
        "<dc:language>vi</dc:language>"
        '<dc:identifier id="uid">urn:uuid:12345678-1234-4234-8234-1234567890ab</dc:identifier>'
        '<meta property="dcterms:modified">2026-12-14T12:00:00Z</meta>'
        "</metadata>"
        "<manifest>"
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        '<item id="css_cover" href="styles/a_cover.css" media-type="text/css"/>'
        '<item id="css_chap" href="styles/chapter.css" media-type="text/css"/>'
        '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
        "</manifest>"
        '<spine toc="ncx"><itemref idref="ch1"/><itemref idref="ch2"/></spine>'
        "</package>"
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid" content="urn:uuid:12345678-1234-4234-8234-1234567890ab"/></head>'
        "<docTitle><text>Kiểm thử Dàn trang Design 101</text></docTitle>"
        "<navMap>"
        '<navPoint id="np1" playOrder="1"><navLabel><text>Chương 1</text></navLabel><content src="ch1.xhtml"/></navPoint>'
        '<navPoint id="np2" playOrder="2"><navLabel><text>Chương 2</text></navLabel><content src="ch2.xhtml"/></navPoint>'
        "</navMap></ncx>"
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        zf.writestr("OEBPS/content.opf", opf.encode("utf-8"))
        zf.writestr("OEBPS/toc.ncx", ncx.encode("utf-8"))
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"))
        zf.writestr("OEBPS/styles/a_cover.css", cover_css.encode("utf-8"))
        zf.writestr("OEBPS/styles/chapter.css", chapter_css.encode("utf-8"))
        zf.writestr("OEBPS/ch1.xhtml", ch1_xhtml.encode("utf-8"))
        zf.writestr("OEBPS/ch2.xhtml", ch2_xhtml.encode("utf-8"))
    return path


def run_tests() -> dict:
    results: dict[str, dict] = {}

    # 1. Color luminance boundary tests (InDesign #231f20 caught, bilingual #888888 & brand blue preserved)
    _check(is_dark_neutral_color("#231f20") is True, "#231f20 must be detected as dark neutral trap")
    _check(is_dark_neutral_color("rgb(35, 31, 32)") is True, "rgb(35,31,32) must be detected")
    _check(is_dark_neutral_color("#888888") is False, "#888888 bilingual text must be preserved")
    _check(is_dark_neutral_color("#1d4ed8") is False, "Brand accent blue must be preserved")
    _check(is_light_neutral_color("#fafafa") is True, "#fafafa must be detected as light bg trap")
    _check(is_light_neutral_color("#f5f5f5") is True, "#f5f5f5 must be detected as light bg trap")
    results["test_1_color_luminance_safety"] = {"ok": True}

    with tempfile.TemporaryDirectory(prefix="ebook_foundation_test_") as tmp:
        ep = _make_multicss_epub3(os.path.join(tmp, "dirty_indesign.epub"))

        # 2. Pre-polish MUST FAIL Gate #10 (traps + missing foundation)
        pre_conf = run_epub_conformance(ep)
        _check(pre_conf["ok"] is False, f"Dirty EPUB should fail conformance before polish: {pre_conf}")
        _check(pre_conf["offline_layout"]["css_color_traps"] >= 3, f"Expected >=3 color traps: {pre_conf}")
        _check(pre_conf["offline_layout"]["css_slider_locks"] >= 3, f"Expected >=3 slider locks: {pre_conf}")
        results["test_2_pre_polish_catches_traps"] = {
            "ok": True,
            "color_traps": pre_conf["offline_layout"]["css_color_traps"],
            "slider_locks": pre_conf["offline_layout"]["css_slider_locks"],
        }

        # 3. Polish applies Blitz + Readium Foundation, links ALL chapters, cleans AST traps, passes EPUBCheck 5.4
        pol = polish_epub(ep, profile="nonfiction")
        _check(pol["foundation_css_path"] == f"OEBPS/styles/{FOUNDATION_CSS_FILENAME}", f"Unexpected path: {pol}")
        _check(pol["foundation_links_ensured"] == 3, f"Expected 3 XHTML files linked (nav+ch1+ch2): {pol}")
        _check(pol["html_title_fixed"] >= 1, f"Expected empty <title> fixed on ch2: {pol}")
        _check(pol["css_ast_stats"]["colors_cleaned"] >= 3, f"Expected >=3 CSS colors cleaned: {pol}")
        _check(pol["css_ast_stats"]["line_heights_unlocked"] >= 2, f"Expected >=2 line-heights unlocked: {pol}")
        _check(pol["css_ast_stats"]["font_sizes_unlocked"] >= 1, f"Expected >=1 fixed font-size unlocked: {pol}")
        _check(pol["css_ast_stats"]["widths_unlocked"] >= 1, f"Expected >=1 wide width unlocked: {pol}")

        # Verify bilingual #888888 and accent #1d4ed8 survived in chapter.css
        with zipfile.ZipFile(ep, "r") as zf:
            ch_css_after = zf.read("OEBPS/styles/chapter.css").decode("utf-8")
            _check("#888888" in ch_css_after or "#888" in ch_css_after, f"#888888 lost: {ch_css_after}")
            _check("#1d4ed8" in ch_css_after.lower(), f"Brand blue lost: {ch_css_after}")
            _check("#231f20" not in ch_css_after.lower(), f"#231f20 survived: {ch_css_after}")
            _check("650px" not in ch_css_after.lower(), f"650px width survived: {ch_css_after}")

        gate = run_epub_gate(ep, mode="only", require_epubcheck=True)
        _check(gate["passed"] is True, f"Polished EPUB3 failed 10-gate check: {json.dumps(gate, ensure_ascii=False)}")
        ec = gate["gates"]["epub_conformance"]["epubcheck"]
        _check(ec["available"] is True and ec["ok"] is True, f"EPUBCheck failed: {ec}")
        _check(ec["fatal"] == 0 and ec["errors"] == 0, f"EPUBCheck had errors: {ec}")
        results["test_3_polish_and_epubcheck_pass"] = {
            "ok": True,
            "epubcheck_version": ec["version"],
            "epubcheck_fatal": ec["fatal"],
            "epubcheck_errors": ec["errors"],
            "epubcheck_warnings": ec["warnings"],
        }

        # 4. Idempotency check: running polish_epub a second time adds 0 duplicate links or OPF items
        pol2 = polish_epub(ep, profile="nonfiction")
        _check(pol2["foundation_links_ensured"] == 0, f"Second polish should be idempotent: {pol2}")
        gate2 = run_epub_gate(ep, mode="only", require_epubcheck=True)
        _check(gate2["passed"] is True, f"Second polish failed gate: {json.dumps(gate2, ensure_ascii=False)}")
        results["test_4_idempotency"] = {"ok": True}

        # 5. Pre-translation OCR source cleanup (--clean-source): strips junk droplets, broken <li> prefixes, heading artifacts
        src_ep = os.path.join(tmp, "ocr_source.epub")
        ocr_xhtml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en"><head><title>Ch1</title></head><body>\n'
            "<h1>Part |</h1>\n"
            "<h2>The Financial _ Impact</h2>\n"
            "<p>@</p><p>2</p><p>' 2282868 6</p><p>ee</p><p>a</p>\n"
            "<p>1 = Kém; 5 = Tốt; 10 = Luôn xuất sắc</p>\n"
            "<p>$26.99 USA / $31.99 CAN / £17.99 UK</p>\n"
            "<ul>\n"
            "<li>. Mapping touchpoints</li>\n"
            "<li>_ 4 Self-service options</li>\n"
            "<li>CoO st Oo Or ab |co NS . Building a CX dashboard</li>\n"
            '<li>"Quoted item stays intact"</li>\n'
            "</ul>\n"
            "</body></html>\n"
        )
        with zipfile.ZipFile(src_ep, "w") as zf:
            zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            zf.writestr("OEBPS/ch1.xhtml", ocr_xhtml, compress_type=zipfile.ZIP_DEFLATED)

        cs = clean_source_epub(src_ep)
        _check(cs["symbol_garbage_removed"] == 5, f"Expected 5 junk paragraphs removed: {cs}")
        _check(cs["double_bullets_cleaned"] == 3, f"Expected 3 OCR list prefixes cleaned: {cs}")
        _check(cs["headings_cleaned"] == 2, f"Expected 2 heading artifacts cleaned: {cs}")
        with zipfile.ZipFile(src_ep, "r") as zf:
            cleaned_xml = zf.read("OEBPS/ch1.xhtml").decode("utf-8")
            _check("<h1>Part I</h1>" in cleaned_xml, f"Part | not fixed: {cleaned_xml}")
            _check("<h2>The Financial Impact</h2>" in cleaned_xml, f"Stray _ not fixed: {cleaned_xml}")
            _check("<li>Mapping touchpoints</li>" in cleaned_xml, f"Leading dot not cleaned: {cleaned_xml}")
            _check("<li>Self-service options</li>" in cleaned_xml, f"Leading _ 4 not cleaned: {cleaned_xml}")
            _check("<li>Building a CX dashboard</li>" in cleaned_xml, f"Inline OCR pipe prefix not cleaned: {cleaned_xml}")
            _check('<li>"Quoted item stays intact"</li>' in cleaned_xml, f"Quoted item altered: {cleaned_xml}")
            _check("1 = Kém; 5 = Tốt; 10 = Luôn xuất sắc" in cleaned_xml, f"Vietnamese scale lost: {cleaned_xml}")
            _check("$26.99 USA" in cleaned_xml, f"Price line lost: {cleaned_xml}")
        results["test_5_ocr_junk_and_clean_source"] = {
            "ok": True,
            "symbol_garbage_removed": cs["symbol_garbage_removed"],
            "double_bullets_cleaned": cs["double_bullets_cleaned"],
            "headings_cleaned": cs["headings_cleaned"],
        }

    return {"passed": all(v["ok"] for v in results.values()), "tests": results}


if __name__ == "__main__":
    out = run_tests()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out["passed"] else 1)
