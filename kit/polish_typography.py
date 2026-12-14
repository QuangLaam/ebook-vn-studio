"""Sanitize EPUB HTML and apply Design 101 editorial Vietnamese typography (hierarchy, proximity, rhythm, micro-typography, theme safety)."""

import argparse
import copy
import json
import os
import re
import shutil
import sys
import unicodedata
import zipfile
from xml.sax.saxutils import escape
from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.code_guard import is_code_element
from kit.security import XHTML_NS, localname, parse_xml_safe, sanitize_xhtml_tree, validate_zip_members
from kit.vi_linguistics import DEFAULT_TONE_STYLE, inspect_epub_embedded_fonts, normalize_tone_style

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

EDITORIAL_MARKER_V2 = "/* Editorial Design 101 - ebook-vn-studio v2 */"
EDITORIAL_END_MARKER_V2 = "/* End Editorial Design 101 */"
EDITORIAL_MARKER_V1 = "/* Editorial Vietnamese Ebook Typography */"

HARDCODED_FG_BLACK = frozenset({"#000", "#000000", "#111", "#111111", "#222", "#222222", "black", "rgb(0,0,0)", "rgb(0, 0, 0)"})
HARDCODED_BG_WHITE = frozenset({"#fff", "#ffffff", "white", "rgb(255,255,255)", "rgb(255, 255, 255)"})
COLOR_CLEAN_TAGS = frozenset({"body", "div", "p", "span", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th"})
SKIP_MICRO_TAGS = frozenset({"script", "style", "pre", "code", "samp", "kbd", "var", "tt", "svg"})


def detect_book_profile(html_trees: list) -> str:
    """Detect whether an EPUB reads as fiction or nonfiction from dialogue, lists, and tables."""
    total_paras = 0
    dialogue_paras = 0
    list_items = 0
    tables = 0

    for root in html_trees:
        body = root.find("./x:body", namespaces=NS)
        if body is None:
            continue
        for el in body.iter():
            if not isinstance(el.tag, str):
                continue
            tag = localname(el).lower()
            if tag == "table":
                tables += 1
            elif tag == "li":
                list_items += 1
            elif tag == "p":
                txt = "".join(el.itertext()).strip()
                if not txt:
                    continue
                total_paras += 1
                cls = el.get("class", "")
                if txt.startswith(("“", '"', "—", "–", "- ")):
                    dialogue_paras += 1
                if "list-" in cls or re.match(r"^(?:[•●○]|\d+\.\s)", txt):
                    list_items += 1

    if (
        total_paras >= 30
        and (dialogue_paras / total_paras) >= 0.18
        and ((list_items + tables * 5) / total_paras) < 0.08
    ):
        return "fiction"
    return "nonfiction"


def build_editorial_css(resolved_profile: str, preserve_publisher_layout: bool = False) -> str:
    """Build Design 101 editorial Vietnamese CSS tuned for Apple Books and E-ink readers."""
    if preserve_publisher_layout:
        return f"""
{EDITORIAL_MARKER_V2}
/* Profile: {resolved_profile} (publisher-structured) */
body, body.calibre {{
  line-height: 1.65;
  widows: 2;
  orphans: 2;
  overflow-wrap: anywhere;
  word-wrap: break-word;
}}
h1, h2, h3, h4, h5, h6, p, li, a {{
  overflow-wrap: anywhere;
  word-wrap: break-word;
}}
[hidden], nav[hidden], nav.guidelist {{
  display: none !important;
}}
h1, h2, h3, h4, h5, h6 {{
  line-height: 1.32;
  text-wrap: balance;
  page-break-after: avoid;
  break-after: avoid;
}}
p.body-para, body p:not([class]) {{
  line-height: 1.65;
  margin: 0 0 0.72em 0;
}}
figure, .figure-block {{
  page-break-inside: avoid;
  break-inside: avoid;
}}
figcaption, figcaption p, p.caption {{
  font-size: 0.86em;
  line-height: 1.45;
  opacity: 0.85;
}}
table {{
  border-collapse: collapse;
  width: 100%;
  margin: 1em 0;
  font-size: 0.92em;
}}
th, td {{
  border: 1px solid rgba(127, 127, 127, 0.28);
  padding: 0.4em 0.55em;
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
}}
nav#toc ol, nav[role="doc-toc"] ol, ol.toc-root, ol.toc-sublist {{
  list-style: none !important;
  margin: 0 !important;
  padding-left: 0 !important;
}}
ol.toc-sublist, nav#toc ol ol {{
  padding-left: 1.15em !important;
  margin-top: 0.18em !important;
}}
nav#toc a, ol.toc-root a {{
  text-decoration: none !important;
  color: inherit !important;
}}
blockquote, blockquote p, th, td, td p, th p, p.callout-box {{
  text-align: left !important;
  hyphens: none !important;
  -webkit-hyphens: none !important;
}}
body p u, body li u, body blockquote u {{
  text-decoration: none !important;
  font-style: italic;
}}
body p:not(.heading_s4a), body li, body blockquote {{
  text-transform: none;
  letter-spacing: normal;
}}
pre {{
  white-space: pre-wrap !important;
  word-break: break-word;
  font-family: monospace;
  font-size: 0.88em;
  line-height: 1.45;
  margin: 0.9em 0;
  padding: 0.65em 0.85em;
  border-left: 3px solid currentColor;
  page-break-inside: avoid;
  break-inside: avoid;
}}
code, samp, kbd, var, tt {{
  font-family: monospace;
  font-size: 0.92em;
}}
{EDITORIAL_END_MARKER_V2}
"""

    if resolved_profile == "fiction":
        rhythm_css = """
p.body-para,
body p:not([class*="toc"]):not([class*="list-"]):not([class*="callout"]):not([class*="heading"]):not([class*="caption"]):not([class*="glossary"]) {
  display: block;
  margin: 0 0 0.16em 0 !important;
  text-indent: 1.4em;
  line-height: 1.65;
}
h1 + p, h2 + p, h3 + p, hr + p, blockquote + p, p.subheading + p, p.first-para {
  text-indent: 0 !important;
}"""
    else:
        rhythm_css = """
p.body-para,
body p:not([class*="toc"]):not([class*="list-"]):not([class*="callout"]):not([class*="heading"]):not([class*="caption"]):not([class*="glossary"]) {
  display: block;
  margin: 0 0 0.82em 0 !important;
  text-indent: 0;
  line-height: 1.65;
}"""

    return f"""
{EDITORIAL_MARKER_V2}
/* Profile: {resolved_profile} */
body, body.calibre {{
  line-height: 1.65;
  widows: 2;
  orphans: 2;
  overflow-wrap: anywhere;
  word-wrap: break-word;
}}
h1, h2, h3, h4, h5, h6, p, li, a {{
  overflow-wrap: anywhere;
  word-wrap: break-word;
}}
[hidden], nav[hidden], nav.guidelist {{
  display: none !important;
}}
h1, h1.heading_s4c, h1.heading_s4k, p.heading_s4c {{
  font-size: 1.55em;
  font-weight: 700;
  line-height: 1.26;
  text-wrap: balance;
  margin: 1.6em 0 0.65em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}}
h1.heading_s4a {{
  font-size: 0.88em;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  opacity: 0.75;
  margin: 1.8em 0 0.25em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}}
h2 {{
  font-size: 1.28em;
  font-weight: 700;
  line-height: 1.30;
  text-wrap: balance;
  margin: 1.5em 0 0.55em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}}
h3, p.subheading {{
  display: block;
  font-size: 1.12em;
  font-weight: 600;
  line-height: 1.35;
  margin: 1.35em 0 0.45em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}}
h4, h5, h6 {{
  font-size: 1.02em;
  font-weight: 600;
  line-height: 1.40;
  margin: 1.2em 0 0.4em 0 !important;
  page-break-after: avoid;
  break-after: avoid;
}}
blockquote {{
  font-size: 0.95em;
  line-height: 1.60;
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
  margin: 1.1em 1.2em;
  padding: 0.1em 0 0.1em 0.9em;
  border-left: 2px solid currentColor;
  opacity: 0.92;
}}
figcaption, p.caption {{
  font-size: 0.86em !important;
  line-height: 1.45 !important;
  opacity: 0.82;
  margin: 0.35em 0 0.9em 0 !important;
  text-align: center;
}}
{rhythm_css}
ul, ol {{
  margin: 0.85em 0;
  padding-left: 1.45em;
}}
li {{
  margin: 0.28em 0;
  line-height: 1.60;
}}
p.list-bullet {{
  display: block;
  margin: 0.35em 0 !important;
  padding-left: 1.35em;
  text-indent: -0.95em;
  line-height: 1.60;
}}
p.list-subbullet {{
  display: block;
  margin: 0.28em 0 !important;
  padding-left: 2.5em;
  text-indent: -1.0em;
  line-height: 1.58;
}}
figure, .figure-block {{
  page-break-inside: avoid;
  break-inside: avoid;
  margin: 1.1em auto;
  text-align: center;
}}
img {{
  max-width: 100%;
  height: auto;
}}
table {{
  border-collapse: collapse;
  width: 100%;
  margin: 1em 0;
  font-size: 0.92em;
}}
th, td {{
  border: 1px solid rgba(127, 127, 127, 0.28);
  padding: 0.4em 0.55em;
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
}}
p.callout-box {{
  display: block;
  margin: 1.15em 0 !important;
  padding: 0.7em 0.95em;
  border-left: 3px solid currentColor;
  background-color: rgba(127, 127, 127, 0.08);
  border-radius: 4px;
  line-height: 1.62;
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
}}
p.glossary-item {{
  display: block;
  margin: 0.45em 0 !important;
  line-height: 1.60;
}}
nav#toc ol, nav[role="doc-toc"] ol, ol.toc-root, ol.toc-sublist {{
  list-style: none !important;
  margin: 0 !important;
  padding-left: 0 !important;
}}
ol.toc-sublist, nav#toc ol ol {{
  padding-left: 1.15em !important;
  margin-top: 0.18em !important;
}}
nav#toc a, ol.toc-root a {{
  text-decoration: none !important;
  color: inherit !important;
}}
nav ol li.toc-part, li.toc-part {{
  list-style: none !important;
  margin: 1.35em 0 0.35em 0 !important;
  padding-top: 0.55em;
  border-top: 1px solid rgba(127, 127, 127, 0.28);
  font-size: 1.06em;
  font-weight: 700;
  line-height: 1.32;
  page-break-after: avoid;
  break-after: avoid;
}}
nav ol li.toc-chap, li.toc-chap {{
  list-style: none !important;
  margin: 0.68em 0 0.22em 0 !important;
  font-size: 0.98em;
  font-weight: 700;
  line-height: 1.38;
  page-break-after: avoid;
  break-after: avoid;
}}
nav ol li.toc-sec, li.toc-sec, li.toc-head-1 {{
  list-style: none !important;
  margin: 0.20em 0 !important;
  font-size: 0.91em;
  font-weight: 400;
  line-height: 1.40;
  opacity: 0.90;
}}
nav ol li.toc-subsec, li.toc-subsec, li.toc-head-2 {{
  list-style: none !important;
  margin: 0.13em 0 !important;
  font-size: 0.85em;
  font-weight: 400;
  line-height: 1.36;
  opacity: 0.74;
}}
blockquote, blockquote p, th, td, td p, th p, p.callout-box {{
  text-align: left !important;
  hyphens: none !important;
  -webkit-hyphens: none !important;
}}
body p u, body li u, body blockquote u {{
  text-decoration: none !important;
  font-style: italic;
}}
body p:not(.heading_s4a), body li, body blockquote {{
  text-transform: none;
  letter-spacing: normal;
}}
pre {{
  white-space: pre-wrap !important;
  word-break: break-word;
  font-family: monospace;
  font-size: 0.88em;
  line-height: 1.45;
  margin: 0.9em 0;
  padding: 0.65em 0.85em;
  border-left: 3px solid currentColor;
  page-break-inside: avoid;
  break-inside: avoid;
}}
code, samp, kbd, var, tt {{
  font-family: monospace;
  font-size: 0.92em;
}}
{EDITORIAL_END_MARKER_V2}
"""


def _is_bilingual_document(body) -> bool:
    has_vi = False
    has_other = False
    for p in body.iter(f"{{{XHTML_NS}}}p"):
        txt = "".join(p.itertext()).strip()
        if len(txt) < 20:
            continue
        if p.get("lang") == "vi":
            has_vi = True
        else:
            has_other = True
        if has_vi and has_other:
            return True
    return False


def _has_vi_ancestor(el, body) -> bool:
    cur = el
    while cur is not None:
        if cur.get("lang") == "vi":
            return True
        if cur is body:
            break
        cur = cur.getparent()
    return False


def _polish_vi_text_segment(s: str, tone_style: str = DEFAULT_TONE_STYLE) -> tuple[str, int, int, int]:
    """Normalize to NFC, unify oa/oe/uy tone placement, fix punctuation spaces, and bind nbsp."""
    orig = s
    norm = unicodedata.normalize("NFC", s)
    if tone_style in ("old", "new"):
        norm_toned, tones_fixed = normalize_tone_style(norm, style=tone_style)
    else:
        norm_toned, tones_fixed = norm, 0
    after_punct = re.sub(r"(?<=[\wÀ-ỹ”\)])[ \t]+([,;?!])", r"\1", norm_toned)
    after_punct = re.sub(r"([.?!…])[ \t]{2,}", r"\1 ", after_punct)
    after_punct = re.sub(
        r"(?<![-/])\b((?:1[89]|20)\d{2})-((?:1[89]|20)\d{2})\b(?![-/])",
        "\\1\u2013\\2",
        after_punct,
    )
    punct_fixed = 1 if after_punct != norm_toned else 0

    after_label_nbsp = re.sub(
        r"\b(Chương|Phần|Mục|Hình|Bảng|Phụ lục|Bước|Tập|Quyển)[ \t]+(\d+|[IVXLCDM]+)\b",
        "\\1\u00A0\\2",
        after_punct,
    )
    after_unit_nbsp = re.sub(
        r"(?<=\d)[ \t]+(%|(?:km|cm|mm|kg|mg|USD|VNĐ|đồng|trang|tuổi)\b)",
        "\u00A0\\1",
        after_label_nbsp,
    )
    nbsp_bound = 1 if after_unit_nbsp != after_punct else 0
    if after_unit_nbsp == orig:
        return orig, 0, 0, 0
    return after_unit_nbsp, punct_fixed, nbsp_bound, tones_fixed


def polish_vi_microtypography(
    root,
    is_bilingual: bool | None = None,
    tone_style: str = DEFAULT_TONE_STYLE,
) -> dict:
    """Normalize Vietnamese text nodes to NFC, unify tone placement, clean punctuation, and bind nbsp."""
    stats = {"nfc_normalized": 0, "tones_normalized": 0, "punct_spaces_fixed": 0, "nbsp_bound": 0}
    body = root.find("./x:body", namespaces=NS)
    if body is None:
        return stats

    if is_bilingual is None:
        is_bilingual = _is_bilingual_document(body)

    def should_skip(el) -> bool:
        if is_code_element(el):
            return True
        cur = el
        while cur is not None:
            if isinstance(cur.tag, str) and localname(cur).lower() in SKIP_MICRO_TAGS:
                return True
            if cur is body:
                break
            cur = cur.getparent()
        return False

    for el in body.iter():
        if not isinstance(el.tag, str) or should_skip(el):
            continue
        el_allowed = (not is_bilingual) or _has_vi_ancestor(el, body)
        if el.text and el_allowed:
            was_nfc = unicodedata.is_normalized("NFC", el.text)
            new_t, pf, nb, tf = _polish_vi_text_segment(el.text, tone_style=tone_style)
            if new_t != el.text:
                el.text = new_t
                if not was_nfc:
                    stats["nfc_normalized"] += 1
                stats["tones_normalized"] += tf
                stats["punct_spaces_fixed"] += pf
                stats["nbsp_bound"] += nb

        parent = el.getparent()
        tail_allowed = (parent is not None) and ((not is_bilingual) or _has_vi_ancestor(parent, body))
        if el.tail and tail_allowed and not should_skip(parent):
            was_nfc = unicodedata.is_normalized("NFC", el.tail)
            new_tail, pf, nb, tf = _polish_vi_text_segment(el.tail, tone_style=tone_style)
            if new_tail != el.tail:
                el.tail = new_tail
                if not was_nfc:
                    stats["nfc_normalized"] += 1
                stats["tones_normalized"] += tf
                stats["punct_spaces_fixed"] += pf
                stats["nbsp_bound"] += nb

    return stats


def clean_hardcoded_theme_colors(root) -> int:
    """Strip inline pure black text colors and pure white backgrounds that break Dark/Sepia modes."""
    cleaned = 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag_l = localname(el).lower()
        if tag_l not in COLOR_CLEAN_TAGS:
            continue
        style = el.get("style")
        if not style:
            continue
        is_prose_trap_target = (
            tag_l in ("p", "li", "blockquote")
            and "heading_s4a" not in (el.get("class") or "")
        )
        kept = []
        changed = False
        for decl in style.split(";"):
            part = decl.strip()
            if not part or ":" not in part:
                continue
            prop, val = part.split(":", 1)
            p_l = prop.strip().lower()
            v_l = re.sub(r"\s*!important\s*$", "", val.strip().lower())
            if p_l == "color" and v_l in HARDCODED_FG_BLACK:
                changed = True
                continue
            if p_l in ("background", "background-color") and v_l in HARDCODED_BG_WHITE:
                changed = True
                continue
            if is_prose_trap_target:
                if p_l == "text-transform" and v_l == "uppercase":
                    changed = True
                    continue
                if p_l == "letter-spacing" and v_l.startswith("-"):
                    changed = True
                    continue
                if p_l in ("transform", "-webkit-transform") and "skewx(" in v_l:
                    changed = True
                    continue
            kept.append(part)
        if changed:
            cleaned += 1
            if kept:
                el.set("style", "; ".join(kept) + ";")
            else:
                del el.attrib["style"]
    return cleaned


def clean_css_hardcoded_colors(css_text: str) -> tuple[str, int]:
    """Strip hardcoded pure black/white CSS declarations outside the injected Design 101 block."""
    # Preserve existing non-editorial publisher rules minus explicit #000/#fff traps
    out = re.sub(
        r"(?i)\bcolor\s*:\s*(?:#000000|#000|#111111|#111|#222222|#222|black|rgb\(\s*0\s*,\s*0\s*,\s*0\s*\))(?:\s*!important)?\s*;?",
        "",
        css_text,
    )
    out2 = re.sub(
        r"(?i)\bbackground(?:-color)?\s*:\s*(?:#ffffff|#fff|white|rgb\(\s*255\s*,\s*255\s*,\s*255\s*\))(?:\s*!important)?\s*;?",
        "",
        out,
    )
    out3 = re.sub(
        r"(?i)(?:-webkit-)?transform\s*:\s*[^;{}]*skewX\([^)]*\)[^;{}]*;?",
        "",
        out2,
    )
    out4 = re.sub(
        r"(?i)\bletter-spacing\s*:\s*-\d+(?:\.\d+)?(?:px|em|rem|pt)(?:\s*!important)?\s*;?",
        "",
        out3,
    )
    return out4, (1 if out4 != css_text else 0)


def strip_old_editorial_css(css_text: str) -> str:
    """Remove previously injected v1 or v2 editorial CSS blocks so updates remain idempotent."""
    if EDITORIAL_MARKER_V2 in css_text and EDITORIAL_END_MARKER_V2 in css_text:
        pattern = re.escape(EDITORIAL_MARKER_V2) + r".*?" + re.escape(EDITORIAL_END_MARKER_V2) + r"\s*"
        return re.sub(pattern, "", css_text, flags=re.DOTALL).rstrip()
    if EDITORIAL_MARKER_V1 in css_text:
        idx = css_text.find(EDITORIAL_MARKER_V1)
        return css_text[:idx].rstrip()
    return css_text.rstrip()


def strip_incomplete_font_faces(css_text: str, bad_basenames: set[str]) -> tuple[str, int]:
    """Remove @font-face blocks referencing embedded fonts missing Vietnamese glyphs."""
    if not bad_basenames:
        return css_text, 0
    bad_low = [b.lower() for b in bad_basenames if b]
    stripped = 0

    def _repl(match: re.Match) -> str:
        nonlocal stripped
        block = match.group(0)
        b_low = block.lower()
        if any(bn in b_low for bn in bad_low):
            stripped += 1
            return ""
        return block

    out = re.sub(r"@font-face\s*\{[^}]*\}", _repl, css_text, flags=re.IGNORECASE | re.DOTALL)
    return out, stripped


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
        if "toc-item" in cls or is_code_element(p):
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


def heal_chopped_list_splits(body) -> int:
    """Rejoin false mid-word [a-f]. and date-number splits created by legacy inline-list regexes."""
    healed = 0
    date_nouns = r"(?:ngày|tháng|năm|thứ|số|hạng|mức|lần|vòng|quý|tầng)$"
    children = list(body)
    i = 0
    while i + 1 < len(children):
        p0, p1 = children[i], children[i + 1]
        if not (isinstance(p0.tag, str) and isinstance(p1.tag, str)) or localname(p0) != "p" or localname(p1) != "p":
            i += 1
            continue
        if p0.get("lang") != p1.get("lang"):
            i += 1
            continue
        t0 = "".join(p0.itertext()).rstrip()
        t1 = "".join(p1.itertext()).lstrip()
        c1 = p1.get("class", "")

        join_mode = None
        if (
            t0
            and re.search(rf"[{LOWER_VI}{UPPER_VI}]$", t0)
            and "list-subbullet" in c1
            and re.match(r"^[a-f]\.\s+\S", t1)
        ):
            join_mode = ""
        elif (
            t0
            and re.search(date_nouns, t0, flags=re.IGNORECASE)
            and "list-bullet" in c1
            and re.match(r"^\d{1,2}\.\s+\S", t1)
        ):
            join_mode = " "

        if join_mode is not None:
            pid = p1.get("id")
            if pid:
                sp = etree.SubElement(p0, f"{{{XHTML_NS}}}span")
                sp.set("id", pid)
                prev = sp.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or "").rstrip() + join_mode
                else:
                    p0.text = (p0.text or "").rstrip() + join_mode
                sp.tail = (p1.text or "").lstrip()
            else:
                if len(p0) > 0:
                    p0[-1].tail = (p0[-1].tail or "").rstrip() + join_mode + (p1.text or "").lstrip()
                else:
                    p0.text = (p0.text or "").rstrip() + join_mode + (p1.text or "").lstrip()
            for ch in list(p1):
                p0.append(ch)
            body.remove(p1)
            children = list(body)
            healed += 1
            continue
        i += 1
    return healed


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
            or "subheading" in p0.get("class", "")
            or "subheading" in p1.get("class", "")
            or "toc-" in p0.get("class", "")
            or "toc-" in p1.get("class", "")
            or "list-" in p1.get("class", "")
            or p0.get("lang") != p1.get("lang")
            or any(isinstance(c.tag, str) and localname(c) == "img" for c in p0.iter())
            or any(isinstance(c.tag, str) and localname(c) == "img" for c in p1.iter())
            or is_code_element(p0)
            or is_code_element(p1)
        ):
            i += 1
            continue

        t0 = "".join(p0.itertext()).strip()
        t1 = "".join(p1.itertext()).strip()
        ends_open = bool(t0 and not re.search(r'[.?!:…,"”’\)]$|^\d+$|\d+$', t0))
        cont_lower = bool(t1 and re.match(rf"^[{LOWER_VI}]", t1) and not re.match(r"^[a-f]\.\s", t1))
        cont_proper_pdf_break = bool(
            len(t0) >= 80
            and re.search(rf"[{LOWER_VI}]$", t0)
            and t1
            and re.match(rf"^[{UPPER_VI}“\"\(]", t1)
            and not re.match(r"^(?:[●○•\-]|(?:\d{1,2}|[a-f])\.\s|(?:Chương|Phần|Mục|Hình|Bảng|Bài tập nhanh|Suy ngẫm|Mẹo chuyên nghiệp|Lưu ý)\b)", t1)
        )
        if ends_open and (cont_lower or cont_proper_pdf_break):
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
        if is_code_element(p):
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
        # Only split inline numbered or lettered lists after sentence/clause boundaries + whitespace
        frag = sub_outside_tags(
            frag,
            rf"(?<=[.?!:;”\)])\s+(?=(?:\d{{1,2}}\.\s+[{UPPER_VI}“\"]|[a-f]\.\s+[{UPPER_VI}]))",
            "<br/>",
        )
        frag = sub_outside_tags(
            frag,
            rf"(?<!ngày)(?<!tháng)(?<!năm)(?<!thứ)(?<!số)(?<!lần)(?<=[{LOWER_VI}\"”\)])\s+(?=\d{{1,2}}\.\s+[{UPPER_VI}“\"])",
            "<br/>",
        )
        frag = sub_outside_tags(frag, rf"(?<=[{UPPER_VI}]{{3}})\s+(?=\d{{1,2}}\.\s+[{UPPER_VI}])", "<br/>")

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
        if is_code_element(el):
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


def _is_structured_retail_epub(html_trees: list) -> bool:
    """Detect structured retail EPUBs that already have semantic headings, asides, and figures."""
    aside_fig = 0
    subheads = 0
    for root in html_trees:
        body = root.find("./x:body", namespaces=NS)
        if body is None:
            continue
        for el in body.iter():
            if not isinstance(el.tag, str):
                continue
            tag = localname(el).lower()
            if tag in ("aside", "figure"):
                aside_fig += 1
            elif tag in ("h2", "h3"):
                subheads += 1
    return aside_fig >= 5 and subheads >= 10


def _outer_body_lists(root) -> list:
    """Extract outermost <ul> and <ol> elements outside <nav> in document order."""
    out = []

    def walk(el):
        if not isinstance(el.tag, str):
            return
        ln = localname(el).lower()
        if ln == "nav":
            return
        if ln in ("ul", "ol"):
            out.append(el)
            return
        for ch in el:
            walk(ch)

    body = root.find("./x:body", namespaces=NS)
    if body is not None:
        walk(body)
    return out


def _tokenize_list_units(t_el) -> list[dict]:
    """Tokenize a flattened <ul>/<ol> into word/inline-element units without ever breaking XML tags."""
    units = []
    pending_br = False
    pending_space = False

    def feed_text(raw_str: str):
        nonlocal pending_br, pending_space
        if not raw_str:
            return
        for m in re.finditer(r"(\s+)|(\S+)", raw_str):
            if m.group(1):
                pending_space = True
                continue
            word = m.group(2)
            esc_w = escape(word)
            if (
                not units
                or pending_br
                or pending_space
                or (
                    units[-1]["plain"].endswith((".", "?", "!", ";", ":"))
                    and bool(re.match(rf"^[{UPPER_VI}“\"\(\d]", word))
                )
            ):
                units.append({"html": esc_w, "plain": word, "br_before": pending_br})
            else:
                units[-1]["html"] += esc_w
                units[-1]["plain"] += word
            pending_br = False
            pending_space = False

    feed_text(t_el.text or "")
    for ch in list(t_el):
        if not isinstance(ch.tag, str):
            feed_text(ch.tail or "")
            continue
        ln = localname(ch).lower()
        if ln == "br":
            pending_br = True
            feed_text(ch.tail or "")
            continue
        frag = etree.tostring(ch, encoding="unicode", with_tail=False)
        frag = re.sub(r'\s+xmlns="http://www\.w3\.org/1999/xhtml"', "", frag)
        vis_plain = " ".join("".join(ch.itertext()).split())
        if not units or pending_br or pending_space:
            units.append({"html": frag, "plain": vis_plain or "[img]", "br_before": pending_br})
        else:
            units[-1]["html"] += frag
            if vis_plain:
                units[-1]["plain"] += vis_plain
        pending_br = False
        pending_space = False
        feed_text(ch.tail or "")
    return units


def _compress_units_for_dp(units: list[dict], max_units: int = 180) -> list[dict]:
    """Merge safe mid-phrase lowercase tokens if a giant list exceeds max_units so DP runs in ms."""
    if len(units) <= max_units:
        return units
    merged = [dict(units[0])]
    for u in units[1:]:
        prev_p = merged[-1]["plain"]
        cur_p = u["plain"]
        is_strong_boundary = (
            u["br_before"]
            or bool(re.search(r"[.?!:;”\"’\)]$", prev_p))
            or bool(re.match(rf"^[{UPPER_VI}“\"\(\d]", cur_p))
            or "<" in u["html"]
        )
        if not is_strong_boundary:
            merged[-1]["html"] += " " + u["html"]
            merged[-1]["plain"] += " " + cur_p
        else:
            merged.append(dict(u))
    return merged


def _dp_partition_units(units: list[dict], s_items: list) -> list[tuple[int, int]]:
    """Partition word units into len(s_items) contiguous slices via length + punctuation DP."""
    k_cnt = len(s_items)
    m_cnt = len(units)
    s_lens = [max(1, len(" ".join("".join(li.itertext()).split()))) for li in s_items]
    s_ends_q = [bool("".join(li.itertext()).strip().endswith("?")) for li in s_items]
    s_ends_punct = [bool(re.search(r"[.?!:;”\"’\)]$", "".join(li.itertext()).strip())) for li in s_items]

    total_s = float(max(1, sum(s_lens)))
    target_frac = [ln / total_s for ln in s_lens]

    prefix_chars = [0] * (m_cnt + 1)
    for idx, u in enumerate(units):
        prefix_chars[idx + 1] = prefix_chars[idx] + max(1, len(u["plain"])) + 1
    total_v = float(max(1, prefix_chars[m_cnt]))

    def boundary_cost(split_pos: int, prev_item_idx: int) -> float:
        prev_u = units[split_pos - 1]["plain"]
        next_u = units[split_pos]["plain"]
        next_br = units[split_pos]["br_before"]
        prev_punct = bool(re.search(r"[.?!:;”\"]$", prev_u))
        prev_q = prev_u.endswith("?")
        next_upper = bool(re.match(rf"^[{UPPER_VI}“\"\(\d]", next_u))
        next_lower = bool(re.match(rf"^[{LOWER_VI}]", next_u))

        cost = 0.0
        if next_br:
            cost -= 0.45
        if prev_punct and next_upper:
            cost -= 0.35
            if prev_q and s_ends_q[prev_item_idx]:
                cost -= 0.10
        elif (not s_ends_punct[prev_item_idx]) and next_upper:
            cost -= 0.18
        elif next_upper:
            cost -= 0.06
        elif next_lower and not next_br and not prev_punct:
            cost += 0.40
        return cost

    inf = 1e18
    dp = [[inf] * (m_cnt + 1) for _ in range(k_cnt + 1)]
    back = [[-1] * (m_cnt + 1) for _ in range(k_cnt + 1)]

    # Base case: first list item (item 0) from 0..j
    for j in range(1, m_cnt - k_cnt + 2):
        dp[1][j] = abs((prefix_chars[j] / total_v) - target_frac[0]) * 2.0
        back[1][j] = 0

    for k in range(2, k_cnt + 1):
        min_j = k
        max_j = m_cnt - (k_cnt - k)
        tf = target_frac[k - 1]
        for j in range(min_j, max_j + 1):
            best_val = inf
            best_i = -1
            for i in range(k - 1, j):
                prev_val = dp[k - 1][i]
                if prev_val >= inf:
                    continue
                vi_frac = (prefix_chars[j] - prefix_chars[i]) / total_v
                c = prev_val + abs(vi_frac - tf) * 2.0 + boundary_cost(i, k - 2)
                if c < best_val:
                    best_val = c
                    best_i = i
            dp[k][j] = best_val
            back[k][j] = best_i

    bounds = []
    cur_j = m_cnt
    for k in range(k_cnt, 0, -1):
        prev_i = back[k][cur_j]
        bounds.append((prev_i, cur_j))
        cur_j = prev_i
    bounds.reverse()
    return bounds


def restore_flattened_lists(parsed_html: dict, source_epub_path: str | None) -> dict:
    """Restore flattened <ul>/<ol> elements back into structured <li> items aligned with source EPUB."""
    stats = {"lists_restored": 0, "li_items_restored": 0}
    if not source_epub_path or not os.path.exists(source_epub_path) or not source_epub_path.lower().endswith(".epub"):
        return stats

    t_names = sorted(parsed_html.keys())
    with zipfile.ZipFile(source_epub_path, "r") as zsrc:
        validate_zip_members(zsrc)
        s_names = sorted(n for n in zsrc.namelist() if n.endswith((".xhtml", ".html", ".htm")))

        for s_file in s_names:
            if s_file.endswith("toc.xhtml"):
                continue
            base, _ = os.path.splitext(s_file)
            t_matches = [n for n in t_names if n == s_file or n.startswith(base + "_split_")]
            if not t_matches:
                continue

            s_root = parse_xml_safe(zsrc.read(s_file))
            s_lists = _outer_body_lists(s_root)
            t_lists = []
            for tm in t_matches:
                t_lists.extend(_outer_body_lists(parsed_html[tm]))

            if len(s_lists) != len(t_lists):
                continue

            for s_el, t_el in zip(s_lists, t_lists):
                existing_lis = [c for c in t_el if isinstance(c.tag, str) and localname(c).lower() == "li"]
                if existing_lis:
                    continue
                if not "".join(t_el.itertext()).strip():
                    continue
                s_items = [c for c in s_el if isinstance(c.tag, str) and localname(c).lower() == "li"]
                if not s_items:
                    continue

                units = _tokenize_list_units(t_el)
                k_cnt = len(s_items)
                if k_cnt == 1 or len(units) == 0:
                    slices = [" ".join(u["html"] for u in units)]
                elif len(units) < k_cnt:
                    slices = [u["html"] for u in units]
                else:
                    dp_units = _compress_units_for_dp(units)
                    if len(dp_units) < k_cnt:
                        dp_units = units
                    bounds = _dp_partition_units(dp_units, s_items)
                    slices = [" ".join(u["html"] for u in dp_units[a:b]) for a, b in bounds]

                li_nodes = []
                for idx, frag in enumerate(slices):
                    li_el = parse_xml_safe(f'<li xmlns="{XHTML_NS}" dir="auto" lang="vi">{frag}</li>'.encode("utf-8"))
                    src_cls = s_items[idx].get("class") if idx < len(s_items) else None
                    if src_cls:
                        li_el.set("class", src_cls)
                    li_nodes.append(li_el)

                t_el.text = None
                for old_c in list(t_el):
                    t_el.remove(old_c)
                for li_el in li_nodes:
                    t_el.append(li_el)

                stats["lists_restored"] += 1
                stats["li_items_restored"] += len(li_nodes)

    return stats


def polish_epub(
    epub_path: str,
    css_only: bool = False,
    profile: str = "auto",
    source_path: str | None = None,
    tone_style: str = DEFAULT_TONE_STYLE,
) -> dict:
    tmp_path = epub_path + ".polish.tmp"
    summary = {
        "epub": epub_path,
        "css_only": css_only,
        "tone_style": tone_style,
        "requested_profile": profile,
        "resolved_profile": profile,
        "retail_structured": False,
        "sanitized": {"dangerous_tags_removed": 0, "event_attrs_removed": 0, "dangerous_uris_removed": 0, "remote_trackers_removed": 0},
        "dropcaps_healed": 0,
        "mid_br_fixed": 0,
        "split_paragraphs_merged": 0,
        "lists_split": 0,
        "lists_restored": 0,
        "li_items_restored": 0,
        "subheadings": 0,
        "callouts": 0,
        "micro_typography": {"nfc_normalized": 0, "tones_normalized": 0, "punct_spaces_fixed": 0, "nbsp_bound": 0},
        "inline_colors_cleaned": 0,
        "css_colors_cleaned": 0,
        "incomplete_font_faces_stripped": 0,
    }

    with zipfile.ZipFile(epub_path, "r") as zin:
        validate_zip_members(zin)
        namelist = zin.namelist()
        html_names = sorted([n for n in namelist if n.endswith((".xhtml", ".html", ".htm"))])
        parsed_html = {}

        for name in html_names:
            root = parse_xml_safe(zin.read(name))
            parsed_html[name] = root

        resolved_profile = detect_book_profile(list(parsed_html.values())) if profile == "auto" else profile
        summary["resolved_profile"] = resolved_profile

        retail_structured = _is_structured_retail_epub(list(parsed_html.values()))
        summary["retail_structured"] = retail_structured
        skip_pdf_reflow = css_only or retail_structured
        editorial_css = build_editorial_css(resolved_profile, preserve_publisher_layout=skip_pdf_reflow)

        if source_path:
            restored = restore_flattened_lists(parsed_html, source_path)
            summary["lists_restored"] = restored["lists_restored"]
            summary["li_items_restored"] = restored["li_items_restored"]

        css_names = sorted([n for n in namelist if n.endswith(".css")])
        non_page_css = [n for n in css_names if not n.endswith("page_styles.css")]
        main_css_target = next((n for n in non_page_css if n.endswith("stylesheet.css")), non_page_css[0] if non_page_css else None)
        font_report = inspect_epub_embedded_fonts(zin)
        bad_font_basenames = {os.path.basename(f["file"]) for f in font_report["incomplete_fonts"]}

        updated = {}
        for name in html_names:
            root = parsed_html[name]
            san = sanitize_xhtml_tree(root)
            for k, v in san.items():
                summary["sanitized"][k] += v

            summary["inline_colors_cleaned"] += clean_hardcoded_theme_colors(root)
            body = root.find("./x:body", namespaces=NS)

            if not skip_pdf_reflow and body is not None:
                is_last_content = (name == html_names[-1])
                summary["dropcaps_healed"] += heal_dropcaps(body)
                summary["dropcaps_healed"] += heal_chopped_list_splits(body)
                summary["mid_br_fixed"] += fix_mid_br(body, is_last_content)
                summary["split_paragraphs_merged"] += merge_split_paragraphs(body)
                summary["lists_split"] += split_lists_and_glossary(body, is_last_content)
                sc = style_subheadings_and_callouts(body, is_last_content)
                summary["subheadings"] += sc["subheadings"]
                summary["callouts"] += sc["callouts"]

            micro = polish_vi_microtypography(root, tone_style=tone_style)
            for k, v in micro.items():
                summary["micro_typography"][k] += v

            updated[name] = etree.tostring(root, encoding="utf-8", xml_declaration=True)

        for name in css_names:
            if name.endswith("page_styles.css"):
                updated[name] = PAGE_CSS.encode("utf-8")
            else:
                raw_css = zin.read(name).decode("utf-8", errors="ignore")
                base_css = strip_old_editorial_css(raw_css)
                cleaned_css, c_changed = clean_css_hardcoded_colors(base_css)
                summary["css_colors_cleaned"] += c_changed
                cleaned_css, ff_stripped = strip_incomplete_font_faces(cleaned_css, bad_font_basenames)
                summary["incomplete_font_faces_stripped"] += ff_stripped
                if name == main_css_target:
                    cleaned_css = cleaned_css.rstrip() + "\n" + editorial_css
                updated[name] = cleaned_css.encode("utf-8")

        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename in updated:
                    zout.writestr(item, updated[item.filename])
                else:
                    zout.writestr(item, zin.read(item.filename))

    shutil.move(tmp_path, epub_path)
    return summary


def main():
    parser = argparse.ArgumentParser(description="Sanitize and polish Vietnamese EPUB typography with Design 101 laws.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--css-only", action="store_true", help="Sanitize HTML & apply Design 101 CSS/micro-typography without reflowing paragraphs.")
    parser.add_argument("--profile", choices=("auto", "nonfiction", "fiction"), default="auto", help="Editorial rhythm profile.")
    parser.add_argument("--source", default=None, help="Optional original EPUB to restore flattened <ul>/<ol> items.")
    parser.add_argument(
        "--tone-style",
        choices=("old", "new", "keep"),
        default=DEFAULT_TONE_STYLE,
        help="Vietnamese oa/oe/uy tone placement style (default: old).",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON summary.")
    args = parser.parse_args()

    res = polish_epub(
        args.epub_path,
        css_only=args.css_only,
        profile=args.profile,
        source_path=args.source,
        tone_style=args.tone_style,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("POLISHED_OK:", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
