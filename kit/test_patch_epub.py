"""Offline regression tests for kit/patch_epub.py."""

import json
import os
import sys
import tempfile
import unittest
import zipfile

from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit import patch_epub as pe
from kit.css_foundation import build_foundation_css


def _make_minimal_epub(path: str, chapters: dict[str, str], lang: str = "vi", toc_items: list[tuple[str, str]] | None = None, title: str = "Test Book") -> None:
    if toc_items is None:
        toc_items = [("Chương 1", k) for k in chapters]
    manifest_items = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="design101-foundation.css" media-type="text/css"/>',
    ]
    spine_items = []
    for i, name in enumerate(chapters):
        manifest_items.append(f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine_items.append(f'<itemref idref="c{i}"/>')

    opf = f'''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="uid">urn:uuid:00000000-0000-0000-0000-000000000001</dc:identifier>
    <dc:title>{title}</dc:title>
    <dc:language>{lang}</dc:language>
    <dc:creator>Test Author</dc:creator>
  </metadata>
  <manifest>{''.join(manifest_items)}</manifest>
  <spine toc="ncx">{''.join(spine_items)}</spine>
</package>'''

    nav_points = []
    for i, (lbl, src) in enumerate(toc_items, 1):
        nav_points.append(
            f'<navPoint id="np{i}" playOrder="{i}"><navLabel><text>{lbl}</text></navLabel><content src="{src}"/></navPoint>'
        )
    ncx = f'''<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="urn:uuid:00000000-0000-0000-0000-000000000001"/></head>
  <docTitle><text>Test Book</text></docTitle>
  <navMap>{''.join(nav_points)}</navMap>
</ncx>'''

    container = '''<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>'''

    css = build_foundation_css("nonfiction")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/toc.ncx", ncx)
        zf.writestr("OEBPS/design101-foundation.css", css)
        for name, body in chapters.items():
            xhtml = f'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}">
<head><title>Test</title><link rel="stylesheet" type="text/css" href="design101-foundation.css"/></head>
<body>{body}</body></html>'''
            zf.writestr(f"OEBPS/{name}", xhtml)


class TestPatchEpub(unittest.TestCase):
    def test_inline_roundtrip_and_critical_drop_guard(self):
        el = etree.fromstring(
            '<p xmlns="http://www.w3.org/1999/xhtml">Anh ta nói <em>rất rõ</em><sup><a href="#fn1">1</a></sup>.</p>'
        )
        tok, imap = pe._tokenize_inline(el)
        self.assertIn("«t0»rất rõ«/t0»", tok)
        self.assertIn("«t1»«t2»1«/t2»«/t1»", tok)

        # Good rewrite preserving markers
        ok, err = pe._restore_inline(el, "Người ấy nói «t0»rất rõ ràng«/t0»«t1»«t2»1«/t2»«/t1».", imap)
        self.assertTrue(ok, err)
        xml_out = etree.tostring(el, encoding="unicode")
        self.assertIn('href="#fn1"', xml_out)
        self.assertIn("rất rõ ràng", xml_out)

        # Bad rewrite dropping footnote link MUST be refused
        ok_bad, err_bad = pe._restore_inline(el, "Người ấy nói «t0»rất rõ ràng«/t0».", imap)
        self.assertFalse(ok_bad)
        self.assertTrue(err_bad and "dropped_critical_inline" in err_bad)

        # XSS payload injected into vi_new MUST stay inert escaped text
        ok_xss, _ = pe._restore_inline(el, '<script>alert(1)</script> «t1»«t2»1«/t2»«/t1»', imap)
        self.assertTrue(ok_xss)
        self.assertEqual(len(el.xpath(".//*[local-name()='script']")), 0)
        self.assertIn("&lt;script&gt;", etree.tostring(el, encoding="unicode"))

    def test_smart_quotes_and_ellipses_skip_citations(self):
        p = etree.fromstring(
            '<p xmlns="http://www.w3.org/1999/xhtml">Ông nói "xin chào" và chờ . . . . rồi nói "đi thôi".</p>'
        )
        qn = pe._smart_quotes_in_block(p)
        en = pe._normalize_ellipses_in_block(p)
        self.assertEqual(qn, 4)
        self.assertEqual(en, 1)
        self.assertEqual(pe._plain_text(p), "Ông nói “xin chào” và chờ… rồi nói “đi thôi”.")

        cit = etree.fromstring(
            '<p xmlns="http://www.w3.org/1999/xhtml">1 Berne, E. "Primal Images." Psychiatric Quarterly, 1957.</p>'
        )
        self.assertEqual(pe._smart_quotes_in_block(cit), 0)

        code_wrap = etree.fromstring(
            '<p xmlns="http://www.w3.org/1999/xhtml">Gọi lệnh "<code>do("a")</code>" để chạy.</p>'
        )
        self.assertEqual(pe._smart_quotes_in_block(code_wrap), 2)
        self.assertEqual(pe._plain_text(code_wrap), 'Gọi lệnh “do("a")” để chạy.')

    def test_stitch_mid_sentence_splits_and_preserve_anchors(self):
        body = etree.fromstring(
            '<body xmlns="http://www.w3.org/1999/xhtml">'
            '<p>Đây là một đoạn văn rất dài nhằm minh họa rõ ràng trường hợp câu văn bị ngắt dòng cứng ở ngay giữa cụm danh từ bên ngoài</p>'
            '<p>(tránh né trách nhiệm) nhưng cần được nối liền lại gọn gàng.</p>'
            '<p>Đây là một đoạn văn thứ hai cũng rất dài nhằm kiểm tra trường hợp đoạn kế tiếp có thuộc tính đánh dấu riêng biệt</p>'
            '<p id="anchor1">(giữ nguyên không nối để khỏi mất neo).</p>'
            '</body>'
        )
        n, _ = pe._stitch_mid_sentence_splits(body)
        self.assertEqual(n, 1)
        ps = body.xpath("./*[local-name()='p']")
        self.assertEqual(len(ps), 3)
        self.assertIn("bên ngoài (tránh né trách nhiệm)", pe._plain_text(ps[0]))

    def test_extract_apply_stale_lock_and_dedup_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            src_epub = os.path.join(td, "src.epub")
            vi_epub = os.path.join(td, "vi.epub")
            ticket_path = os.path.join(td, "ticket.json")
            terms_path = os.path.join(td, "terms.json")
            backup_dir = os.path.join(td, "backups")

            src_body = (
                '<h1 id="ch1">Chapter 1</h1>'
                '<p>He explains the Parent (Parent) and the Adult (Adult) state carefully.</p>'
                '<p>He sees that the Adult (Adult) helps people talk clearly every day.</p>'
                '<p>The Adult (Adult) acts calmly in a real situation with respect.</p>'
                '<p id="fn1">1 Berne, E. "Test Citation." Psychiatric Press, 1964.</p>'
            )
            vi_body = (
                '<h1 id="ch1">Chương 1: Dịch thô</h1>'
                '<p>Anh ta giải thích trạng thái Phụ huynh (parent) và Người lớn (adult)<sup><a href="#fn1">1</a></sup> rất kỹ.</p>'
                '<p>Anh ta nhận thấy Người lớn (adult) thực hiện một sự thay đổi tích cực mỗi ngày.</p>'
                '<p>Người lớn (adult) hành xử bình tĩnh. Về bản chất, “điều này” là tốt.</p>'
                '<p id="fn1">1 Berne, E. "Test Citation." Psychiatric Press, 1964.</p>'
            )
            _make_minimal_epub(src_epub, {"ch1.xhtml": src_body}, lang="en", toc_items=[("Chapter 1", "ch1.xhtml")])
            _make_minimal_epub(vi_epub, {"ch1.xhtml": vi_body}, lang="vi", toc_items=[("Chương 1: Dịch thô", "ch1.xhtml")])

            res_ext = pe.extract_tickets(vi_epub, ticket_path, source_path=src_epub, include_toc=True)
            self.assertEqual(res_ext["total_items"], 3)
            self.assertEqual(res_ext["total_toc_items"], 1)

            with open(ticket_path, "r", encoding="utf-8") as f:
                t = json.load(f)
            # Verify source alignment & inline footnote preservation
            self.assertIn("He explains", t["items"][0]["src_en"])
            t["items"][0]["vi_new"] = t["items"][0]["vi_current"].replace("Anh ta", "Người chơi")
            # Intentionally corrupt hash on item 1 to test stale-lock refusal
            t["items"][1]["before_sha256"] = "0" * 64
            t["items"][1]["vi_new"] = "SHOULD BE REJECTED"
            t["toc_items"][0]["vi_new"] = "Chương 1: Bản chuẩn"
            with open(ticket_path, "w", encoding="utf-8") as f:
                json.dump(t, f, ensure_ascii=False, indent=2)

            with open(terms_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "replacements": [
                            {"pattern": r"\bPhụ huynh\b", "replace": "Cha mẹ", "case_sensitive": True, "label": "Parent->Cha mẹ"}
                        ]
                    },
                    f,
                    ensure_ascii=False,
                )

            out_epub = os.path.join(td, "out.epub")
            res_app = pe.apply_patches(
                vi_epub,
                ticket_path=ticket_path,
                source_path=src_epub,
                output_path=out_epub,
                backup_dir=backup_dir,
                normalize_typography=True,
                dedup_parentheticals=True,
                term_rules_path=terms_path,
                require_source=True,
            )
            self.assertTrue(res_app["passed"], json.dumps(res_app, ensure_ascii=False))
            self.assertEqual(res_app["stats"]["ticket_applied"], 1)
            self.assertEqual(len(res_app["stats"]["ticket_rejected"]), 1)
            self.assertEqual(res_app["stats"]["ticket_rejected"][0]["reason"], "stale_sha256_mismatch")
            self.assertEqual(res_app["stats"]["toc_applied"], 1)
            self.assertEqual(res_app["stats"]["parentheticals_removed"], 2)
            self.assertEqual(res_app["stats"]["term_replacements"].get("Parent->Cha mẹ"), 1)
            self.assertTrue(os.path.exists(res_app["backup_epub"]))

            with zipfile.ZipFile(out_epub, "r") as zf:
                first = zf.infolist()[0]
                self.assertEqual(first.filename, "mimetype")
                self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
                ch_txt = zf.read("OEBPS/ch1.xhtml").decode("utf-8")
                ncx_txt = zf.read("OEBPS/toc.ncx").decode("utf-8")
                self.assertIn("Người chơi giải thích", ch_txt)
                self.assertIn("Cha mẹ", ch_txt)
                self.assertNotIn("SHOULD BE REJECTED", ch_txt)
                self.assertIn('href="#fn1"', ch_txt)
                self.assertEqual(ch_txt.count("(adult)"), 1)
                self.assertIn("Chương 1: Bản chuẩn", ncx_txt)

    def test_split_merge_alignment_confidence_and_overlap_guard(self):
        with tempfile.TemporaryDirectory() as td:
            src_epub = os.path.join(td, "src.epub")
            vi_epub = os.path.join(td, "vi.epub")
            ticket_path = os.path.join(td, "ticket.json")
            split_dir = os.path.join(td, "parts")
            merged_path = os.path.join(td, "merged.json")

            # Source has 3 paragraphs vs VI 2 paragraphs -> triggers proportional_approx warning
            src_body = (
                '<p>First paragraph about Parent ego state.</p>'
                '<p>Extra publisher note paragraph.</p>'
                '<p>Second paragraph about Adult ego state.</p>'
            )
            vi_body = (
                '<p>Anh ta giải thích trạng thái Phụ huynh rất kỹ lưỡng và rõ ràng mỗi ngày.</p>'
                '<p>Cô ta thực hiện một sự điều chỉnh hợp lý trong sinh hoạt gia đình hằng ngày.</p>'
            )
            _make_minimal_epub(src_epub, {"ch1.xhtml": src_body}, lang="en", toc_items=[("Chapter 1", "ch1.xhtml")])
            _make_minimal_epub(vi_epub, {"ch1.xhtml": vi_body}, lang="vi", toc_items=[("Chương 1", "ch1.xhtml")])

            pe.extract_tickets(vi_epub, ticket_path, source_path=src_epub)
            with open(ticket_path, "r", encoding="utf-8") as f:
                base = json.load(f)
            self.assertEqual(base["total_items"], 2)
            self.assertEqual(base["items"][0]["alignment_confidence"], "proportional_approx")

            sp_res = pe.split_ticket(ticket_path, batches=2, out_dir=split_dir)
            self.assertEqual(len(sp_res["batches_written"]), 2)
            p1 = sp_res["batches_written"][0]["path"]
            p2 = sp_res["batches_written"][1]["path"]

            # Simulate shifted-block overwrite on part 1 -> merge strict MUST refuse low_overlap
            with open(p1, "r", encoding="utf-8") as f:
                d1 = json.load(f)
            d1["items"][0]["vi_new"] = "Nội dung hoàn toàn khác biệt nói về thời tiết mùa đông ngoài biển xa."
            with open(p1, "w", encoding="utf-8") as f:
                json.dump(d1, f, ensure_ascii=False, indent=2)

            with open(p2, "r", encoding="utf-8") as f:
                d2 = json.load(f)
            d2["items"][0]["vi_new"] = "Người mẹ điều chỉnh hợp lý trong sinh hoạt gia đình hằng ngày."
            with open(p2, "w", encoding="utf-8") as f:
                json.dump(d2, f, ensure_ascii=False, indent=2)

            m_bad = pe.merge_tickets(ticket_path, [p1, p2], merged_path, min_overlap=0.25, strict=True)
            self.assertFalse(m_bad["passed"])
            self.assertEqual(len(m_bad["low_overlap"]), 1)

            # Fix part 1 properly -> merge strict PASSES
            d1["items"][0]["vi_new"] = "Người chơi giải thích trạng thái Phụ huynh rất kỹ lưỡng và rõ ràng mỗi ngày."
            with open(p1, "w", encoding="utf-8") as f:
                json.dump(d1, f, ensure_ascii=False, indent=2)

            m_ok = pe.merge_tickets(ticket_path, [p1, p2], merged_path, min_overlap=0.25, strict=True)
            self.assertTrue(m_ok["passed"], json.dumps(m_ok, ensure_ascii=False))

            # Verify apply_patches also enforces low_overlap_guard independently
            with open(merged_path, "r", encoding="utf-8") as f:
                md = json.load(f)
            md["items"][0]["vi_new"] = "Nội dung khác hẳn về tàu lửa chạy qua sa mạc."
            with open(merged_path, "w", encoding="utf-8") as f:
                json.dump(md, f, ensure_ascii=False, indent=2)
            out_epub = os.path.join(td, "out.epub")
            app_res = pe.apply_patches(
                vi_epub,
                ticket_path=merged_path,
                source_path=src_epub,
                output_path=out_epub,
                backup_dir=os.path.join(td, "backups"),
                min_overlap=0.25,
            )
            self.assertTrue(any("low_overlap_guard" in r["reason"] for r in app_res["stats"]["ticket_rejected"]))

    def test_readability_extract_tone_normalize_and_triple_toc_sync(self):
        with tempfile.TemporaryDirectory() as td:
            vi_epub = os.path.join(td, "downloaded_vi.epub")
            ticket_path = os.path.join(td, "ticket.json")
            out_epub = os.path.join(td, "out.epub")
            backup_dir = os.path.join(td, "backups")

            nav_xhtml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="vi">'
                '<head><title>Nav</title><link rel="stylesheet" type="text/css" href="design101-foundation.css"/></head>'
                '<body><nav epub:type="toc" id="toc"><h1>Mục lục</h1><ol>'
                '<li><a href="text/ch1.xhtml#sec-1">Đặt Câu hỏi về Cấu trúc Tư duy</a></li>'
                '</ol></nav></body></html>'
            )
            inbook_toc = (
                '<h1>Mục lục</h1>'
                '<ol><li><a href="ch1.xhtml#sec-1">Đặt Câu hỏi về Cấu trúc Tư duy</a></li></ol>'
            )
            ch1_body = (
                '<section id="sec-1">'
                '<h1>Đặt Câu hỏi về Cấu trúc Tư duy</h1>'
                '<p>Tư duy bên trong các bộ môn học thuật được hướng đạo một cách có phê phán bởi những câu hỏi đi trước trong việc giải quyết vấn đề và đánh giá sự rõ ràng, tính chính xác, đồng thời phân biệt việc đưa ra quyết định hợp lý trong chừng mực dữ kiện được xác minh đầy đủ.</p>'
                '<p>Đoạn ngắn bình thường để đối chiếu kiểm tra độ rõ ràng.</p>'
                '</section>'
            )
            _make_minimal_epub(
                vi_epub,
                {"text/toc_page.xhtml": inbook_toc, "text/ch1.xhtml": ch1_body},
                lang="vi",
                toc_items=[("Đặt Câu hỏi về Cấu trúc Tư duy", "text/ch1.xhtml#sec-1")],
            )
            # Inject EPUB/nav.xhtml referencing text/ch1.xhtml#sec-1 across directory boundary
            vi_epub_nav = os.path.join(td, "downloaded_vi_nav.epub")
            with zipfile.ZipFile(vi_epub, "r") as zin, zipfile.ZipFile(vi_epub_nav, "w", zipfile.ZIP_DEFLATED) as zout:
                opf_txt = zin.read("OEBPS/content.opf").decode("utf-8").replace(
                    '<item id="css"',
                    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="css"',
                )
                for item in zin.infolist():
                    if item.filename == "OEBPS/content.opf":
                        zout.writestr(item, opf_txt.encode("utf-8"))
                    else:
                        zout.writestr(item, zin.read(item.filename))
                zout.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"))
            # Fix relative hrefs inside text/toc_page.xhtml and OEBPS/content.opf manifest
            # (repack CSS link relative path for text/*.xhtml so epub_gate foundation check stays happy)
            vi_epub_ready = os.path.join(td, "ready.epub")
            with zipfile.ZipFile(vi_epub_nav, "r") as zin, zipfile.ZipFile(vi_epub_ready, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename in ("OEBPS/text/ch1.xhtml", "OEBPS/text/toc_page.xhtml"):
                        data = data.decode("utf-8").replace('href="design101-foundation.css"', 'href="../design101-foundation.css"').encode("utf-8")
                    zout.writestr(item, data)

            ext = pe.extract_tickets(vi_epub_ready, ticket_path, chapters=["ch1.xhtml"], readability=True)
            self.assertGreaterEqual(ext["total_items"], 2)

            with open(ticket_path, "r", encoding="utf-8") as f:
                t = json.load(f)
            by_tag = {it["tag"]: it for it in t["items"]}
            self.assertIn("mid_title_case", by_tag["h1"]["reasons"])
            self.assertTrue(any(r.startswith("academic_stiffness:") for r in by_tag["p"]["reasons"]))
            self.assertIn("long_dense_sentence", by_tag["p"]["reasons"])

            # Edit h1 + p (intentionally inserting new-style tone 'hoá'/'tuỳ'/'uỷ' to verify auto-normalization to old style)
            by_tag["h1"]["vi_new"] = "Đặt câu hỏi về cấu trúc tư duy"
            by_tag["p"]["vi_new"] = (
                "Trong mọi ngành học, câu hỏi nền tảng mới là thứ dẫn dắt tư duy. "
                "Nhờ đó, ta đánh giá rõ dữ kiện và văn hoá tranh luận tuỳ từng hoàn cảnh."
            )
            by_tag["p"]["allow_retranslate"] = True
            with open(ticket_path, "w", encoding="utf-8") as f:
                json.dump(t, f, ensure_ascii=False, indent=2)

            app = pe.apply_patches(
                vi_epub_ready,
                ticket_path=ticket_path,
                output_path=out_epub,
                backup_dir=backup_dir,
                normalize_typography=True,
                tone_style="old",
            )
            self.assertTrue(app["passed"], json.dumps(app, ensure_ascii=False))
            self.assertGreaterEqual(app["stats"]["toc_links_synced"], 3)
            self.assertGreaterEqual(app["stats"]["tone_words_normalized"], 2)

            with zipfile.ZipFile(out_epub, "r") as zf:
                ch_txt = zf.read("OEBPS/text/ch1.xhtml").decode("utf-8")
                ncx_txt = zf.read("OEBPS/toc.ncx").decode("utf-8")
                nav_txt = zf.read("OEBPS/nav.xhtml").decode("utf-8")
                inbook_txt = zf.read("OEBPS/text/toc_page.xhtml").decode("utf-8")
                self.assertIn("văn hóa tranh luận tùy từng hoàn cảnh", ch_txt)
                self.assertIn("Đặt câu hỏi về cấu trúc tư duy", ncx_txt)
                self.assertIn("Đặt câu hỏi về cấu trúc tư duy", nav_txt)
                self.assertIn("Đặt câu hỏi về cấu trúc tư duy", inbook_txt)

            dr = pe.diff_report(vi_epub_ready, out_epub)
            self.assertLess(dr["delta"]["academic_stiffness_hits"], 0)
            self.assertLess(dr["delta"]["long_sentences_ge35w"], 0)

    def test_epub3_nav_bare_sync_landmarks_guard_and_html_healers(self):
        from kit.polish_typography import heal_malformed_list_nesting, strip_dangling_css_urls
        from kit.code_guard import is_bibliography_or_citation

        # 1. Malformed list healing
        body = etree.fromstring(
            '<body xmlns="http://www.w3.org/1999/xhtml">'
            '<h2><li>Mục</li><li>một</li></h2>'
            '<ol><li>Cha</li><ul><li>Con</li></ul><p>Đoạn lạc</p></ol>'
            '<ol><ol><li>Cháu</li></ol></ol>'
            '</body>'
        )
        fixes = heal_malformed_list_nesting(body)
        self.assertGreaterEqual(fixes, 4)
        self.assertEqual(len(body.xpath(".//*[local-name()='h2']/*[local-name()='li']")), 0)
        self.assertEqual(len(body.xpath(".//*[local-name()='ol']/*[local-name()='ul']")), 0)
        self.assertEqual(len(body.xpath(".//*[local-name()='ol']/*[local-name()='ol']")), 0)
        self.assertEqual(len(body.xpath(".//*[local-name()='ol']/*[local-name()='p']")), 0)

        # 2. Dangling CSS url() removal
        css = ".bad { background-image: url('../Images/missing.png'); color: inherit; } .ok { background: url('../Images/real.png'); }"
        cleaned, rem = strip_dangling_css_urls(css, "OEBPS/Styles/main.css", {"OEBPS/Images/real.png"})
        self.assertEqual(rem, 1)
        self.assertNotIn("missing.png", cleaned)
        self.assertIn("real.png", cleaned)

        # 3. History APA citations & copyright detection
        self.assertTrue(is_bibliography_or_citation("1. Carr, E. (1961), What is History? New York, NY: Random House."))
        self.assertTrue(is_bibliography_or_citation("1. Barzun, J. (1945/1980). Teacher in America. Indianapolis, IN."))
        self.assertTrue(is_bibliography_or_citation("Copyright © 2013 by Meg Gorzycki, Linda Elder and Richard Paul."))
        self.assertTrue(is_bibliography_or_citation("5. Schlesinger, A. Origins of the cold war. Foreign Affairs, 1967."))

        # 4. EPUB 3.0 nav-only bare-file sync + landmarks protection
        with tempfile.TemporaryDirectory() as td:
            ep = os.path.join(td, "epub3_nav_only.epub")
            tk = os.path.join(td, "ticket.json")
            out_ep = os.path.join(td, "out.epub")
            container = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
                '</container>'
            )
            opf = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                '<dc:identifier id="uid">urn:uuid:00000000-0000-0000-0000-000000000099</dc:identifier>'
                '<dc:title>EPUB3 Test</dc:title><dc:language>vi</dc:language><meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>'
                '</metadata>'
                '<manifest>'
                '<item id="nav" href="Text/nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                '<item id="c1" href="Text/chap1.xhtml" media-type="application/xhtml+xml"/>'
                '<item id="css" href="design101-foundation.css" media-type="text/css"/>'
                '</manifest>'
                '<spine><itemref idref="nav"/><itemref idref="c1"/></spine>'
                '</package>'
            )
            nav_doc = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="vi">'
                '<head><title>Mục lục</title><link rel="stylesheet" type="text/css" href="../design101-foundation.css"/></head>'
                '<body>'
                '<nav epub:type="toc" id="toc"><ol><li><a href="chap1.xhtml">Tại sao lại cẩn tư duy</a></li></ol></nav>'
                '<nav epub:type="landmarks" hidden=""><h2>Landmarks</h2><ol><li><a href="chap1.xhtml" epub:type="bodymatter">Start</a></li></ol></nav>'
                '</body></html>'
            )
            ch1_doc = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="vi">'
                '<head><title>Chương 1</title><link rel="stylesheet" type="text/css" href="../design101-foundation.css"/></head>'
                '<body><h1>Tại sao lại cẩn tư duy</h1><p>Đoạn văn tiếng Việt kiểm tra chuẩn hóa.</p></body></html>'
            )
            css = build_foundation_css("nonfiction")
            with zipfile.ZipFile(ep, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
                zf.writestr("META-INF/container.xml", container)
                zf.writestr("OEBPS/content.opf", opf)
                zf.writestr("OEBPS/design101-foundation.css", css)
                zf.writestr("OEBPS/Text/nav.xhtml", nav_doc)
                zf.writestr("OEBPS/Text/chap1.xhtml", ch1_doc)

            ext = pe.extract_tickets(ep, tk, readability=True)
            self.assertEqual(ext["total_items"], 1)  # nav.xhtml skipped automatically; heading flagged
            with open(tk, "r", encoding="utf-8") as f:
                tdat = json.load(f)
            tdat["items"][0]["vi_new"] = "Tại sao lại cần tư duy"
            with open(tk, "w", encoding="utf-8") as f:
                json.dump(tdat, f, ensure_ascii=False, indent=2)

            app = pe.apply_patches(ep, ticket_path=tk, output_path=out_ep, backup_dir=os.path.join(td, "b"), normalize_typography=True)
            self.assertTrue(app["passed"], json.dumps(app, ensure_ascii=False))
            self.assertEqual(app["stats"]["toc_links_synced"], 1)
            with zipfile.ZipFile(out_ep, "r") as zf:
                nav_out = zf.read("OEBPS/Text/nav.xhtml").decode("utf-8")
                self.assertIn(">Tại sao lại cần tư duy<", nav_out)
                self.assertIn(">Start<", nav_out)  # landmarks untouched!

    def test_anti_obscurity_concept_discovery_audit_and_one_touch_heading_sync(self):
        from kit.audit_exceptions import audit_epub_exceptions
        from kit.extract_glossary import build_glossary

        with tempfile.TemporaryDirectory() as td:
            src_epub = os.path.join(td, "src.epub")
            vi_epub = os.path.join(td, "vi.epub")
            out_epub = os.path.join(td, "out.epub")
            terms_path = os.path.join(td, "terms.json")

            src_body = (
                '<h1 id="s1">Chapter 1: Antifragile Leadership</h1>'
                '<h2>The Moral Governor and Diagonal Thinking</h2>'
                '<p>Diagonal thinking uses lateral reasoning, productive collision, and nonlinearity under asymmetric risk.</p>'
                '<p>An antifragile leader welcomes perspective fluidity and moral governor checks against nonlinearity in complex systems.</p>'
                '<p>Diagonal thinking beats linear thinking when cognitive friction sparks breakthroughs.</p>'
            )
            vi_body = (
                '<h1 id="s1">Chương 1: Lãnh đạo Phản mong manh trong Khủng hoảng</h1>'
                '<h2 id="s2">Vị thống đốc đạo đức và Tư duy đường chéo</h2>'
                '<p>Tính phản giòn khác với chống mong manh; người lãnh đạo cần vượt qua tính phi tuyến và suy luận bên.</p>'
                '<p>Trong khủng hoảng, rủi ro bất đối xứng và va chạm sản sinh đòi hỏi sự kiểm soát của việc ra quyết định.</p>'
                '<p>Bản chất vấn đề nằm ở cách bạn phản ứng với biến động.</p>'
            )
            inbook_toc = (
                '<h1>Mục lục</h1>'
                '<ol>'
                '<li><a href="ch1.xhtml#s1">Chương 1: Lãnh đạo Phản mong manh trong Khủng hoảng</a></li>'
                '<li><a href="ch1.xhtml#s2">Vị thống đốc đạo đức và Tư duy đường chéo</a></li>'
                '</ol>'
            )
            _make_minimal_epub(src_epub, {"ch1.xhtml": src_body}, lang="en", toc_items=[("Chapter 1", "ch1.xhtml#s1")])
            _make_minimal_epub(
                vi_epub,
                {"toc.xhtml": inbook_toc, "ch1.xhtml": vi_body},
                lang="vi",
                toc_items=[
                    ("Chương 1: Lãnh đạo Phản mong manh trong Khủng hoảng", "ch1.xhtml#s1"),
                    ("Vị thống đốc đạo đức và Tư duy đường chéo", "ch1.xhtml#s2"),
                ],
            )
            # Add EPUB nav.xhtml referencing ch1.xhtml#s1 and #s2
            vi_nav = os.path.join(td, "vi_nav.epub")
            nav_xhtml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="vi">'
                '<head><title>Nav</title><link rel="stylesheet" type="text/css" href="design101-foundation.css"/></head>'
                '<body><nav epub:type="toc" id="toc"><ol>'
                '<li><a href="ch1.xhtml#s1">Chương 1: Lãnh đạo Phản mong manh trong Khủng hoảng</a></li>'
                '<li><a href="ch1.xhtml#s2">Vị thống đốc đạo đức và Tư duy đường chéo</a></li>'
                '</ol></nav></body></html>'
            )
            with zipfile.ZipFile(vi_epub, "r") as zin, zipfile.ZipFile(vi_nav, "w", zipfile.ZIP_DEFLATED) as zout:
                opf_txt = zin.read("OEBPS/content.opf").decode("utf-8").replace(
                    '<item id="css"',
                    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="css"',
                )
                for item in zin.infolist():
                    zout.writestr(item, opf_txt.encode("utf-8") if item.filename == "OEBPS/content.opf" else zin.read(item.filename))
                zout.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"))

            # 1. Concept discovery finds uncovered book-specific terms
            gl = build_glossary(src_epub, domain_bank_path=None, domains="none")
            c_low = {c["term"].lower() for c in gl["concept_candidates"]}
            self.assertIn("antifragile", c_low)
            self.assertIn("diagonal thinking", c_low)
            self.assertIn("moral governor", c_low)
            self.assertIn("lateral reasoning", c_low)
            self.assertIn("nonlinearity", c_low)

            # 2. Audit catches opaque calques, competing variants, and heading Title Case
            aud_before = audit_epub_exceptions(vi_nav, source_path=src_epub, mode="only")
            sh_b = aud_before["summary"]["style_health"]
            self.assertGreaterEqual(sh_b["opaque_calque_hits"], 5)
            self.assertGreaterEqual(sh_b["heading_title_case_hits"], 1)
            codes_b = {e["code"] for e in aud_before["exceptions"]}
            self.assertIn("opaque_academic_calque", codes_b)
            self.assertIn("heading_english_title_case", codes_b)
            self.assertIn("term_variant_drift", codes_b)

            # 3. Focused readability extract skips clean short paragraph
            tk_f = os.path.join(td, "focused.json")
            pe.extract_tickets(vi_nav, tk_f, source_path=src_epub, focused_readability=True)
            with open(tk_f, "r", encoding="utf-8") as f:
                ft = json.load(f)
            self.assertFalse(any("Bản chất vấn đề" in it["vi_current"] for it in ft["items"]))

            # 4. 1-touch apply (--term-rules + --normalize-heading-case) triple-syncs body, NCX, nav.xhtml, in-book TOC
            with open(terms_path, "w", encoding="utf-8") as f:
                json.dump({
                    "replacements": [
                        {"pattern": r"\bTính phản giòn\b", "replace": "Sức bật nghịch cảnh", "case_sensitive": True},
                        {"pattern": r"\bPhản mong manh\b", "replace": "Vững mạnh qua biến động", "case_sensitive": True},
                        {"pattern": r"\bchống mong manh\b", "replace": "vững mạnh qua biến động", "case_sensitive": True},
                        {"pattern": r"\btính phi tuyến\b", "replace": "biến động không theo đường thẳng", "case_sensitive": True},
                        {"pattern": r"\bsuy luận bên\b", "replace": "suy luận đa chiều", "case_sensitive": True},
                        {"pattern": r"\bVị thống đốc đạo đức\b", "replace": "Chốt hãm đạo đức", "case_sensitive": True},
                        {"pattern": r"\bTư duy đường chéo\b", "replace": "Tư duy chéo", "case_sensitive": True},
                        {"pattern": r"\brủi ro bất đối xứng\b", "replace": "rủi ro lệch cán cân", "case_sensitive": True},
                        {"pattern": r"\bva chạm sản sinh\b", "replace": "va chạm tạo đột phá", "case_sensitive": True},
                    ]
                }, f, ensure_ascii=False)

            app = pe.apply_patches(
                vi_nav,
                output_path=out_epub,
                backup_dir=os.path.join(td, "b"),
                term_rules_path=terms_path,
                normalize_heading_case=True,
                normalize_typography=True,
            )
            self.assertTrue(app["passed"], json.dumps(app, ensure_ascii=False))
            self.assertGreaterEqual(app["stats"]["toc_links_synced"], 4)

            expected_h1 = "Chương 1: Lãnh đạo vững mạnh qua biến động trong khủng hoảng"
            expected_h2 = "Chốt hãm đạo đức và Tư duy chéo"
            with zipfile.ZipFile(out_epub, "r") as zf:
                self.assertIn(expected_h1, zf.read("OEBPS/ch1.xhtml").decode("utf-8"))
                self.assertIn(expected_h1, zf.read("OEBPS/toc.ncx").decode("utf-8"))
                self.assertIn(expected_h1, zf.read("OEBPS/nav.xhtml").decode("utf-8"))
                self.assertIn(expected_h1, zf.read("OEBPS/toc.xhtml").decode("utf-8"))
                self.assertIn(expected_h2, zf.read("OEBPS/toc.ncx").decode("utf-8"))
                self.assertIn(expected_h2, zf.read("OEBPS/nav.xhtml").decode("utf-8"))

            self.assertEqual(
                pe._normalize_vi_heading_case("Chương 10 Tư Duy Ngược Trong Khủng Hoảng"),
                "Chương 10 Tư duy ngược trong khủng hoảng",
            )
            aud_after = audit_epub_exceptions(out_epub, source_path=src_epub, mode="only")
            sh_a = aud_after["summary"]["style_health"]
            self.assertEqual(sh_a["opaque_calque_hits"], 0)
            self.assertEqual(sh_a["heading_title_case_hits"], 0)
            codes_a = {e["code"] for e in aud_after["exceptions"]}
            self.assertNotIn("term_variant_drift", codes_a)

    def test_thinking_philosophy_cultural_subtext_and_heading_leak_layer(self):
        from kit.audit_exceptions import audit_epub_exceptions
        from kit.book_profile import analyze_book_profile
        from kit.extract_glossary import build_glossary

        with tempfile.TemporaryDirectory() as td:
            src_epub = os.path.join(td, "ct_src.epub")
            vi_epub = os.path.join(td, "ct_vi.epub")
            tk_path = os.path.join(td, "ct_ticket.json")

            src_body = (
                '<h1>Chapter 1: Critical Thinking Skills</h1>'
                '<h2>Special Pleading</h2>'
                '<h2>Detecting the Whiff of Red Herrings</h2>'
                '<p>As Aristotle and Socrates showed in informal logic, watch out for Monty Python and the Argument Clinic.</p>'
                '<p>Do not confuse a Daily Mail headline with evidence, or play wordplay with Humpty Dumpty and a red herring.</p>'
                '<p>Beware begging the question, wishful thinking, and a Zen koan about one hand clapping.</p>'
                '<p>Sometimes writers hide a premise inside a pun about drinks and beers that trips careless readers every day.</p>'
            )
            vi_body = (
                '<h1>Chương 1: Kỹ năng tư duy phản biện</h1>'
                '<h2>Special Pleading</h2>'
                '<h2>Detecting the Whiff of Red Herrings</h2>'
                '<p>Như Aristotle và Socrates từng chỉ ra, hãy chú ý tới vở hài Phòng khám Lập luận của Monty Python.</p>'
                '<p>Đừng nhầm lẫn tiêu đề Daily Mail với bằng chứng, hay chơi chữ với Humpty Dumpty và lập luận cá trích đỏ.</p>'
                '<p>Hãy cảnh giác với lỗi đánh lạc hướng bằng cách đặt câu hỏi và vai luật sư của quỷ không có ngữ cảnh.</p>'
                '<p>Sometimes writers hide a premise inside a pun about drinks and beers that trips careless readers every day.</p>'
            )
            _make_minimal_epub(src_epub, {"ch1.xhtml": src_body}, lang="en", toc_items=[("Chapter 1", "ch1.xhtml")], title="Critical Thinking Skills For Dummies")
            _make_minimal_epub(vi_epub, {"ch1.xhtml": vi_body}, lang="vi", toc_items=[("Chương 1", "ch1.xhtml")])

            # 1. Auto-detect thinking_philosophy profile (even for "For Dummies" style guide headings)
            prof = analyze_book_profile(src_epub)
            self.assertEqual(prof["detected_genre"], "thinking_philosophy")
            self.assertIn("Daily Mail", prof["book_context_card"])
            self.assertIn("Monty Python", prof["book_context_card"])

            # 2. Cultural allusions scanner finds allusions cleanly
            gl = build_glossary(src_epub, domain_bank_path=None, domains="none")
            allusion_terms = {a["term"] for a in gl["cultural_allusions"]}
            self.assertIn("argument clinic", allusion_terms)
            self.assertIn("monty python", allusion_terms)
            self.assertIn("daily mail", allusion_terms)
            self.assertIn("humpty dumpty", allusion_terms)
            self.assertIn("red herring", allusion_terms)
            self.assertIn("begging the question", allusion_terms)
            self.assertIn("special pleading", allusion_terms)
            self.assertIn("wishful thinking", allusion_terms)
            self.assertIn("koan", allusion_terms)
            self.assertIn("one hand clapping", allusion_terms)

            # 3. Audit flags untranslated English headings as P0_CRITICAL and philosophical calque traps
            aud = audit_epub_exceptions(vi_epub, source_path=src_epub, mode="only")
            p0_codes = {e["code"] for e in aud["exceptions"] if e["severity"] == "P0_CRITICAL"}
            self.assertIn("untranslated_english_heading", p0_codes)
            self.assertIn("untranslated_english_leak", p0_codes)
            self.assertGreaterEqual(aud["summary"]["style_health"]["opaque_calque_hits"], 3)

            # 4. Extract flags cultural_subtext_or_wordplay and auto-sets allow_retranslate on English leaks
            pe.extract_tickets(vi_epub, tk_path, source_path=src_epub, focused_readability=True)
            with open(tk_path, "r", encoding="utf-8") as f:
                tdat = json.load(f)
            by_cur = {it["vi_current"]: it for it in tdat["items"]}

            self.assertIn("Special Pleading", by_cur)
            self.assertIn("untranslated_english_leak", by_cur["Special Pleading"]["reasons"])
            self.assertTrue(by_cur["Special Pleading"].get("allow_retranslate"))

            self.assertIn("Detecting the Whiff of Red Herrings", by_cur)
            self.assertIn("untranslated_english_leak", by_cur["Detecting the Whiff of Red Herrings"]["reasons"])
            self.assertTrue(by_cur["Detecting the Whiff of Red Herrings"].get("allow_retranslate"))

            leak_p = "Sometimes writers hide a premise inside a pun about drinks and beers that trips careless readers every day."
            self.assertIn(leak_p, by_cur)
            self.assertIn("untranslated_english_leak", by_cur[leak_p]["reasons"])
            self.assertTrue(by_cur[leak_p].get("allow_retranslate"))

            mp_p = "Như Aristotle và Socrates từng chỉ ra, hãy chú ý tới vở hài Phòng khám Lập luận của Monty Python."
            self.assertIn(mp_p, by_cur)
            self.assertIn("cultural_subtext_or_wordplay", by_cur[mp_p]["reasons"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestPatchEpub)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
