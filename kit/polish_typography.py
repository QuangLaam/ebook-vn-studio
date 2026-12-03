"""Sanitize EPUB HTML and apply editorial Vietnamese typography (margins, lists, drop-caps, subheadings)."""

import argparse
import copy
import json
import os
import re
import shutil
import sys
import zipfile
from xml.sax.saxutils import escape
from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.security import XHTML_NS, localname, parse_xml_safe, sanitize_xhtml_tree, validate_zip_members

NS = {"x": XHTML_NS}

LOWER_VI = "a-zàáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ"
UPPER_VI = "A-ZÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬĐÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ"

PAGE_CSS = """@page {
  margin-top: 20pt;
  margin-bottom: 18pt;
  margin-left: 16pt;
  margin-right: 16pt;
}
"""

EDITORIAL_CSS = """
/* Editorial Vietnamese Ebook Typography */
body.calibre, body {
  line-height: 1.65;
  margin: 0 0.4em;
  widows: 2;
  orphans: 2;
}
p.body-para, p.class_s, p.class_s1, p.calibre2, p.calibre1, p.calibre14 {
  display: block;
  margin: 0 0 0.85em 0 !important;
  line-height: 1.65;
  text-indent: 0;
}
h1.heading_s4a {
  font-size: 0.9em;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  opacity: 0.72;
  margin: 1.8em 0 0.25em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}
h1.heading_s4c, h1.heading_s4k, p.heading_s4c {
  font-size: 1.45em;
  font-weight: 700;
  line-height: 1.3;
  margin: 0.2em 0 0.9em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}
p.subheading {
  display: block;
  font-size: 1.15em;
  font-weight: 700;
  line-height: 1.35;
  margin: 1.45em 0 0.5em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}
p.list-bullet {
  display: block;
  margin: 0.35em 0 !important;
  padding-left: 1.35em;
  text-indent: -0.95em;
  line-height: 1.6;
}
p.list-subbullet {
  display: block;
  margin: 0.28em 0 !important;
  padding-left: 2.5em;
  text-indent: -1.0em;
  line-height: 1.58;
}
p.callout-box {
  display: block;
  margin: 1.15em 0 !important;
  padding: 0.7em 0.95em;
  border-left: 3px solid currentColor;
  background-color: rgba(127, 127, 127, 0.08);
  border-radius: 4px;
  line-height: 1.62;
}
p.glossary-item {
  display: block;
  margin: 0.45em 0 !important;
  line-height: 1.6;
}
"""


def inner_xml(el) -> str:
    parts = [escape(el.text or "")]
    for ch in el:
        s = etree.tostring(ch, encoding="unicode")
        s = re.sub(r'\s+xmlns="http://www\.w3\.org/1999/xhtml"', "", s)
        parts.append(s)
    return "".join(parts)


def sub_outside_tags(html_frag: str, pattern: str, repl: str) -> str:
    tokens = re.split(r"(<[^>]+>)", html_frag)
    for idx in range(0, len(tokens), 2):
        tokens[idx] = re.sub(pattern, repl, tokens[idx])
    return "".join(tokens)


def heal_dropcaps(body) -> int:
    healed = 0
    children = list(body)
    i = 0
    while i + 1 < len(children):
        p0, p1 = children[i], children[i + 1]
        if isinstance(p0.tag, str) and isinstance(p1.tag, str) and localname(p0) == "p" and localname(p1) == "p":
            t0 = "".join(p0.itertext()).strip()
            t1 = "".join(p1.itertext()).strip()
            if (
                len(t0) == 1
                and re.match(rf"^[{UPPER_VI}]$", t0)
                and p0.get("lang") == p1.get("lang")
                and re.match(rf"^[{LOWER_VI}]", t1)
            ):
                imgs0 = [c for c in p0 if isinstance(c.tag, str) and localname(c) == "img"]
                if imgs0:
                    orig_text = p1.text or ""
                    p1.text = None
                    for idx, im in enumerate(imgs0):
                        im_copy = copy.deepcopy(im)
                        if idx == len(imgs0) - 1:
                            im_copy.tail = t0 + orig_text
                        p1.insert(idx, im_copy)
                else:
                    p1.text = t0 + (p1.text or "")
                body.remove(p0)
                children = list(body)
                healed += 1
                continue
        i += 1

    for el in body.iter(f"{{{XHTML_NS}}}p"):
        if el.text and re.match(rf"^[{UPPER_VI}]\s*$", el.text) and len(el) > 0 and isinstance(el[0].tag, str) and localname(el[0]) == "br":
            br = el[0]
            el.text = el.text.strip() + (br.tail or "")
            el.remove(br)
            healed += 1
    return healed


def fix_mid_br(body, is_glossary_page: bool = False) -> int:
    fixed = 0
    in_glossary = False
    for p in list(body.iter(f"{{{XHTML_NS}}}p")):
        cls = p.get("class", "")
        if "toc-item" in cls:
            continue
        txt = "".join(p.itertext()).strip()
        if is_glossary_page and "Bảng chữ cái các thuật ngữ" in txt:
            in_glossary = True
        if "©" in txt and len(txt) < 250:
            continue

        for ch in list(p):
            if not isinstance(ch.tag, str) or localname(ch) != "br":
                continue
            tail_l = (ch.tail or "").lstrip()
            if not tail_l:
                continue
            if re.match(r"^(?:[●○•\-]|(?:\d{1,2}|[a-f])\.\s)", tail_l):
                continue
            if is_glossary_page and in_glossary and re.match(rf"^[{UPPER_VI}][^:]{{1,35}}:\s", tail_l):
                continue

            prev = ch.getprevious()
            prev_txt = (prev.tail if prev is not None else p.text) or ""
            is_lower = bool(re.match(rf"^[{LOWER_VI}]", tail_l))
            is_colon_comma = (
                prev_txt.rstrip().endswith((",", ":"))
                and len(tail_l.split()) > 3
                and not re.match(rf"^[{UPPER_VI}][^:]{{1,35}}:\s", tail_l)
            )
            if is_lower or is_colon_comma:
                replacement = " " + tail_l
                if prev is not None:
                    prev.tail = (prev.tail or "").rstrip() + replacement
                else:
                    p.text = (p.text or "").rstrip() + replacement
                p.remove(ch)
                fixed += 1
    return fixed


def merge_split_paragraphs(body) -> int:
    merged = 0
    children = list(body)
    i = 0
    while i + 1 < len(children):
        p0, p1 = children[i], children[i + 1]
        if not (isinstance(p0.tag, str) and isinstance(p1.tag, str)) or localname(p0) != "p" or localname(p1) != "p":
            i += 1
            continue
        if (
            p0.get("id") in ("aWT", "aWU", "aWV", "toc_start")
            or p1.get("id") in ("aWT", "aWU", "aWV", "toc_start")
            or "heading" in p0.get("class", "")
            or "heading" in p1.get("class", "")
            or "toc-" in p0.get("class", "")
            or "toc-" in p1.get("class", "")
            or p0.get("lang") != p1.get("lang")
            or any(isinstance(c.tag, str) and localname(c) == "img" for c in p0.iter())
            or any(isinstance(c.tag, str) and localname(c) == "img" for c in p1.iter())
        ):
            i += 1
            continue

        t0 = "".join(p0.itertext()).strip()
        t1 = "".join(p1.itertext()).strip()
        if (
            t0
            and t1
            and not re.search(r'[.?!:…"”’\)]$|^\d+$|\d+$', t0)
            and re.match(rf"^[{LOWER_VI}]", t1)
            and not re.match(r"^[a-f]\.\s", t1)
        ):
            pid = p1.get("id")
            if pid:
                sp = etree.SubElement(p0, f"{{{XHTML_NS}}}span")
                sp.set("id", pid)
                prev = sp.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or "").rstrip() + " "
                else:
                    p0.text = (p0.text or "").rstrip() + " "
                sp.tail = (p1.text or "").lstrip()
            else:
                if len(p0) > 0:
                    p0[-1].tail = (p0[-1].tail or "").rstrip() + " " + (p1.text or "").lstrip()
                else:
                    p0.text = (p0.text or "").rstrip() + " " + (p1.text or "").lstrip()
            for ch in list(p1):
                p0.append(ch)
            body.remove(p1)
            children = list(body)
            merged += 1
            continue
        i += 1
    return merged


def split_lists_and_glossary(body, is_glossary_page: bool = False) -> int:
    split_count = 0
    in_glossary = False
    for p in list(body):
        if not isinstance(p.tag, str) or localname(p) != "p":
            continue
        cls = p.get("class", "")
        if cls in ("toc-item", "heading_s4c"):
            continue
        if p.get("lang") != "vi":
            continue
        if any(isinstance(c.tag, str) and localname(c) == "img" for c in p.iter()):
            continue
        txt = "".join(p.itertext()).strip()
        if is_glossary_page and "Bảng chữ cái các thuật ngữ" in txt:
            in_glossary = True
        if "©" in txt and len(txt) < 250:
            continue

        frag = inner_xml(p)
        frag = sub_outside_tags(frag, r"\s*([●○])\s*", r"<br/>\1 ")
        frag = re.sub(r"^(?:<br(?:\s+[^>]*)?/?>)+", "", frag)
        frag = sub_outside_tags(
            frag,
            rf"(?<=[{LOWER_VI}\"”\)])\s*(?=(?:\d{{1,2}}\.\s+[{UPPER_VI}“\"]|[a-f]\.\s+[{UPPER_VI}]))",
            "<br/>",
        )
        frag = sub_outside_tags(frag, rf"(?<=[.?!])\s*(?=[a-f]\.\s+[{UPPER_VI}])", "<br/>")
        frag = sub_outside_tags(frag, rf"(?<=[{UPPER_VI}]{{3}})\s*(?=\d{{1,2}}\.\s+[{UPPER_VI}])", "<br/>")

        has_br = bool(re.search(r"<br(?:\s+[^>]*)?/?>", frag))
        starts_list = bool(re.match(r"^(?:[●○]|(?:\d{1,2}|[a-f])\.\s)", txt))
        if not has_br and not starts_list and not (is_glossary_page and in_glossary):
            continue

        segments = [s.strip() for s in re.split(r"<br(?:\s+[^>]*)?/?>", frag) if s.strip()]
        if not segments:
            continue

        first_id = p.get("id")
        new_nodes = []
        for idx, seg in enumerate(segments):
            plain_txt = "".join(parse_xml_safe(f'<p xmlns="{XHTML_NS}">{seg}</p>'.encode("utf-8")).itertext()).strip()
            if not plain_txt:
                continue

            if re.match(r"^(?:○|[a-f]\.\s)", plain_txt):
                new_cls = "list-subbullet"
            elif re.match(r"^(?:●|\d{1,2}\.\s)", plain_txt):
                new_cls = "list-bullet"
            elif is_glossary_page and in_glossary and re.match(rf"^([{UPPER_VI}][^:<]{{0,35}}):\s+(.+)$", plain_txt):
                new_cls = "glossary-item"
                if "<strong>" not in seg and "<b>" not in seg:
                    seg = sub_outside_tags(seg, rf"^([{UPPER_VI}][^:<]{{0,35}}):\s+", r"<strong>\1:</strong> ")
            else:
                new_cls = "body-para"

            new_p = parse_xml_safe(f'<p xmlns="{XHTML_NS}" dir="auto" lang="vi">{seg}</p>'.encode("utf-8"))
            new_p.set("class", new_cls)
            if idx == 0 and first_id:
                new_p.set("id", first_id)
            new_nodes.append(new_p)

        if new_nodes:
            for n_el in reversed(new_nodes):
                p.addnext(n_el)
            body.remove(p)
            split_count += 1
    return split_count


def style_subheadings_and_callouts(body, is_glossary_page: bool = False) -> dict:
    counts = {"subheadings": 0, "callouts": 0}
    in_glossary = False
    for el in list(body):
        if not isinstance(el.tag, str) or localname(el) != "p":
            continue
        cls = el.get("class", "")
        if cls in ("toc-item", "heading_s4c", "list-bullet", "list-subbullet", "glossary-item"):
            continue
        if el.get("lang") != "vi":
            continue
        if any(isinstance(c.tag, str) and localname(c) == "img" for c in el.iter()):
            el.set("class", "body-para")
            continue
        txt = "".join(el.itertext()).strip()
        if is_glossary_page and "Bảng chữ cái các thuật ngữ" in txt:
            in_glossary = True
        if "©" in txt and len(txt) < 250:
            continue

        if txt.startswith(("Bài tập nhanh:", "Suy ngẫm:", "Mẹo chuyên nghiệp:", "Lưu ý:")):
            frag = inner_xml(el)
            if "<strong>" not in frag:
                frag = sub_outside_tags(frag, r"^(Bài tập nhanh:|Suy ngẫm:|Mẹo chuyên nghiệp:|Lưu ý:)\s*", r"<strong>\1</strong> ")
                new_el = parse_xml_safe(f'<p xmlns="{XHTML_NS}" dir="auto" lang="vi">{frag}</p>'.encode("utf-8"))
                if el.get("id"):
                    new_el.set("id", el.get("id"))
                new_el.set("class", "callout-box")
                el.addnext(new_el)
                body.remove(el)
            else:
                el.set("class", "callout-box")
            counts["callouts"] += 1
            continue

        is_question = txt.endswith("?") and len(txt) <= 78 and len(txt.split()) <= 14
        is_short_title = (
            not in_glossary
            and 4 <= len(txt) <= 78
            and len(txt.split()) <= 11
            and "http" not in txt
            and re.match(rf"^[{UPPER_VI}]", txt)
            and not re.search(r'[.!;,\"”’\)]$', txt)
            and (":" not in txt or txt.startswith("Bài học "))
        )
        if is_question or is_short_title:
            el.set("class", "subheading")
            counts["subheadings"] += 1
        elif cls in ("class_s", "class_s1", "calibre2", ""):
            el.set("class", "body-para")
    return counts


def polish_epub(epub_path: str, css_only: bool = False) -> dict:
    tmp_path = epub_path + ".polish.tmp"
    summary = {
        "epub": epub_path,
        "css_only": css_only,
        "sanitized": {"dangerous_tags_removed": 0, "event_attrs_removed": 0, "dangerous_uris_removed": 0, "remote_trackers_removed": 0},
        "dropcaps_healed": 0,
        "mid_br_fixed": 0,
        "split_paragraphs_merged": 0,
        "lists_split": 0,
        "subheadings": 0,
        "callouts": 0,
    }

    with zipfile.ZipFile(epub_path, "r") as zin:
        validate_zip_members(zin)
        updated = {}
        html_names = sorted([n for n in zin.namelist() if n.endswith((".xhtml", ".html", ".htm"))])

        for name in zin.namelist():
            if name in html_names:
                raw_bytes = zin.read(name)
                root = parse_xml_safe(raw_bytes)
                san = sanitize_xhtml_tree(root)
                for k, v in san.items():
                    summary["sanitized"][k] += v

                if not css_only:
                    body = root.find("./x:body", namespaces=NS)
                    if body is not None:
                        is_last_content = (name == html_names[-1])
                        summary["dropcaps_healed"] += heal_dropcaps(body)
                        summary["mid_br_fixed"] += fix_mid_br(body, is_last_content)
                        summary["split_paragraphs_merged"] += merge_split_paragraphs(body)
                        summary["lists_split"] += split_lists_and_glossary(body, is_last_content)
                        sc = style_subheadings_and_callouts(body, is_last_content)
                        summary["subheadings"] += sc["subheadings"]
                        summary["callouts"] += sc["callouts"]

                updated[name] = etree.tostring(root, encoding="utf-8", xml_declaration=True)
            elif name.endswith("page_styles.css"):
                updated[name] = PAGE_CSS.encode("utf-8")
            elif name.endswith("stylesheet.css"):
                css_text = zin.read(name).decode("utf-8", errors="ignore")
                if "Editorial Vietnamese Ebook Typography" not in css_text:
                    css_text = css_text.rstrip() + "\n" + EDITORIAL_CSS
                updated[name] = css_text.encode("utf-8")

        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in updated:
                    zout.writestr(item, updated[item.filename])
                else:
                    zout.writestr(item, zin.read(item.filename))

    shutil.move(tmp_path, epub_path)
    return summary


def main():
    parser = argparse.ArgumentParser(description="Sanitize and polish Vietnamese EPUB typography.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--css-only", action="store_true", help="Sanitize HTML & apply CSS/page margins without reflowing paragraphs.")
    parser.add_argument("--json", action="store_true", help="Output JSON summary.")
    args = parser.parse_args()

    res = polish_epub(args.epub_path, css_only=args.css_only)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("POLISHED_OK:", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
