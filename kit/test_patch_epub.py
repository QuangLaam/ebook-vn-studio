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


def _make_minimal_epub(path: str, chapters: dict[str, str], lang: str = "vi", toc_items: list[tuple[str, str]] | None = None) -> None:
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
    <dc:title>Test Book</dc:title>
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


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestPatchEpub)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
