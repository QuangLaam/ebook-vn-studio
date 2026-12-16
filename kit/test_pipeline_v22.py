"""100% offline synthetic regression test suite for ebook-vn-studio v2.2 pipeline upgrades.

Covers:
1. Pre-PDF intake gate & independent PDF visual/table/watermark parity (no ebook-convert false-pass).
2. Technical standard classification (not casual Guide) & 3-tier terminology policy + collision quarantine.
3. Unified code/monospace protection (<pre>, <code>, <samp>, <p><br/> listings) & zero false-positive P0s.
4. Honest 3-state verification (PASS / UNVERIFIED_NO_SOURCE / FAIL) & transactional pipeline rollback.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.audit_exceptions import audit_epub_exceptions
from kit.book_profile import analyze_book_profile
from kit.compare_books import compare_books
from kit.epub_gate import run_epub_gate
from kit.extract_glossary import _is_semantically_sane_pack_pair, build_glossary
from kit.pdf_intake import inspect_pdf_intake
from kit.pipeline import run_pipeline
from kit.polish_typography import polish_epub
from kit.security import sha256_file


def _check(cond: bool, msg: str = "assertion failed") -> None:
    """Explicit runtime assertion (safe under calibre-debug which runs Python with -O)."""
    if not cond:
        raise RuntimeError(msg)


def _make_epub(path: str, title: str, author: str, chapters: list[tuple[str, str, str]], css: str = "") -> str:
    """Build a minimal valid EPUB2 fixture."""
    opf_manifest = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="stylesheet.css" media-type="text/css"/>',
    ]
    opf_spine = []
    ncx_points = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        zf.writestr("OEBPS/stylesheet.css", css or "body { font-family: serif; }")
        for idx, (fname, label, body_html) in enumerate(chapters, start=1):
            cid = f"ch{idx}"
            opf_manifest.append(f'<item id="{cid}" href="{fname}" media-type="application/xhtml+xml"/>')
            opf_spine.append(f'<itemref idref="{cid}"/>')
            ncx_points.append(
                f'<navPoint id="np{idx}" playOrder="{idx}">'
                f"<navLabel><text>{label}</text></navLabel>"
                f'<content src="{fname}"/></navPoint>'
            )
            xhtml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml">'
                '<head><title>' + label + '</title><link rel="stylesheet" type="text/css" href="stylesheet.css"/></head>'
                "<body>" + body_html + "</body></html>"
            )
            zf.writestr(f"OEBPS/{fname}", xhtml.encode("utf-8"))

        opf = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>"
            '<dc:language>vi</dc:language><dc:identifier id="uid">urn:uuid:test-v22</dc:identifier>'
            "</metadata>"
            f"<manifest>{''.join(opf_manifest)}</manifest>"
            f'<spine toc="ncx">{"".join(opf_spine)}</spine>'
            "</package>"
        )
        ncx = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            "<head><meta name=\"dtb:uid\" content=\"urn:uuid:test-v22\"/></head>"
            f"<docTitle><text>{title}</text></docTitle>"
            f"<navMap>{''.join(ncx_points)}</navMap></ncx>"
        )
        zf.writestr("OEBPS/content.opf", opf.encode("utf-8"))
        zf.writestr("OEBPS/toc.ncx", ncx.encode("utf-8"))
    return path


def _make_synthetic_pdf(path: str) -> str:
    """Create a 6-page untagged synthetic PDF with rotated watermarks, vector figures, and tables via system python3."""
    py = "/opt/homebrew/bin/python3" if os.path.exists("/opt/homebrew/bin/python3") else shutil.which("python3")
    _check(bool(py), "python3 with fitz required for synthetic PDF test")
    script = f"""
import fitz
doc = fitz.open()
for i in range(6):
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 90), f"Chapter {{i+1}}: Strategy Analysis and Requirements Architecture.", fontsize=14)
    page.insert_text((72, 130), f"Figure {{i+1}}.1: Input/Output Diagram for Stakeholder Engagement in 2025.", fontsize=11)
    page.insert_text((72, 160), f"Table {{i+1}}.1: Business Analysis Technique Mapping.", fontsize=11)
    # Draw vector figure (15 shapes covering >10% of page)
    sh = page.new_shape()
    for k in range(15):
        sh.draw_rect(fitz.Rect(72 + (k % 5) * 85, 200 + (k // 5) * 90, 145 + (k % 5) * 85, 260 + (k // 5) * 90))
    sh.finish(color=(0, 0, 0), width=1)
    sh.commit()
    # Rotated watermark on every page
    page.insert_text((560, 700), "Complimentary IIBA Member Copy. Not for Distribution.", fontsize=10, rotate=90)
doc.save({path!r})
doc.close()
"""
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "CALIBRE", "DYLD_", "QT_"))}
    res = subprocess.run([py, "-c", script], env=clean_env, capture_output=True, check=False)
    _check(res.returncode == 0, f"Synthetic PDF creation failed: {res.stderr.decode()}")
    return path


def run_all_tests() -> dict:
    results: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="ebook_v22_test_") as tmp:
        # 1. PDF intake + independent PDF visual/table/watermark parity
        pdf_path = _make_synthetic_pdf(os.path.join(tmp, "sample_standard.pdf"))
        intake = inspect_pdf_intake(pdf_path)
        _check(intake["available"] is True, f"PDF intake unavailable: {intake}")
        _check(intake["verdict"] == "BLOCK_NEEDS_CLEAN_PRE_EPUB", f"Unexpected intake verdict: {intake}")
        _check(intake["watermark_pages"] >= 5, f"Expected watermark_pages >= 5: {intake}")
        _check(intake["numbered_figures"] >= 5, f"Expected numbered_figures >= 5: {intake}")
        _check(intake["numbered_tables"] >= 5, f"Expected numbered_tables >= 5: {intake}")

        # Translated EPUB missing all figures & tables and leaking watermark MUST FAIL compare_books
        bad_pdf_trn = _make_epub(
            os.path.join(tmp, "bad_pdf_trn.epub"),
            "Sample Standard [Vietnamese]",
            "IIBA",
            [
                (
                    "c01.xhtml",
                    "Chương 1",
                    "<p lang='vi'>Chương 1 phân tích chiến lược trong năm 2025. Member Copy Not for Distribution. "
                    "Member Copy Not for Distribution. Member Copy Not for Distribution.</p>",
                )
            ],
        )
        cmp_pdf = compare_books(pdf_path, bad_pdf_trn, mode="only")
        _check(cmp_pdf["passed"] is False, "Expected PDF parity failure when figures/tables dropped & watermark leaked")
        smf = cmp_pdf["checks"]["structural_and_media_fidelity"]
        _check(smf["ok"] is False, f"Expected structural_and_media_fidelity fail: {smf}")
        _check(smf["pdf_visual_ok"] is False, f"Expected pdf_visual_ok False: {smf}")
        _check(smf["table_retention_ok"] is False, f"Expected table_retention_ok False: {smf}")
        results["test_1_pdf_intake_and_no_false_pass"] = {"ok": True, "verdict": intake["verdict"]}

        # 2. Technical standard profile + 3-tier terminology policy + collision quarantine + pack sanity
        std_epub = _make_epub(
            os.path.join(tmp, "babok_fixture.epub"),
            "A Guide to the Business Analysis Body of Knowledge (BABOK Guide)",
            "IIBA",
            [
                (
                    "c01.xhtml",
                    "Strategy Analysis",
                    "<h1>Strategy Analysis</h1>"
                    "<p>The Business Analyst performs Elicitation and Collaboration with every Stakeholder "
                    "and manages Stakeholders across the Requirements Life Cycle Management knowledge area. "
                    "Root Cause Analysis and Functional Decomposition are applied alongside Use Case and User Story.</p>"
                    "<p>They evaluate solutions, monitor backlog items, and verify Traceability across releases.</p>",
                )
            ],
        )
        prof = analyze_book_profile(std_epub)
        _check(prof["detected_genre"] == "technical_standard", f"Got {prof['detected_genre']}")
        _check(prof["terminology_policy"] == "keep_en_technical", f"Got {prof['terminology_policy']}")
        _check("Terminology Policy (keep_en_technical)" in prof["book_context_card"], "Missing Terminology Policy line")

        keep_en_file = os.path.join(tmp, "keep_en.txt")
        with open(keep_en_file, "w", encoding="utf-8") as f:
            # "Stakeholder" collides inside "Stakeholders" -> MUST be quarantined!
            # "Root Cause Analysis" has exact word boundaries -> MUST be active keep_en!
            f.write("Root Cause Analysis\nFunctional Decomposition\nStakeholder\nUse Case\n")

        gl = build_glossary(
            std_epub,
            domain_bank_path=None,
            keep_en_path=keep_en_file,
            policy="keep_en_technical",
            domains="none",
        )
        active_terms = {e["term"]: e for e in gl["entries"]}
        quarantined_terms = {q["term"] for q in gl["collision_quarantined"]}
        _check(
            "Root Cause Analysis" in active_terms and active_terms["Root Cause Analysis"]["translation"] == "Root Cause Analysis",
            f"Root Cause Analysis not locked: {active_terms}",
        )
        _check("Stakeholder" in quarantined_terms, f"Expected Stakeholder collision quarantine, got {gl['collision_quarantined']}")
        sane_bad, reason_bad = _is_semantically_sane_pack_pair("user story", "là người dùng")
        _check(sane_bad is False and reason_bad == "copula_fragment_translation", f"Sanity check failed: {sane_bad}, {reason_bad}")
        results["test_2_technical_profile_and_term_policy"] = {
            "ok": True,
            "genre": prof["detected_genre"],
            "quarantined": sorted(quarantined_terms),
        }

        # 3. Code/monospace protection + zero false-positive P0 + inline_code_markup_drop detection
        code_listing = (
            "import random<br/>import string<br/>def build_character_pool():<br/>"
            "    pool = string.ascii_letters + string.digits<br/>"
            "    while True:<br/>        for ch in pool:<br/>            print(ch)<br/>"
            "        return pool<br/>"
            "class Pet:<br/>    def __init__(self, name):<br/>        self.name = name<br/>"
            "# Build pool and validate long python code listing over 500 characters "
            + ("x = x + 1<br/>" * 20)
        )
        src_code_epub = _make_epub(
            os.path.join(tmp, "cs_src.epub"),
            "Computer Science Fixture",
            "Author",
            [
                (
                    "c01.xhtml",
                    "Chapter 1",
                    "<h1>Chapter 1</h1>"
                    "<p>Variables like <samp>RAM16K</samp>, <samp>ALU</samp>, <samp>CPU</samp>, "
                    "<samp>Mux</samp>, <samp>Nand</samp>, <samp>DFF</samp>, <samp>KBD</samp>, "
                    "<samp>SCREEN</samp>, <samp>ROM</samp>, <samp>JMP</samp>, <samp>JEQ</samp>, "
                    "<samp>A</samp>, <samp>D</samp>, <samp>M</samp>, <samp>SP</samp>, "
                    "<samp>LCL</samp>, <samp>ARG</samp>, <samp>THIS</samp>, <samp>THAT</samp>, "
                    "<samp>TEMP</samp>, <samp>R0</samp> are hardware registers in 2024.</p>"
                    f"<p>{code_listing}</p>"
                    "<p>Berger, W. (2018). A More Beautiful Question: The Power of Inquiry. Bloomsbury Publishing.</p>",
                )
            ],
        )
        trn_code_epub = _make_epub(
            os.path.join(tmp, "cs_trn.epub"),
            "Computer Science Fixture [Vietnamese]",
            "Author",
            [
                (
                    "c01.xhtml",
                    "Chương 1",
                    "<h1>Chương 1</h1>"
                    "<p lang='vi'>Các biến phần cứng như RAM16K, ALU, CPU, Mux, Nand, DFF, KBD, SCREEN, ROM, JMP, "
                    "JEQ, A, D, M, SP, LCL, ARG, THIS, THAT, TEMP, R0 là các thanh ghi quan trọng trong năm 2024. "
                    "Bạn có thể kiểm tra giá trị của biến (number) và (number) và (number) trong vòng lặp.</p>"
                    f"<p lang='vi'>{code_listing}</p>"
                    "<p>Berger, W. (2018). A More Beautiful Question: The Power of Inquiry. Bloomsbury Publishing.</p>",
                )
            ],
        )
        polish_epub(trn_code_epub, profile="nonfiction", source_path=src_code_epub)
        gate_code = run_epub_gate(trn_code_epub, mode="only", source_path=src_code_epub)
        _check(gate_code["passed"] is True, f"Code book failed gate: {json.dumps(gate_code, ensure_ascii=False)}")
        _check(gate_code["verification_status"] == "PASS", f"Expected PASS status: {gate_code['verification_status']}")
        _check(gate_code["gates"]["zero_mega_blobs"]["ok"] is True, "Code block tripped zero_mega_blobs")
        _check(gate_code["metrics"]["code_paras_skipped"] >= 1, "Expected code_paras_skipped >= 1")

        audit_code = audit_epub_exceptions(trn_code_epub, source_path=src_code_epub, mode="only")
        _check(audit_code["summary"]["p0_critical"] == 0, f"Unexpected P0 on code/biblio: {audit_code['exceptions']}")
        codes_found = {e["code"] for e in audit_code["exceptions"]}
        _check("inline_code_markup_drop" in codes_found, f"Expected inline_code_markup_drop P1, got {codes_found}")
        _check("bibliography_english_citation" in codes_found, f"Expected bibliography P2, got {codes_found}")
        results["test_3_code_guard_and_zero_false_p0"] = {
            "ok": True,
            "p0_critical": audit_code["summary"]["p0_critical"],
            "codes_detected": sorted(codes_found),
        }

        # 4. 3-state UNVERIFIED_NO_SOURCE & transactional pipeline rollback on failure
        gate_nosrc = run_epub_gate(trn_code_epub, mode="only", source_path=None)
        _check(gate_nosrc["verification_status"] == "UNVERIFIED_NO_SOURCE", f"Got {gate_nosrc['verification_status']}")
        _check(gate_nosrc["gates"]["source_parity"]["status"] == "UNVERIFIED", "Expected UNVERIFIED source_parity")

        failing_epub = _make_epub(
            os.path.join(tmp, "failing.epub"),
            "Failing Book [Vietnamese]",
            "Author",
            [
                (
                    "c01.xhtml",
                    "Chương 1",
                    "<p lang='vi'>Đoạn có placeholder còn sót {{id_000123}} nên bắt buộc phải fail và rollback.</p>",
                )
            ],
        )
        orig_sha = sha256_file(failing_epub)
        pipe_res = run_pipeline(failing_epub, mode="only", profile="nonfiction")
        _check(pipe_res["passed"] is False, "Expected failing pipeline run")
        _check(pipe_res["rolled_back"] is True, "Expected transactional rollback")
        _check(sha256_file(failing_epub) == orig_sha, "Original EPUB was mutated despite failed gate!")
        _check(bool(pipe_res["failed_candidate_path"] and os.path.exists(pipe_res["failed_candidate_path"])), "Missing failed candidate")
        results["test_4_unverified_state_and_rollback"] = {
            "ok": True,
            "rolled_back": pipe_res["rolled_back"],
            "original_sha_preserved": True,
        }

        # 5. Vietnamese AI-tells ("mùi AI") detection without breaking Design 101 em-dash / curly quotes
        slop_body = "<h1>Chương 1</h1>" + (
            "<p lang='vi'>Trong bối cảnh cạnh tranh khốc liệt ngày nay, trải nghiệm khách hàng đóng vai trò then chốt "
            "trong mọi doanh nghiệp. Điều đáng chú ý là điều này không chỉ giúp giữ chân người mua mà còn tạo lợi thế. "
            "Về bản chất, đây là minh chứng cho chất lượng dịch vụ để đưa thương hiệu lên một tầm cao mới. "
            "Hãy cùng đi sâu vào từng điểm chạm để hiểu rõ hơn. Tóm lại, doanh nghiệp cần đầu tư bài bản hơn nữa.</p>"
        ) * 5
        clean_body = "<h1>Chương 2</h1>" + (
            "<p lang='vi'>“Khách hàng nhớ cách bạn xử lý lúc họ gặp sự cố — chứ không phải khẩu hiệu trên tường.” "
            "Câu nói ngắn đó đủ tóm gọn toàn bộ bài học của chương này. Khi nhân viên trực tổng đài lắng nghe bình tĩnh, "
            "hỏi đúng hai câu rồi giải quyết dứt điểm trong ba phút, người gọi cúp máy với cảm giác nhẹ nhõm thay vì bực bội. "
            "Ngược lại, nếu họ bị chuyển máy ba vòng qua ba bộ phận khác nhau chỉ để đọc lại mã đơn hàng, mọi nỗ lực quảng cáo "
            "trước đó coi như đổ sông đổ biển.</p>"
        ) * 5
        ai_epub = _make_epub(
            os.path.join(tmp, "ai_slop_check.epub"),
            "AI Slop Check [Vietnamese]",
            "Author",
            [("c01.xhtml", "Chương 1", slop_body), ("c02.xhtml", "Chương 2", clean_body)],
        )
        audit_ai = audit_epub_exceptions(ai_epub, mode="only")
        ai_hits = [e for e in audit_ai["exceptions"] if e["code"] == "ai_slop_hotspot"]
        _check(len(ai_hits) == 1 and ai_hits[0]["file"].endswith("c01.xhtml"), f"Expected ai_slop_hotspot only on c01, got {ai_hits}")
        sh = audit_ai["summary"].get("style_health") or {}
        _check(sh.get("ai_tell_hits", 0) >= 5, f"Expected style_health.ai_tell_hits >= 5, got {sh}")
        _check(len(sh.get("top_hotspot_chapters") or []) == 1, f"Expected 1 hotspot chapter, got {sh}")
        results["test_5_vietnamese_ai_slop_and_design101_safety"] = {
            "ok": True,
            "flagged_file": ai_hits[0]["file"],
            "clean_design101_chapter_unflagged": True,
            "style_health": sh,
        }

    return {"passed": all(v["ok"] for v in results.values()), "tests": results}


if __name__ == "__main__":
    out = run_all_tests()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out["passed"] else 1)
