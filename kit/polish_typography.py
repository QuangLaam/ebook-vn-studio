"""Sanitize EPUB HTML and apply Design 101 editorial Vietnamese typography (hierarchy, proximity, rhythm, micro-typography, theme safety)."""

import argparse
import copy
import io
import json
import os
import posixpath
import re
import shutil
import struct
import sys
import unicodedata
import zipfile
from xml.sax.saxutils import escape
from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.code_guard import is_code_element
from kit.css_foundation import (
    EDITORIAL_END_MARKER_V2,
    EDITORIAL_END_MARKER_V3,
    EDITORIAL_MARKER_V1,
    EDITORIAL_MARKER_V2,
    EDITORIAL_MARKER_V3,
    FOUNDATION_CSS_FILENAME,
    build_foundation_css,
    ensure_foundation_in_opf,
    ensure_xhtml_links_foundation,
    find_opf_path,
    is_crushing_prose_line_height,
    is_dark_neutral_color,
    is_fixed_prose_font_size,
    is_light_neutral_color,
    is_negative_letter_spacing,
    is_overflowing_fixed_width,
    resolve_foundation_css_path,
    sanitize_publisher_css,
)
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

HARDCODED_FG_BLACK = frozenset({"#000", "#000000", "#111", "#111111", "#222", "#222222", "#333", "#333333", "#231f20", "black", "rgb(0,0,0)", "rgb(0, 0, 0)"})
HARDCODED_BG_WHITE = frozenset({"#fff", "#ffffff", "#fefefe", "#fafafa", "#f5f5f5", "white", "rgb(255,255,255)", "rgb(255, 255, 255)"})
COLOR_CLEAN_TAGS = frozenset({"body", "div", "p", "span", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th"})
PROSE_INLINE_TAGS = frozenset({"body", "div", "p", "span", "li", "blockquote"})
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
    """Build Blitz + Readium + Design 101 v3 editorial Vietnamese CSS."""
    return build_foundation_css(resolved_profile, preserve_publisher_layout=preserve_publisher_layout)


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
    """Strip inline dark/light color traps, fixed prose font/line-height locks, and editorial traps."""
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
        cls_str = el.get("class") or ""
        is_prose_trap_target = tag_l in ("p", "li", "blockquote") and "heading_s4a" not in cls_str
        is_prose_slider_target = tag_l in PROSE_INLINE_TAGS and "caption" not in cls_str.lower()
        kept = []
        changed = False
        for decl in style.split(";"):
            part = decl.strip()
            if not part or ":" not in part:
                continue
            prop, val = part.split(":", 1)
            p_l = prop.strip().lower()
            has_imp = bool(re.search(r"!important\s*$", val.strip(), re.IGNORECASE))
            v_l = re.sub(r"\s*!important\s*$", "", val.strip().lower())
            if p_l == "color" and is_dark_neutral_color(v_l):
                changed = True
                continue
            if p_l in ("background", "background-color") and is_light_neutral_color(v_l):
                changed = True
                continue
            if p_l in ("width", "min-width") and is_overflowing_fixed_width(v_l):
                changed = True
                continue
            if is_prose_slider_target:
                if p_l == "line-height" and is_crushing_prose_line_height(v_l, has_important=has_imp):
                    changed = True
                    continue
                if p_l == "font-size" and is_fixed_prose_font_size(v_l, has_important=has_imp):
                    changed = True
                    continue
            if is_prose_trap_target:
                if p_l == "text-transform" and v_l == "uppercase":
                    changed = True
                    continue
                if p_l == "letter-spacing" and is_negative_letter_spacing(v_l):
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
    """Sanitize publisher CSS via CSS AST (Blitz + Readium safety)."""
    cleaned, stats = sanitize_publisher_css(css_text)
    changed_count = (
        stats["colors_cleaned"]
        + stats["traps_cleaned"]
        + stats["line_heights_unlocked"]
        + stats["font_sizes_unlocked"]
        + stats["widths_unlocked"]
    )
    return cleaned


def strip_old_editorial_css(css_text: str) -> str:
    """Remove previously injected v1, v2, or v3 editorial CSS blocks so updates remain idempotent."""
    out = css_text
    for start_m, end_m in (
        (EDITORIAL_MARKER_V3, EDITORIAL_END_MARKER_V3),
        (EDITORIAL_MARKER_V2, EDITORIAL_END_MARKER_V2),
    ):
        if start_m in out and end_m in out:
            pattern = re.escape(start_m) + r".*?" + re.escape(end_m) + r"\s*"
            out = re.sub(pattern, "", out, flags=re.DOTALL)
    if EDITORIAL_MARKER_V1 in out:
        idx = out.find(EDITORIAL_MARKER_V1)
        out = out[:idx]
    return out.rstrip()


def strip_incomplete_font_faces(
    css_text: str,
    bad_basenames: set[str],
    css_path: str = "",
    epub_namelist: set[str] | None = None,
) -> tuple[str, int]:
    """Remove @font-face blocks referencing incomplete Vietnamese fonts or missing/dangling font files."""
    if not bad_basenames and epub_namelist is None:
        return css_text, 0
    bad_low = [b.lower() for b in bad_basenames if b]
    css_dir = posixpath.dirname(css_path) if css_path else ""
    stripped = 0

    def _repl(match: re.Match) -> str:
        nonlocal stripped
        block = match.group(0)
        b_low = block.lower()
        if bad_low and any(bn in b_low for bn in bad_low):
            stripped += 1
            return ""
        if epub_namelist is not None:
            for url_m in re.finditer(r"url\(\s*['\"]?([^)'\"]+)['\"]?\s*\)", block, flags=re.IGNORECASE):
                ref = url_m.group(1).strip().split("#", 1)[0].split("?", 1)[0]
                if not ref or ref.startswith(("data:", "http://", "https://")):
                    continue
                resolved = posixpath.normpath(posixpath.join(css_dir, ref)) if css_dir else posixpath.normpath(ref)
                if resolved not in epub_namelist:
                    stripped += 1
                    return ""
        return block

    out = re.sub(r"@font-face\s*\{[^}]*\}", _repl, css_text, flags=re.IGNORECASE | re.DOTALL)
    return out, stripped


def strip_dangling_css_urls(
    css_text: str,
    css_path: str,
    epub_namelist: set[str],
) -> tuple[str, int]:
    """Remove CSS declarations referencing local url(...) resources missing from the EPUB archive."""
    if not css_text or "url(" not in css_text.lower():
        return css_text, 0
    css_dir = posixpath.dirname(css_path) if css_path else ""
    removed = 0
    decl_re = re.compile(
        r"(?P<decl>[a-zA-Z\-]+\s*:\s*[^;{}]*?url\(\s*['\"]?(?P<ref>[^)'\"]+)['\"]?\s*\)[^;{}]*?;?)",
        flags=re.IGNORECASE,
    )

    def _repl(match: re.Match) -> str:
        nonlocal removed
        ref = match.group("ref").strip().split("#", 1)[0].split("?", 1)[0]
        if not ref or ref.startswith(("data:", "http://", "https://", "#")):
            return match.group("decl")
        resolved = posixpath.normpath(posixpath.join(css_dir, ref)) if css_dir else posixpath.normpath(ref)
        if resolved not in epub_namelist:
            removed += 1
            return ""
        return match.group("decl")

    out = decl_re.sub(_repl, css_text)
    return out, removed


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


FRONTMATTER_NO_REFLOW_RE = re.compile(
    r"(?:^|[/_\-.])(?:cover|title|titlepage|ffirs|fcopy|copyright|colophon|dedic|imprint|toc|nav)(?:[/_\-.]|$)",
    re.IGNORECASE,
)


def _is_frontmatter_file(html_name: str) -> bool:
    """True for cover/title/copyright/imprint/TOC files that must never undergo aggressive PDF reflow."""
    return bool(FRONTMATTER_NO_REFLOW_RE.search(html_name or ""))


def _is_structured_retail_epub(html_trees: list) -> bool:
    """Detect structured retail EPUBs (both EPUB3 semantic tags and EPUB2 publisher class hierarchies)."""
    aside_fig = 0
    subheads = 0
    styled_headings = 0
    distinct_classes: set[str] = set()
    for root in html_trees:
        body = root.find("./x:body", namespaces=NS)
        if body is None:
            continue
        for el in body.iter():
            if not isinstance(el.tag, str):
                continue
            tag = localname(el).lower()
            cls = (el.get("class") or "").strip()
            if cls:
                for tok in cls.split():
                    if not tok.startswith(("calibre", "toc-")):
                        distinct_classes.add(tok.lower())
            if tag in ("aside", "figure"):
                aside_fig += 1
            elif tag in ("h2", "h3"):
                subheads += 1
            elif tag == "p" and cls and any(k in cls.lower() for k in ("heading", "head-", "h1", "h2", "h3")):
                styled_headings += 1
    if aside_fig >= 5 and subheads >= 10:
        return True
    # EPUB 2.0 retail books (Wiley, O'Reilly, InDesign, Penguin) use rich semantic class systems instead of <aside>/<figure>.
    return len(distinct_classes) >= 12 and (subheads + styled_headings) >= 15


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


def demote_false_headings(body, protected_ids: set[str] | None = None) -> int:
    """Demote non-heading lines (quote attributions, lowercase titles/credits, pull-quotes, bare digits)
    mis-tagged as h3..h6 back into refined semantic paragraphs or blockquotes while preserving anchor IDs."""
    protected = protected_ids or set()
    demoted = 0
    for el in list(body.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = localname(el).lower()
        if tag not in ("h3", "h4", "h5", "h6"):
            continue
        eid = el.get("id")
        if eid and eid in protected:
            continue
        txt = " ".join("".join(el.itertext()).split()).strip()
        if not txt:
            continue

        is_attrib = bool(re.match(r"^[-–—]\s*\S", txt)) or (txt.endswith(",") and len(txt) <= 120)
        is_pull_quote = bool(re.match(r'^["“‘\'].*["”’\']$', txt)) and len(txt) >= 24
        is_lower_start = txt[0].islower()
        is_bare_num = bool(re.match(r"^\d{1,2}$", txt))

        if not (is_attrib or is_pull_quote or is_lower_start or is_bare_num):
            continue

        parent = el.getparent()
        if parent is None:
            continue

        if is_pull_quote:
            bq = etree.Element(f"{{{XHTML_NS}}}blockquote")
            bq.set("class", "pull-quote")
            if eid:
                bq.set("id", eid)
            p_el = etree.SubElement(bq, f"{{{XHTML_NS}}}p")
            p_el.text = el.text
            for sub in list(el):
                el.remove(sub)
                p_el.append(sub)
            idx = list(parent).index(el)
            parent.insert(idx, bq)
            parent.remove(el)
            demoted += 1
            continue

        el.tag = f"{{{XHTML_NS}}}p"
        if is_attrib:
            el.set("class", "quote-attrib")
            if el.text and re.match(r"^\s*-\s*\S", el.text):
                el.text = re.sub(r"^\s*-\s*", "— ", el.text, count=1)
        elif is_lower_start:
            prev = el.getprevious()
            prev_cls = (prev.get("class") or "") if (prev is not None and isinstance(prev.tag, str)) else ""
            if "quote-attrib" in prev_cls or len(txt) <= 95:
                el.set("class", "quote-attrib")
            else:
                el.attrib.pop("class", None)
        elif is_bare_num:
            el.set("class", "toc-num")
        demoted += 1

    return demoted


def clean_double_list_bullets(body) -> int:
    """Strip stray decorative bullet/guillemet/OCR checkbox artifacts at the start of <li> items
    (e.g., '• « Danh sách', '. Lập bản đồ', '_ 4 Anh ấy', '_ / Anh ấy', '| - Ai sở hữu', 'CoO st Oo Or ab |co NS . Xây dựng')."""
    # 1. OCR symbol/checkbox bullet clusters followed by whitespace (never strips real numbered lists like '1. ' or '"Word')
    lead_bullet_re = re.compile(
        r"^[ \t]*(?:"
        r"[«»•▪▸■□►✓✔✗➤➢❖◆◇●○‣⁃·]+"
        r"|(?:[A-Za-z]{1,2}[ \t]+)?[_|:\\/]\s*(?:[4/™%&¥#»«\-~iY'\"+]\s*)?"
        r"|[™¢©®¥#;>~@+=&!\]\},(]+"
        r"|['\"\)]\s*(?:[»«™~+]+\s*)?"
        r"|\.{1,3}\s*(?:&\s*)?"
        r"|-[ \t]+"
        r")+(?=[ \t]+)"
    )
    # 2. Inline OCR gibberish prefix containing '|' followed by '. ' or '4 ' or ': ' before real sentence
    ocr_pipe_prefix_re = re.compile(
        r"^[ \t]*(?:[A-Za-z0-9% \t]{2,28}\|[A-Za-z0-9 \t]{1,16}(?:\.|4|:)[ \t]+|[a-z]{1,2}[ \t]+©[ \t]+)"
    )

    def _clean_text(s: str) -> tuple[str, bool]:
        orig = s
        s = ocr_pipe_prefix_re.sub("", s, count=1)
        # Repeat up to 3 times for stacked OCR glyphs like "' » : "
        for _ in range(3):
            m = lead_bullet_re.match(s)
            if not m:
                break
            nxt = s[m.end():].lstrip(" \t")
            if not nxt:
                break
            s = nxt
        return s, (s != orig)

    cleaned = 0
    for li in body.iter(f"{{{XHTML_NS}}}li"):
        if is_code_element(li):
            continue
        if li.text:
            new_t, changed = _clean_text(li.text)
            if changed:
                li.text = new_t
                cleaned += 1
                continue
        if not (li.text or "").strip() and len(li) > 0:
            first = li[0]
            if isinstance(first.tag, str) and localname(first).lower() in ("span", "p", "em", "strong", "b", "i"):
                if first.text:
                    new_t, changed = _clean_text(first.text)
                    if changed:
                        first.text = new_t
                        cleaned += 1
    return cleaned


def _strip_leading_pattern_in_element(el, pat: re.Pattern) -> bool:
    """Strip a regex prefix from the very first non-whitespace text inside an element,
    handling leading empty anchor/span tags (tail) and single inline wrapper tags."""
    if el.text and el.text.strip():
        ls = el.text.lstrip()
        m = pat.match(ls)
        if m:
            lead = len(el.text) - len(ls)
            el.text = el.text[:lead] + ls[m.end():]
            return True
        return False
    for child in el:
        if child.text and child.text.strip():
            ls = child.text.lstrip()
            m = pat.match(ls)
            if m:
                lead = len(child.text) - len(ls)
                child.text = child.text[:lead] + ls[m.end():]
                return True
            return False
        if child.tail and child.tail.strip():
            ls = child.tail.lstrip()
            m = pat.match(ls)
            if m:
                lead = len(child.tail) - len(ls)
                child.tail = child.tail[:lead] + ls[m.end():]
                return True
            return False
    return False


def _replace_leading_rparen_with_dot(el) -> bool:
    """Convert a leading 'N) ' marker at the start of an element into uniform 'N. '."""
    rparen_re = re.compile(r"^(\d+)\)\s+")
    if el.text and el.text.strip():
        ls = el.text.lstrip()
        m = rparen_re.match(ls)
        if m:
            lead = len(el.text) - len(ls)
            el.text = el.text[:lead] + m.group(1) + ". " + ls[m.end():]
            return True
        return False
    for child in el:
        if child.text and child.text.strip():
            ls = child.text.lstrip()
            m = rparen_re.match(ls)
            if m:
                lead = len(child.text) - len(ls)
                child.text = child.text[:lead] + m.group(1) + ". " + ls[m.end():]
                return True
            return False
        if child.tail and child.tail.strip():
            ls = child.tail.lstrip()
            m = rparen_re.match(ls)
            if m:
                lead = len(child.tail) - len(ls)
                child.tail = child.tail[:lead] + m.group(1) + ". " + ls[m.end():]
                return True
            return False
    return False


def normalize_list_structures(body) -> dict[str, int]:
    """Unify mixed list markers deterministically BEFORE or AFTER translation:
    - Convert <ul> with sequential '(1)...(N)' items into clean <ol> (no double '• (1)').
    - Strip redundant sequential '1) '/'1. '/' (1) ' prefixes inside <ol><li> (no '1. 1)').
    - Strip stray leading square/circle symbols ('■', '▪', '•', '●', '◦', '□', ...) inside <li>.
    - Convert consecutive sibling <p> runs (>=2) starting with '▪ '/'■ ' into real <ul><li>.
    - Normalize consecutive sibling <p> runs (>=2) starting with '1) ', '2) '... into '1. ', '2. '.
    """
    stats = {
        "ul_paren_to_ol": 0,
        "ol_manual_num_stripped": 0,
        "li_symbol_stripped": 0,
        "p_square_to_ul_groups": 0,
        "p_square_to_ul_items": 0,
        "p_rparen_to_dot": 0,
    }
    sym_re = re.compile(r"^[•■▪●◦□◆◇▸‣⁃][\s\u00a0]*")
    paren_prefix_re = re.compile(r"^\(\d+\)\s+")
    ol_prefix_re = re.compile(r"^(?:\(\d+\)|\d+[\.\)])\s+")
    p_square_re = re.compile(r"^[▪■][\s\u00a0]+")
    p_rparen_re = re.compile(r"^(\d+)\)\s+")

    for lst in list(body.iter()):
        if not isinstance(lst.tag, str) or is_code_element(lst):
            continue
        tg = localname(lst).lower()
        if tg == "ul":
            lis = [c for c in lst if isinstance(c.tag, str) and localname(c).lower() == "li"]
            if len(lis) >= 2:
                seq_ok = True
                for idx, li in enumerate(lis, 1):
                    txt = re.sub(r"\s+", " ", "".join(li.itertext())).strip()
                    if not re.match(rf"^\({idx}\)\s+", txt):
                        seq_ok = False
                        break
                if seq_ok:
                    lst.tag = f"{{{XHTML_NS}}}ol"
                    stats["ul_paren_to_ol"] += 1
                    for li in lis:
                        if _strip_leading_pattern_in_element(li, paren_prefix_re):
                            stats["ol_manual_num_stripped"] += 1
                    continue
            for li in lis:
                if _strip_leading_pattern_in_element(li, sym_re):
                    stats["li_symbol_stripped"] += 1
        elif tg == "ol":
            lis = [c for c in lst if isinstance(c.tag, str) and localname(c).lower() == "li"]
            if len(lis) >= 2:
                all_seq = True
                for idx, li in enumerate(lis, 1):
                    txt = re.sub(r"\s+", " ", "".join(li.itertext())).strip()
                    if not re.match(rf"^(?:\({idx}\)|{idx}[\.\)])\s+", txt):
                        all_seq = False
                        break
                if all_seq:
                    for li in lis:
                        if _strip_leading_pattern_in_element(li, ol_prefix_re):
                            stats["ol_manual_num_stripped"] += 1
            for li in lis:
                if _strip_leading_pattern_in_element(li, sym_re):
                    stats["li_symbol_stripped"] += 1

    parents_to_scan = []
    for el in body.iter():
        if not isinstance(el.tag, str) or is_code_element(el):
            continue
        if localname(el).lower() in ("ul", "ol"):
            continue
        for k in el:
            if isinstance(k.tag, str) and localname(k).lower() == "p":
                txt = re.sub(r"\s+", " ", "".join(k.itertext())).strip()
                if p_square_re.match(txt) or p_rparen_re.match(txt):
                    parents_to_scan.append(el)
                    break

    for par in parents_to_scan:
        children = list(par)
        i = 0
        while i < len(children):
            ch = children[i]
            if isinstance(ch.tag, str) and localname(ch).lower() == "p":
                t0 = re.sub(r"\s+", " ", "".join(ch.itertext())).strip()
                if p_square_re.match(t0):
                    run = []
                    j = i
                    while j < len(children):
                        c2 = children[j]
                        if isinstance(c2.tag, str) and localname(c2).lower() == "p":
                            t2 = re.sub(r"\s+", " ", "".join(c2.itertext())).strip()
                            if p_square_re.match(t2):
                                run.append(c2)
                                j += 1
                                continue
                        break
                    if len(run) >= 2:
                        ul_el = etree.Element(f"{{{XHTML_NS}}}ul")
                        ul_el.set("class", "design101-list")
                        ul_el.tail = "\n"
                        par.insert(par.index(run[0]), ul_el)
                        for p_el in run:
                            par.remove(p_el)
                            li_el = etree.SubElement(ul_el, f"{{{XHTML_NS}}}li")
                            for attr in ("id", "dir", "lang"):
                                if p_el.get(attr):
                                    li_el.set(attr, p_el.get(attr))
                            li_el.text = p_el.text
                            for sub in list(p_el):
                                li_el.append(sub)
                            _strip_leading_pattern_in_element(li_el, p_square_re)
                            li_el.tail = "\n"
                            stats["p_square_to_ul_items"] += 1
                        stats["p_square_to_ul_groups"] += 1
                        i = j
                        continue
            i += 1

        children = list(par)
        i = 0
        while i < len(children):
            ch = children[i]
            if isinstance(ch.tag, str) and localname(ch).lower() == "p":
                t0 = re.sub(r"\s+", " ", "".join(ch.itertext())).strip()
                if p_rparen_re.match(t0):
                    run = []
                    j = i
                    while j < len(children):
                        c2 = children[j]
                        if isinstance(c2.tag, str) and localname(c2).lower() == "p":
                            t2 = re.sub(r"\s+", " ", "".join(c2.itertext())).strip()
                            if p_rparen_re.match(t2):
                                run.append(c2)
                                j += 1
                                continue
                        break
                    if len(run) >= 2:
                        for p_el in run:
                            if _replace_leading_rparen_with_dot(p_el):
                                stats["p_rparen_to_dot"] += 1
                        i = j
                        continue
            i += 1

    return stats


def clean_list_css_negative_indents(css_text: str) -> tuple[str, int]:
    """Reset negative left margins/indents and list-style-type: none on non-TOC .list* CSS rules
    so converted/publisher lists never hide bullets or push markers off the page edge."""
    fixes = 0
    out_parts = []
    pos = 0
    for m in re.finditer(r"([^{}]+)(\{[^}]*\})", css_text):
        out_parts.append(css_text[pos:m.start()])
        sel = m.group(1)
        body = m.group(2)
        if ".list" in sel and ".toc" not in sel.lower():
            if "list-style-type: none" in body:
                body = body.replace("list-style-type: none", "list-style-type: inherit")
                fixes += 1
            body2 = re.sub(r"margin:\s*([^;]*?)\s+-\d+(?:\.\d+)?em", r"margin: \1 0", body)
            body2 = re.sub(r"margin-left:\s*-\d+(?:\.\d+)?em", "margin-left: 0", body2)
            body2 = re.sub(r"text-indent:\s*-\d+(?:\.\d+)?em", "text-indent: 0", body2)
            if body2 != body:
                fixes += 1
                body = body2
        out_parts.append(sel + body)
        pos = m.end()
    out_parts.append(css_text[pos:])
    return "".join(out_parts), fixes


def clean_ocr_quote_gibberish(body) -> int:
    """Repair Vision OCR misreads of curved quotes into impossible mixed-case Vietnamese vowel clusters
    (e.g., 'tiếng Anh:ồẬồto teach\"' -> 'tiếng Anh: \"to teach\"', 'tư duy.ạẠạạ' -> 'tư duy.\"')
    and stray mid-word uppercase accented vowels (e.g., 'sỞ' -> 'sở')."""
    vi_lo = "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
    vi_up = vi_lo.upper()
    vi_all = vi_lo + vi_up
    # 2..6 accented vowels containing at least one uppercase accented vowel (impossible in real VN/EN prose)
    cluster_re = re.compile(rf"(?:[{vi_all}]*[{vi_up}][{vi_all}]+|[{vi_all}]+[{vi_up}][{vi_all}]*)")
    # Single lowercase consonant + single uppercase accented vowel as a standalone/short glitch (e.g. 'sỞ')
    glitch_cap_re = re.compile(rf"\b([bcdfghklmnpqrstvwxzđ])([{vi_up}])\b")
    # Opening quote with stray space right after space/colon: 'giữa " dạy"' -> 'giữa "dạy"'
    open_quote_space_re = re.compile(rf'([\s:(])"\s+([A-Za-z{vi_lo}{vi_up}])')
    # High-confidence Vietnamese OCR apostrophe-dropped ơ/ở/ợ/ư/ự repairs
    vi_apos_rules = (
        (re.compile(r"\b([Đđ])ư['’]\s*c\b"), r"\1ược"),
        (re.compile(r"\b([Đđ])ượ['’]\s*c\b"), r"\1ược"),
        (re.compile(r"\b([Ll])ư['’]\s*ng\b"), r"\1ượng"),
        (re.compile(r"\b([Ll])ượ['’]\s*ng\b"), r"\1ượng"),
        (re.compile(r"\b([Hh])ợ['’]\s*p\b"), r"\1ợp"),
        (re.compile(r"\b([Ll])ợ['’]\s*i\b"), r"\1ợi"),
        (re.compile(r"\b([Nn])hư['’]\s*ng\b"), r"\1hưng"),
        (re.compile(r"\b([Nn])gư['’]\s*i\b"), r"\1gười"),
        (re.compile(r"\b([Dd])ự['’]\s*ng\b"), r"\1ựng"),
        (re.compile(r"\b([Ll])ự['’]\s*c\b"), r"\1ực"),
        (re.compile(r"\b([Vv])ự['’]\s*c\b"), r"\1ực"),
        (re.compile(r"\b([Tt])r['’]\s*ờng\b"), r"\1rường"),
        (re.compile(r"\b([Cc])u['’]\s*c\b"), r"\1uộc"),
        (re.compile(r"\b([Ll])ư['’]\s*t\b"), r"\1ượt"),
        (re.compile(r"\b([Bb])['’]\s+(lẽ|những|chất|vì|cách|các|một)\b"), r"\1ởi \2"),
        (re.compile(r"\b([Ll])['’]\s*i\b"), r"\1ợi"),
        (re.compile(r"\b([Ll])['’]\s*a\s+chọn\b"), r"\1ựa chọn"),
        (re.compile(r"\b([Ll])['’]\s+một\b"), r"\1ời một"),
        (re.compile(r"\b([Ss])['’]\s+ưu\s+tiên\b"), r"\1ự ưu tiên"),
        (re.compile(r"\b([Dd])['’]\s*a\s+(theo|vào|trên)\b"), r"\1ựa \2"),
        (re.compile(r"\b([Hh])['’]\s*p\b"), r"\1ợp"),
        (re.compile(r"\b([Gg])['’]\s*i\b"), r"\1ợi"),
        (re.compile(r"\b([Mm])['’]\s*c\b"), r"\1ực"),
        (re.compile(r"\b([Vv])['’]\s*c\b"), r"\1ực"),
        (re.compile(r"\b([Ll])['’]\s*c\b"), r"\1ực"),
        (re.compile(r"\b([Ll])u['’]\s*n\b"), r"\1uận"),
        (re.compile(r"\b([Cc])h['’]\s*ng\b"), r"\1hừng"),
        (re.compile(r"\b([Mm])['’]\s*t\b"), r"\1ột"),
    )

    def _fix_text(text: str) -> tuple[str, int]:
        if not text:
            return text, 0
        fixes = 0

        def _rep_cluster(m: re.Match) -> str:
            nonlocal fixes
            tok = m.group(0)
            # Must be >= 2 chars and strictly accented vowels (already enforced by regex),
            # skip valid all-caps Vietnamese words by requiring either mixed case or attached to lower/punct
            start, end = m.start(), m.end()
            has_lo = any(c in vi_lo for c in tok)
            has_up = any(c in vi_up for c in tok)
            before = text[start - 1] if start > 0 else ""
            after = text[end] if end < len(text) else ""
            if not (has_lo and has_up) and not (len(tok) >= 2 and (before.islower() or after.isalpha())):
                return tok
            fixes += 1
            if after and after.isalpha():
                # Opening quote before a word
                if before and not before.isspace() and before not in '(["':
                    return ' "'
                return '"'
            # Closing quote at end of word/sentence
            return '"'

        out = cluster_re.sub(_rep_cluster, text)

        def _rep_glitch(m: re.Match) -> str:
            nonlocal fixes
            fixes += 1
            return m.group(1) + m.group(2).lower()

        out = glitch_cap_re.sub(_rep_glitch, out)
        # Clean stray space after opening quote only when balanced/safe
        out2, n_q = open_quote_space_re.subn(r'\1"\2', out)
        if n_q:
            fixes += n_q
            out = out2
        # Repair high-confidence Vietnamese ơ/ở/ợ apostrophe-drop OCR glitches
        for pat_a, rep_a in vi_apos_rules:
            out_a, n_a = pat_a.subn(rep_a, out)
            if n_a:
                fixes += n_a
                out = out_a
        return out, fixes

    total_fixes = 0
    for el in body.iter():
        if not isinstance(el.tag, str) or is_code_element(el):
            continue
        if el.text:
            new_t, n = _fix_text(el.text)
            if n:
                el.text = new_t
                total_fixes += n
        if el.tail:
            new_t, n = _fix_text(el.tail)
            if n:
                el.tail = new_t
                total_fixes += n
    return total_fixes


def clean_ocr_stutter_doubles(body) -> int:
    """Repair OCR doubled initial consonants across mismatched case (e.g., 'đĐặt' -> 'đặt', 'Đđặt' -> 'Đặt', 'tTại' -> 'tại')."""
    cons_lo = "bcdfghklmnpqrstvwxzđ"
    cons_up = cons_lo.upper()
    vi_lo_all = "a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
    stutter_lu_re = re.compile(rf"(?<!\w)([{cons_lo}])([{cons_up}])([{vi_lo_all}]+)")
    stutter_ul_re = re.compile(rf"(?<!\w)([{cons_up}])([{cons_lo}])([{vi_lo_all}]+)")
    stutter_uu_re = re.compile(rf"(?<!\w)([{cons_up}])\1([{vi_lo_all}]{{2,}})")
    # Stray Cyrillic lookalikes inside Latin/Vietnamese words or slash-delimited permit codes
    cyr_map = str.maketrans({
        "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H", "І": "I",
        "К": "K", "М": "M", "О": "O", "Р": "P", "Т": "T", "Х": "X",
        "а": "a", "с": "c", "е": "e", "о": "o", "р": "p", "х": "x",
    })
    cyr_in_latin_re = re.compile(r"[A-Za-z0-9/\-]*[\u0400-\u04FF][A-Za-z0-9/\-\u0400-\u04FF]*")

    def _fix_stutter(text: str) -> tuple[str, int]:
        if not text:
            return text, 0
        fixes = 0

        def _rep_lu(m: re.Match) -> str:
            nonlocal fixes
            c1, c2, rest = m.group(1), m.group(2), m.group(3)
            if c1.lower() != c2.lower():
                return m.group(0)
            fixes += 1
            return c1 + rest

        def _rep_ul(m: re.Match) -> str:
            nonlocal fixes
            c1, c2, rest = m.group(1), m.group(2), m.group(3)
            if c1.lower() != c2.lower():
                return m.group(0)
            if c1 == "L" and c2 == "l" and rest.lower().startswith(("oyd", "an", "ama", "ava", "ewe", "ora")):
                return m.group(0)
            fixes += 1
            return c1 + rest

        def _rep_uu(m: re.Match) -> str:
            nonlocal fixes
            c1, rest = m.group(1), m.group(2)
            # Only fix when followed by >= 2 lowercase chars (e.g., 'QQuyển' -> 'Quyển', never acronyms)
            fixes += 1
            return c1 + rest

        def _rep_cyr(m: re.Match) -> str:
            nonlocal fixes
            tok = m.group(0)
            # Require at least one Latin letter or digit in the same token so real Cyrillic prose stays untouched
            if not re.search(r"[A-Za-z0-9]", tok):
                return tok
            mapped = tok.translate(cyr_map)
            if mapped != tok:
                fixes += 1
            return mapped

        out = stutter_lu_re.sub(_rep_lu, text)
        out = stutter_ul_re.sub(_rep_ul, out)
        out = stutter_uu_re.sub(_rep_uu, out)
        out = cyr_in_latin_re.sub(_rep_cyr, out)
        # Replace stray low-9 comma (U+201A) OCR artifact with standard ASCII comma
        if "\u201a" in out:
            n_lc = out.count("\u201a")
            out = out.replace("\u201a", ",")
            fixes += n_lc
        return out, fixes

    total_fixes = 0
    for el in body.iter():
        if not isinstance(el.tag, str) or is_code_element(el):
            continue
        if el.text:
            new_t, n = _fix_stutter(el.text)
            if n:
                el.text = new_t
                total_fixes += n
        if el.tail:
            new_t, n = _fix_stutter(el.tail)
            if n:
                el.tail = new_t
                total_fixes += n
    return total_fixes


def heal_split_dropcap_spaces(body) -> int:
    """Rejoin decorative PDF drop-cap letters split by a stray space (e.g., 'B ạn' -> 'Bạn',
    'K hi' -> 'Khi', 'N goài' -> 'Ngoài', 'A pprendre' -> 'Apprendre')."""
    vi_up_c = "A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ"
    vi_lo_c = "a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
    dc_re = re.compile(rf"^([{vi_up_c}])\s+([{vi_lo_c}]{{1,10}})\b")
    # Valid 1-letter words in VN/EN that legitimately stand alone before a space
    keep_standalone = frozenset({"A", "I", "O", "Ý", "Ở", "Ô", "Í", "Ư"})
    # Valid 1-letter words that may precede these normal lowercase fragments
    bad_frags = frozenset({"pprendre"})
    fixed = 0
    for el in body.iter():
        if not isinstance(el.tag, str) or localname(el) not in ("p", "li") or is_code_element(el):
            continue
        if not el.text:
            continue
        raw_t = el.text
        lead_ws = raw_t[: len(raw_t) - len(raw_t.lstrip())]
        stripped = raw_t.lstrip()
        m = dc_re.match(stripped)
        if not m:
            continue
        c1, frag = m.group(1), m.group(2)
        if c1 in keep_standalone and frag not in bad_frags:
            continue
        el.text = lead_ws + c1 + frag + stripped[m.end() :]
        fixed += 1
    return fixed


def merge_split_headings(body) -> int:
    """Merge consecutive identical-level headings when the second starts lowercase (e.g., wrapped h2)."""
    merged = 0
    for container in [body] + list(body.iter()):
        if not isinstance(container.tag, str) or localname(container) not in ("body", "section", "article", "div"):
            continue
        children = list(container)
        idx = 0
        while idx + 1 < len(children):
            h0, h1 = children[idx], children[idx + 1]
            if (
                isinstance(h0.tag, str)
                and isinstance(h1.tag, str)
                and localname(h0) in ("h1", "h2", "h3", "h4")
                and localname(h0) == localname(h1)
            ):
                t0 = " ".join("".join(h0.itertext()).split()).strip()
                t1 = " ".join("".join(h1.itertext()).split()).strip()
                if t0 and t1 and t1[0].islower():
                    _merge_element_into(h0, h1, sep=" ")
                    container.remove(h1)
                    children.pop(idx + 1)
                    merged += 1
                    continue
            idx += 1
    # Also handle Pandoc <section><h2>Part 1</h2></section><section><h2>lowercase cont...</h2>...</section>
    for container in [body] + list(body.iter()):
        if not isinstance(container.tag, str) or localname(container) not in ("body", "section", "article", "div"):
            continue
        children = list(container)
        idx = 0
        while idx + 1 < len(children):
            s0, s1 = children[idx], children[idx + 1]
            if (
                isinstance(s0.tag, str)
                and isinstance(s1.tag, str)
                and localname(s0) == "section"
                and localname(s1) == "section"
                and len(s0) == 1
                and len(s1) >= 1
                and localname(s0[0]) in ("h1", "h2", "h3", "h4")
                and localname(s0[0]) == localname(s1[0])
            ):
                t0 = " ".join("".join(s0[0].itertext()).split()).strip()
                t1 = " ".join("".join(s1[0].itertext()).split()).strip()
                if t0 and t1 and t1[0].islower() and not s0.get("id") and not s1.get("id"):
                    _merge_element_into(s0[0], s1[0], sep=" ")
                    for rem in list(s1)[1:]:
                        s1.remove(rem)
                        s0.append(rem)
                    container.remove(s1)
                    children.pop(idx + 1)
                    merged += 1
                    continue
            idx += 1
    return merged


def _merge_element_into(dst, src, sep: str = " ") -> None:
    """Append src's text and inline children into dst cleanly."""
    src_lead = (src.text or "").lstrip()
    if len(dst) == 0:
        dst.text = ((dst.text or "").rstrip() + sep + src_lead).strip() if (dst.text or "").strip() else src_lead
    else:
        last_c = dst[-1]
        last_c.tail = ((last_c.tail or "").rstrip() + sep + src_lead) if src_lead else (last_c.tail or "")
    for sub in list(src):
        src.remove(sub)
        dst.append(sub)


def heal_malformed_list_nesting(body) -> int:
    """Repair invalid HTML/EPUB3 list nesting (orphan <li> outside ul/ol, nested ul/ol or <p> directly inside ul/ol)."""
    fixes = 0
    inline_heading_parents = frozenset({"h1", "h2", "h3", "h4", "h5", "h6", "p", "span", "em", "strong", "a", "b", "i"})

    # Pass A: Orphan <li> elements outside <ul>/<ol>/<menu>
    for el in list(body.iter()):
        if not isinstance(el.tag, str) or localname(el).lower() != "li":
            continue
        parent = el.getparent()
        if parent is None or not isinstance(parent.tag, str):
            continue
        ptag = localname(parent).lower()
        if ptag in ("ul", "ol", "menu"):
            continue
        if ptag in inline_heading_parents:
            el.tag = f"{{{XHTML_NS}}}span"
            prev = el.getprevious()
            needs_space = (prev is not None) or bool((parent.text or "").strip())
            if needs_space:
                if prev is not None and not (prev.tail or "").endswith((" ", "\t", "\n", "\u00a0")):
                    prev.tail = (prev.tail or "") + " "
                elif prev is None and (parent.text or "") and not parent.text.endswith((" ", "\t", "\n", "\u00a0")):
                    parent.text = parent.text + " "
            fixes += 1
        else:
            # Wrap consecutive orphan <li> siblings into a <ul>
            if el.getparent() is not parent:
                continue
            idx = list(parent).index(el)
            ul = etree.Element(f"{{{XHTML_NS}}}ul")
            parent.insert(idx, ul)
            while idx + 1 < len(parent):
                sib = parent[idx + 1]
                if isinstance(sib.tag, str) and localname(sib).lower() == "li":
                    parent.remove(sib)
                    ul.append(sib)
                    fixes += 1
                else:
                    break

    # Pass B: Invalid direct children inside <ul>/<ol> (bottom-up so nested fixes cascade cleanly)
    all_lists = [e for e in body.iter() if isinstance(e.tag, str) and localname(e).lower() in ("ul", "ol")]
    for lst in reversed(all_lists):
        children = list(lst)
        i = 0
        while i < len(children):
            ch = children[i]
            if not isinstance(ch.tag, str):
                i += 1
                continue
            ctag = localname(ch).lower()
            if ctag in ("li", "script", "template"):
                i += 1
                continue
            if ctag in ("ul", "ol"):
                prev_li = None
                for k in range(i - 1, -1, -1):
                    if isinstance(children[k].tag, str) and localname(children[k]).lower() == "li":
                        prev_li = children[k]
                        break
                if prev_li is not None:
                    lst.remove(ch)
                    prev_li.append(ch)
                    children.pop(i)
                    fixes += 1
                    continue
                # No preceding <li>: unwrap child elements into lst cleanly
                sub_items = [sub for sub in list(ch) if isinstance(sub.tag, str)]
                insert_pos = list(lst).index(ch)
                for offset, sub in enumerate(sub_items):
                    ch.remove(sub)
                    if localname(sub).lower() not in ("li", "script", "template"):
                        sub.tag = f"{{{XHTML_NS}}}li"
                    lst.insert(insert_pos + offset, sub)
                lst.remove(ch)
                children = list(lst)
                fixes += 1
                continue
            # Other block directly inside <ul>/<ol> (e.g. <p>): convert to <li>
            ch.tag = f"{{{XHTML_NS}}}li"
            fixes += 1
            i += 1
    return fixes


def heal_ocr_list_structures(body) -> dict:
    """Repair Docling/PDF-OCR broken list sequences:
    1. Merge mid-sentence lowercase <li> continuations (and lowercase <p> immediately following a list).
    2. Unwrap false single-item <ol>/<ul> around bibliographic/CIP paragraphs.
    3. Normalize inconsistent mixed topic+subquestion list runs (e.g., <ol><li>1. Topic</li></ol>,
       <ul>sub-questions</ul>, <p>2. Topic</p>, <ul>Topic 3 + sub-questions</ul>, <ol>Topic 7 + sub-questions</ol>)
       into uniform <p class="list-topic"><strong>N. Title.</strong> ...</p> + single-level <ul> sub-questions,
       preserving intervening <figure> elements cleanly without breaking a topic from its list."""
    stats = {"li_merged": 0, "p_list_merged": 0, "single_lists_unwrapped": 0, "topic_runs_normalized": 0}
    term_re = re.compile(r'[.?!:;…)"”’\]]$')
    cip_re = re.compile(r"(?:\bI\.\s+[A-ZĐÀ-Ỹ]|\bISBN\b|\bBiểu ghi\b|\bXuất bản\b|\bTác giả\b)")
    num_p_re = re.compile(r"^(\d{1,2})\.\s+([A-ZÀ-ỸĐ].{8,})")
    lead_split_re = re.compile(r"^([A-ZÀ-ỸĐ][^.:;\n]{4,95}?)([.:])(?:\s+|$)(.*)$", re.DOTALL)
    vi_upper_start = re.compile(r"^[A-ZÀ-ỸĐ]")

    def _is_topic_li_text(txt: str) -> bool:
        if not txt or not vi_upper_start.match(txt):
            return False
        if len(txt) >= 120 and lead_split_re.match(txt):
            # Exclude single long question items that are clearly sub-questions rather than topic intros
            if txt.endswith("?") and not re.search(r"(?:gồm:|như sau:|câu hỏi sau:|:\s*$)", txt):
                # Allow if it has an explicit colon lead-in + multiple sentences (e.g., "Đặt Câu hỏi về sự Rõ ràng: ...?")
                m_ld = lead_split_re.match(txt)
                if m_ld and m_ld.group(2) == ":" and ". " in m_ld.group(3):
                    return True
                return False
            return True
        if len(txt) >= 55 and re.search(r"(?:câu hỏi\s+\S+.*gồm:|những câu hỏi sau:|hướng dẫn sau:|gồm:)\s*$", txt, re.I):
            return True
        return False

    def _format_topic_p(txt: str, num_label: str | None) -> etree._Element:
        clean = " ".join(txt.split()).strip()
        # Strip any pre-existing leading number so we never produce "2. 2. Title"
        m_pre = re.match(r"^(\d{1,2})\.\s+(.*)$", clean)
        if m_pre:
            clean = m_pre.group(2).strip()
        p_el = etree.Element(f"{{{XHTML_NS}}}p")
        p_el.set("class", "list-topic")
        p_el.set("dir", "auto")
        p_el.set("lang", "vi")
        prefix = f"{num_label}. " if num_label else ""
        m_ld = lead_split_re.match(clean)
        strong = etree.SubElement(p_el, f"{{{XHTML_NS}}}strong")
        if m_ld:
            strong.text = f"{prefix}{m_ld.group(1).strip()}{m_ld.group(2)}"
            rest = m_ld.group(3).strip()
            strong.tail = f" {rest}" if rest else ""
        else:
            strong.text = f"{prefix}{clean}"
        return p_el

    def _make_ul(items: list[str]) -> etree._Element:
        ul = etree.Element(f"{{{XHTML_NS}}}ul")
        for it in items:
            li = etree.SubElement(ul, f"{{{XHTML_NS}}}li")
            li.set("dir", "auto")
            li.set("lang", "vi")
            li.text = it
        return ul

    # Pass 1: Merge broken lowercase <li> continuations inside every <ul>/<ol>
    for lst in list(body.iter()):
        if not isinstance(lst.tag, str) or localname(lst) not in ("ul", "ol"):
            continue
        in_nav = any(isinstance(a.tag, str) and localname(a) == "nav" for a in lst.iterancestors())
        if in_nav:
            continue
        lis = [c for c in list(lst) if isinstance(c.tag, str) and localname(c) == "li"]
        idx = 0
        while idx + 1 < len(lis):
            li0, li1 = lis[idx], lis[idx + 1]
            # Do not merge across nested lists
            if any(isinstance(c.tag, str) and localname(c) in ("ul", "ol") for c in li0):
                idx += 1
                continue
            t0 = " ".join("".join(li0.itertext()).split()).strip()
            t1 = " ".join("".join(li1.itertext()).split()).strip()
            if (
                t0
                and t1
                and t1[0].islower()
                and not term_re.search(t0)
            ):
                _merge_element_into(li0, li1, sep=" ")
                lst.remove(li1)
                lis.pop(idx + 1)
                stats["li_merged"] += 1
                continue
            idx += 1

    # Pass 2: Work per direct block container (body / section / article / div)
    for container in [body] + list(body.iter()):
        if not isinstance(container.tag, str) or localname(container) not in ("body", "section", "article", "div"):
            continue
        in_nav = container is not body and any(
            isinstance(a.tag, str) and localname(a) == "nav" for a in [container] + list(container.iterancestors())
        )
        if in_nav or "toc" in (container.get("class") or "").lower():
            continue

        # 2a: Rejoin lowercase <p> immediately following a list into the last <li> when <li> is unclosed
        children = list(container)
        i = 0
        while i + 1 < len(children):
            c0, c1 = children[i], children[i + 1]
            if (
                isinstance(c0.tag, str)
                and isinstance(c1.tag, str)
                and localname(c0) in ("ul", "ol")
                and localname(c1) == "p"
            ):
                lis0 = [c for c in c0 if isinstance(c.tag, str) and localname(c) == "li"]
                p_txt = " ".join("".join(c1.itertext()).split()).strip()
                if lis0 and p_txt and p_txt[0].islower():
                    last_txt = " ".join("".join(lis0[-1].itertext()).split()).strip()
                    if last_txt and not term_re.search(last_txt):
                        _merge_element_into(lis0[-1], c1, sep=" ")
                        container.remove(c1)
                        children.pop(i + 1)
                        stats["p_list_merged"] += 1
                        continue
            i += 1

        # 2b: Normalize contiguous runs of <ol>/<ul> + standalone <p>N. Title...</p> + intervening <figure>
        #     ONLY when the run contains at least one parent-topic block mixed with sub-items.
        children = list(container)
        i = 0
        while i < len(children):
            el = children[i]
            if not isinstance(el.tag, str) or localname(el) not in ("ol", "ul"):
                i += 1
                continue
            # Check standalone bibliographic/CIP single-item list first
            next_el = children[i + 1] if i + 1 < len(children) else None
            lis_only = [c for c in el if isinstance(c.tag, str) and localname(c) == "li"]
            if len(lis_only) == 1:
                only_txt = " ".join("".join(lis_only[0].itertext()).split()).strip()
                next_is_list = next_el is not None and isinstance(next_el.tag, str) and localname(next_el) in ("ol", "ul")
                if not next_is_list and (cip_re.search(only_txt) or (len(only_txt) >= 120 and not only_txt.endswith(":"))):
                    p_new = etree.Element(f"{{{XHTML_NS}}}p")
                    p_new.text = only_txt
                    pos = list(container).index(el)
                    container.insert(pos, p_new)
                    container.remove(el)
                    children = list(container)
                    stats["single_lists_unwrapped"] += 1
                    continue

            # Expand contiguous run of ol/ul, <p>N. Title...</p>, and <figure>
            run_end = i + 1
            while run_end < len(children):
                nxt = children[run_end]
                if not isinstance(nxt.tag, str):
                    break
                nt = localname(nxt)
                if nt in ("ol", "ul"):
                    run_end += 1
                    continue
                if nt == "p":
                    pt = " ".join("".join(nxt.itertext()).split()).strip()
                    if num_p_re.match(pt):
                        run_end += 1
                        continue
                if nt == "figure" and run_end + 1 < len(children):
                    after_fig = children[run_end + 1]
                    if isinstance(after_fig.tag, str) and localname(after_fig) in ("ol", "ul"):
                        run_end += 1
                        continue
                break

            run = children[i:run_end]
            # Parse run into sequential tokens: ('topic', txt, has_explicit_num), ('sub', txt), ('fig', el)
            tokens: list[tuple[str, object]] = []
            has_ol = False
            has_explicit_num = False
            has_sub_after_topic = False
            topic_count = 0
            nested_skip = False
            for node in run:
                nt = localname(node)
                if nt == "figure":
                    tokens.append(("fig", node))
                elif nt == "p":
                    pt = " ".join("".join(node.itertext()).split()).strip()
                    m_np = num_p_re.match(pt)
                    if m_np:
                        has_explicit_num = True
                        topic_count += 1
                        tokens.append(("topic", (pt, m_np.group(1))))
                    else:
                        nested_skip = True
                        break
                elif nt in ("ol", "ul"):
                    if nt == "ol":
                        has_ol = True
                    lis_n = [c for c in node if isinstance(c.tag, str) and localname(c) == "li"]
                    for li_c in lis_n:
                        if any(isinstance(sc.tag, str) and localname(sc) in ("ul", "ol") for sc in li_c):
                            nested_skip = True
                            break
                        lt = " ".join("".join(li_c.itertext()).split()).strip()
                        if not lt:
                            continue
                        if _is_topic_li_text(lt):
                            topic_count += 1
                            m_np = num_p_re.match(lt)
                            if m_np:
                                has_explicit_num = True
                            tokens.append(("topic", (lt, m_np.group(1) if m_np else None)))
                        else:
                            if topic_count > 0:
                                has_sub_after_topic = True
                            tokens.append(("sub", lt))
                    if nested_skip:
                        break

            # Only rewrite if this run genuinely mixes >= 1 parent topic block with sub-items
            # (or spans >= 2 blocks with explicit numbering mismatch like <ol>1</ol><ul>...</ul><p>2.</p>)
            if not nested_skip and topic_count >= 1 and (has_sub_after_topic or (len(run) >= 2 and (has_ol or has_explicit_num))):
                # Group into segments: leading subs (rare), then each topic -> its subs -> trailing figures
                # Note: hold any <figure> seen inside a topic's sub-questions so it lands right AFTER that topic's <ul>
                new_nodes: list[etree._Element] = []
                use_numbers = has_ol or has_explicit_num or topic_count >= 3
                seq_num = 0
                cur_subs: list[str] = []
                cur_figs: list[etree._Element] = []

                def _flush_subs_and_figs():
                    nonlocal cur_subs, cur_figs
                    if cur_subs:
                        new_nodes.append(_make_ul(cur_subs))
                        cur_subs = []
                    for fg in cur_figs:
                        new_nodes.append(copy.deepcopy(fg))
                    cur_figs = []

                for kind, payload in tokens:
                    if kind == "topic":
                        _flush_subs_and_figs()
                        seq_num += 1
                        txt_t, _orig_num = payload  # type: ignore[misc]
                        label = str(seq_num) if use_numbers else None
                        new_nodes.append(_format_topic_p(txt_t, label))
                    elif kind == "sub":
                        cur_subs.append(payload)  # type: ignore[arg-type]
                    elif kind == "fig":
                        cur_figs.append(payload)  # type: ignore[arg-type]
                _flush_subs_and_figs()

                if new_nodes:
                    insert_pos = list(container).index(run[0])
                    for offset, n_el in enumerate(new_nodes):
                        container.insert(insert_pos + offset, n_el)
                    for old_el in run:
                        container.remove(old_el)
                    children = list(container)
                    stats["topic_runs_normalized"] += 1
                    i = insert_pos + len(new_nodes)
                    continue

            i = run_end

    return stats


def rejoin_ellipsis_splits(body) -> int:
    """Rejoin consecutive <p> siblings split right after '(...)' or '(…)' when the next <p> starts lowercase."""
    ellipsis_end_re = re.compile(r"\((?:\.\.\.|…)\)\s*$")
    merged = 0
    for container in [body] + list(body.iter()):
        if not isinstance(container.tag, str) or localname(container) not in ("body", "section", "div", "article"):
            continue
        children = list(container)
        idx = 0
        while idx + 1 < len(children):
            prev = children[idx]
            curr = children[idx + 1]
            if (
                not isinstance(prev.tag, str)
                or not isinstance(curr.tag, str)
                or localname(prev) != "p"
                or localname(curr) != "p"
            ):
                idx += 1
                continue
            prev_txt = " ".join("".join(prev.itertext()).split()).strip()
            curr_txt = " ".join("".join(curr.itertext()).split()).strip()
            if prev_txt and curr_txt and ellipsis_end_re.search(prev_txt) and curr_txt[0].islower():
                if len(prev) == 0:
                    prev.text = (prev.text or "").rstrip() + " " + (curr.text or "").lstrip()
                else:
                    last_child = prev[-1]
                    last_child.tail = (last_child.tail or "").rstrip() + " " + (curr.text or "").lstrip()
                for sub in list(curr):
                    curr.remove(sub)
                    prev.append(sub)
                container.remove(curr)
                children.pop(idx + 1)
                merged += 1
                continue
            idx += 1
    return merged


def strip_symbol_font_garbage(body) -> int:
    """Remove OCR/symbol-font divider & margin-icon garbage paragraphs
    (e.g., '@', '¢', '2', "' 2282868 6", ': 2 ¢ @ & @', '®@2ee6', '@@e@e¢e? ee')."""
    sym_re = re.compile(r"[@®™©§¤°¢€£¥■□▪▸•<>|~^`\\#&_=«»–—*]")
    vi_diacritic_re = re.compile(
        r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]",
        re.IGNORECASE,
    )
    ocr_noise_word_re = re.compile(r"^[eEoaAsSpPcCrRnN]{2,16}$")
    removed = 0
    for p_el in list(body.findall(f".//{{{XHTML_NS}}}p")):
        if is_code_element(p_el):
            continue
        if (
            p_el.find(f".//{{{XHTML_NS}}}img") is not None
            or p_el.find(f".//{{{XHTML_NS}}}svg") is not None
            or p_el.find(f".//{{{XHTML_NS}}}table") is not None
        ):
            continue
        txt = " ".join("".join(p_el.itertext()).split()).strip()
        if not txt or len(txt) > 180:
            continue
        if re.search(r"https?://|www\.|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", txt):
            continue
        if "$" in txt and re.search(r"\b(USA|CAN|UK)\b", txt, re.IGNORECASE):
            continue
        if vi_diacritic_re.search(txt):
            continue

        no_space = re.sub(r"\s+", "", txt)
        n = len(no_space)
        if n == 0:
            continue
        letters = sum(c.isalpha() for c in no_space)
        digits = sum(c.isdigit() for c in no_space)
        syms = len(sym_re.findall(txt))
        punct = sum(not c.isalnum() for c in no_space)

        words = re.findall(r"[A-Za-z]{3,}", txt)
        real_words = [w for w in words if not ocr_noise_word_re.match(w)]
        noise_ratio = (syms + digits) / max(1, n)

        is_garbage = False
        # 1. Pure punctuation/symbols/digits (no letters at all), except standalone years like 2014
        if letters == 0 and n <= 40:
            if not re.fullmatch(r"(19|20)\d{2}", txt):
                is_garbage = True
        # 2. Multi-symbol OCR garble lines (e.g., ': 2 ¢ @ & @', 'Pee oe eos eoee €e@ee¢2080840¢6¢¢6¢882')
        elif len(real_words) == 0 and syms >= 2 and noise_ratio >= 0.18:
            is_garbage = True
        # 3. Repeated-vowel OCR dot-leader/icon garble (e.g., 'eee SCeeseeese eee ee ee')
        elif len(real_words) == 0 and n >= 12 and len(re.findall(r"(?i)(?:ee+|eo+)", txt)) >= 3:
            is_garbage = True
        # 4. Short OCR fragment with symbol/digit + <=3 stray ASCII letters (e.g., 'Be @', 'C 4', '4a', 'y=', 'a.', '6 Ge', 'Hh & e')
        elif (
            n <= 18
            and len(real_words) == 0
            and letters <= 3
            and (syms >= 1 or digits >= 1 or (letters == 1 and punct >= 1))
        ):
            is_garbage = True
        # 5. Standalone 1-2 ASCII letter OCR droplet (e.g., 'a', 'e', 'ee', 'i', 'g', 'eS', 'os', 'oe', 'aa')
        elif n <= 2 and no_space.isascii() and no_space.isalpha():
            if no_space not in {"I", "V", "X", "II", "IV", "VI", "IX", "CX", "AI", "UI", "UX", "QA", "OK"}:
                is_garbage = True
        # 6. Short ASCII-only OCR gibberish fragments (no Vietnamese diacritics)
        elif len(txt) <= 26 and txt.isascii():
            toks = [tok.strip(".,;:!?\"'()[]") for tok in txt.split() if tok.strip(".,;:!?\"'()[]")]
            unbalanced_bracket = (
                ("[" in txt and "]" not in txt)
                or ("]" in txt and "[" not in txt)
                or ("(" in txt and ")" not in txt)
                or (")" in txt and "(" not in txt)
            )
            if toks and len(toks) >= 2 and all(len(tok) <= 2 for tok in toks):
                is_garbage = True
            elif unbalanced_bracket and len(toks) <= 4:
                is_garbage = True
            elif re.search(r"(?i)(?:aaa+|eee+|ooo+|sss+|ee\d|\dee)", txt) and len(toks) <= 5:
                is_garbage = True

        if is_garbage:
            parent = p_el.getparent()
            if parent is not None:
                parent.remove(p_el)
                removed += 1
    return removed


def _sniff_img_dims(data: bytes) -> tuple[int, int]:
    """Read pixel (width, height) from PNG or JPEG bytes without heavy decoding."""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:
        return (0, 0)


def _slice_vertical_icon_strip(png_bytes: bytes, n_icons: int) -> list[bytes]:
    """Slice a vertically stacked N-icon strip PNG along minimum-ink horizontal valleys."""
    from PIL import Image

    im = Image.open(io.BytesIO(png_bytes))
    gray = im.convert("L")
    w, h = gray.size
    px = gray.load()
    row_ink = [sum(255 - px[x, y] for x in range(w)) for y in range(h)]
    step = h / float(n_icons)
    cuts = [0]
    for k in range(1, n_icons):
        center = int(round(k * step))
        lo = max(cuts[-1] + 20, int(center - step * 0.25))
        hi = min(h - 20, int(center + step * 0.25))
        best_y = min(range(lo, hi + 1), key=lambda y: (row_ink[y], abs(y - center)))
        cuts.append(best_y)
    cuts.append(h)

    slices: list[bytes] = []
    for i in range(n_icons):
        crop = im.crop((0, cuts[i], w, cuts[i + 1]))
        buf = io.BytesIO()
        crop.save(buf, format="PNG", optimize=True)
        slices.append(buf.getvalue())
    return slices


def unstack_icon_legend_strips(
    zin: zipfile.ZipFile,
    html_name: str,
    body,
    extra_files: dict[str, bytes],
) -> int:
    """Detect tall stacked icon legend strips (e.g., For Dummies 'Icons Used in This Book'),
    slice them into individual PNGs, and pair each icon 1-to-1 beside its explanation paragraph."""
    icon_heading_re = re.compile(r"(?i)(?:biểu\s+tượng|icons?\s+used)")
    html_dir = posixpath.dirname(html_name)
    unstacked = 0

    for fig in list(body.findall(f".//{{{XHTML_NS}}}figure")):
        imgs = fig.findall(f".//{{{XHTML_NS}}}img")
        if len(imgs) != 1:
            continue
        src = (imgs[0].get("src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        zip_img_path = posixpath.normpath(posixpath.join(html_dir, src)) if html_dir else posixpath.normpath(src)
        if zip_img_path not in zin.namelist():
            continue
        raw_img = zin.read(zip_img_path)
        w, h = _sniff_img_dims(raw_img)
        if w <= 0 or w > 150 or h < int(w * 3.0) or h > int(w * 7.5):
            continue

        # Verify we are in an Icons-Used legend section (check preceding headings in same parent/chapter)
        parent = fig.getparent()
        if parent is None:
            continue
        siblings = list(parent)
        fig_idx = siblings.index(fig)
        has_icon_context = False
        for back in range(max(0, fig_idx - 4), fig_idx):
            b_el = siblings[back]
            if isinstance(b_el.tag, str) and localname(b_el).lower() in ("h1", "h2", "h3", "h4", "p"):
                b_txt = " ".join("".join(b_el.itertext()).split())
                if icon_heading_re.search(b_txt):
                    has_icon_context = True
                    break
        if not has_icon_context:
            # Also check chapter-level headings
            for h_el in body.iter():
                if isinstance(h_el.tag, str) and localname(h_el).lower() in ("h1", "h2", "h3"):
                    if icon_heading_re.search(" ".join("".join(h_el.itertext()).split())):
                        has_icon_context = True
                        break
        if not has_icon_context:
            continue

        # Gather immediately following <p> siblings up to next heading/figure/table/section
        following_ps = []
        for fwd in range(fig_idx + 1, len(siblings)):
            f_el = siblings[fwd]
            if not isinstance(f_el.tag, str):
                continue
            f_tag = localname(f_el).lower()
            if f_tag == "p":
                if " ".join("".join(f_el.itertext()).split()).strip():
                    following_ps.append(f_el)
            else:
                break

        n_icons = max(3, min(7, int(round(h / float(w)))))
        intro_p = None
        if len(following_ps) == n_icons:
            desc_ps = following_ps
        elif len(following_ps) == n_icons + 1:
            intro_p = following_ps[0]
            desc_ps = following_ps[1:]
        else:
            continue

        try:
            icon_pngs = _slice_vertical_icon_strip(raw_img, n_icons)
        except Exception:
            continue

        img_dir = posixpath.dirname(zip_img_path)
        stem = posixpath.splitext(posixpath.basename(zip_img_path))[0]

        table_el = etree.Element(f"{{{XHTML_NS}}}table")
        table_el.set("class", "icon-legend")
        tbody_el = etree.SubElement(table_el, f"{{{XHTML_NS}}}tbody")

        for idx_i, (png_bytes, p_desc) in enumerate(zip(icon_pngs, desc_ps), start=1):
            new_zip_path = posixpath.join(img_dir, f"{stem}_icon_{idx_i}.png") if img_dir else f"{stem}_icon_{idx_i}.png"
            extra_files[new_zip_path] = png_bytes
            rel_href = posixpath.relpath(new_zip_path, html_dir) if html_dir else new_zip_path

            tr = etree.SubElement(tbody_el, f"{{{XHTML_NS}}}tr")
            td_icon = etree.SubElement(tr, f"{{{XHTML_NS}}}td")
            td_icon.set("class", "icon-cell")
            img_node = etree.SubElement(td_icon, f"{{{XHTML_NS}}}img")
            img_node.set("src", rel_href)
            img_node.set("alt", f"Biểu tượng {idx_i}")

            td_desc = etree.SubElement(tr, f"{{{XHTML_NS}}}td")
            td_desc.set("class", "icon-desc")
            parent.remove(p_desc)
            td_desc.append(p_desc)

        if intro_p is not None:
            # Keep intro paragraph ABOVE the icon-legend table
            insert_pos = list(parent).index(intro_p) + 1
            parent.insert(insert_pos, table_el)
            parent.remove(fig)
        else:
            insert_pos = list(parent).index(fig)
            parent.insert(insert_pos, table_el)
            parent.remove(fig)

        unstacked += n_icons

    return unstacked


def tag_small_icon_figures(zin: zipfile.ZipFile, html_name: str, body) -> int:
    """Mark standalone small square margin-icon figures (<= 145px) for compact inline display."""
    html_dir = posixpath.dirname(html_name)
    tagged = 0
    for fig in body.findall(f".//{{{XHTML_NS}}}figure"):
        if fig.find(f".//{{{XHTML_NS}}}figcaption") is not None:
            continue
        imgs = fig.findall(f".//{{{XHTML_NS}}}img")
        if len(imgs) != 1:
            continue
        src = (imgs[0].get("src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        zip_img_path = posixpath.normpath(posixpath.join(html_dir, src)) if html_dir else posixpath.normpath(src)
        if zip_img_path not in zin.namelist():
            continue
        w, h = _sniff_img_dims(zin.read(zip_img_path))
        if 20 <= w <= 145 and 20 <= h <= 145:
            existing_cls = (fig.get("class") or "").strip()
            if "icon-figure" not in existing_cls.split():
                fig.set("class", f"{existing_cls} icon-figure".strip())
                tagged += 1
    return tagged


def polish_epub(
    epub_path: str,
    css_only: bool = False,
    profile: str = "auto",
    source_path: str | None = None,
    tone_style: str = DEFAULT_TONE_STYLE,
    is_bilingual: bool | None = None,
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
        "false_headings_demoted": 0,
        "double_bullets_cleaned": 0,
        "lists_normalized": {
            "ul_paren_to_ol": 0,
            "ol_manual_num_stripped": 0,
            "li_symbol_stripped": 0,
            "p_square_to_ul_groups": 0,
            "p_square_to_ul_items": 0,
            "p_rparen_to_dot": 0,
            "css_list_rules_fixed": 0,
        },
        "symbol_garbage_removed": 0,
        "icon_legend_unstacked": 0,
        "small_icons_styled": 0,
        "micro_typography": {"nfc_normalized": 0, "tones_normalized": 0, "punct_spaces_fixed": 0, "nbsp_bound": 0},
        "inline_colors_cleaned": 0,
        "css_colors_cleaned": 0,
        "css_ast_stats": {
            "colors_cleaned": 0,
            "traps_cleaned": 0,
            "line_heights_unlocked": 0,
            "font_sizes_unlocked": 0,
            "widths_unlocked": 0,
        },
        "foundation_css_path": None,
        "foundation_links_ensured": 0,
        "html_lang_fixed": 0,
        "html_title_fixed": 0,
        "incomplete_font_faces_stripped": 0,
    }

    with zipfile.ZipFile(epub_path, "r") as zin:
        validate_zip_members(zin)
        namelist = zin.namelist()
        html_names = sorted([n for n in namelist if n.endswith((".xhtml", ".html", ".htm"))])
        parsed_html = {}

        toc_anchor_ids: set[str] = set()
        for n_toc in namelist:
            if n_toc.lower().endswith((".ncx", "nav.xhtml")):
                raw_toc_txt = zin.read(n_toc).decode("utf-8", errors="ignore")
                for m_id in re.findall(r"#([A-Za-z0-9_.:-]+)", raw_toc_txt):
                    toc_anchor_ids.add(m_id)

        for name in html_names:
            root = parse_xml_safe(zin.read(name))
            parsed_html[name] = root

        resolved_profile = detect_book_profile(list(parsed_html.values())) if profile == "auto" else profile
        summary["resolved_profile"] = resolved_profile

        retail_structured = _is_structured_retail_epub(list(parsed_html.values()))
        summary["retail_structured"] = retail_structured
        skip_pdf_reflow = css_only or retail_structured
        editorial_css = build_foundation_css(resolved_profile, preserve_publisher_layout=skip_pdf_reflow)

        if source_path:
            restored = restore_flattened_lists(parsed_html, source_path)
            summary["lists_restored"] = restored["lists_restored"]
            summary["li_items_restored"] = restored["li_items_restored"]

        css_names = sorted([n for n in namelist if n.endswith(".css")])
        opf_path = find_opf_path(zin)
        foundation_css_path = resolve_foundation_css_path(opf_path, css_names)
        summary["foundation_css_path"] = foundation_css_path

        font_report = inspect_epub_embedded_fonts(zin)
        bad_font_basenames = {os.path.basename(f["file"]) for f in font_report["incomplete_fonts"]}

        updated = {}
        extra_files: dict[str, bytes] = {}
        for name in html_names:
            root = parsed_html[name]
            san = sanitize_xhtml_tree(root)
            for k, v in san.items():
                summary["sanitized"][k] += v

            summary["inline_colors_cleaned"] += clean_hardcoded_theme_colors(root)
            body = root.find("./x:body", namespaces=NS)

            if not skip_pdf_reflow and body is not None and not _is_frontmatter_file(name):
                is_last_content = (name == html_names[-1])
                summary["dropcaps_healed"] += heal_dropcaps(body)
                summary["dropcaps_healed"] += heal_chopped_list_splits(body)
                summary["mid_br_fixed"] += fix_mid_br(body, is_last_content)
                summary["split_paragraphs_merged"] += merge_split_paragraphs(body)
                summary["lists_split"] += split_lists_and_glossary(body, is_last_content)
                sc = style_subheadings_and_callouts(body, is_last_content)
                summary["subheadings"] += sc["subheadings"]
                summary["callouts"] += sc["callouts"]

            elif not css_only and body is not None:
                # Even in retail/structured EPUBs, split pathological <br/> mega-blobs
                # (e.g., 194-line Index blocks stuffed into one <p>) into clean paragraphs.
                for p_el in list(body.findall(f".//{{{XHTML_NS}}}p")):
                    if is_code_element(p_el):
                        continue
                    brs = p_el.findall(f".//{{{XHTML_NS}}}br")
                    full_txt = " ".join("".join(p_el.itertext()).split()).strip()
                    if len(brs) < 4 or len(full_txt) < 500:
                        continue
                    parent = p_el.getparent()
                    if parent is None:
                        continue
                    chunks: list[str] = []
                    buf: list[str] = []
                    if p_el.text:
                        buf.append(p_el.text)
                    for child in p_el:
                        if localname(child) == "br":
                            line = " ".join("".join(buf).split()).strip()
                            if line:
                                chunks.append(line)
                            buf = [child.tail or ""]
                        else:
                            buf.append("".join(child.itertext()))
                            if child.tail:
                                buf.append(child.tail)
                    last_line = " ".join("".join(buf).split()).strip()
                    if last_line:
                        chunks.append(last_line)
                    if len(chunks) < 2:
                        continue
                    insert_at = list(parent).index(p_el)
                    p_cls = p_el.get("class")
                    for idx_c, chunk in enumerate(chunks):
                        new_p = etree.Element(f"{{{XHTML_NS}}}p")
                        if p_cls:
                            new_p.set("class", p_cls)
                        new_p.text = chunk
                        parent.insert(insert_at + idx_c, new_p)
                    parent.remove(p_el)
                    summary["lists_split"] += len(chunks) - 1

            if not css_only and body is not None:
                summary["false_headings_demoted"] += demote_false_headings(body, toc_anchor_ids)
                summary["double_bullets_cleaned"] += clean_double_list_bullets(body)
                if "nav" not in name.lower() and "toc" not in name.lower():
                    ln_stats = normalize_list_structures(body)
                    for k_ln, v_ln in ln_stats.items():
                        summary["lists_normalized"][k_ln] += v_ln
                summary["symbol_garbage_removed"] += strip_symbol_font_garbage(body)
                summary["symbol_garbage_removed"] += clean_ocr_quote_gibberish(body)
                summary["symbol_garbage_removed"] += clean_ocr_stutter_doubles(body)
                summary["dropcaps_healed"] += heal_split_dropcap_spaces(body)
                summary["split_paragraphs_merged"] += merge_split_headings(body)
                summary["split_paragraphs_merged"] += rejoin_ellipsis_splits(body)
                summary["lists_split"] += heal_malformed_list_nesting(body)
                lst_stats = heal_ocr_list_structures(body)
                summary["lists_split"] += (
                    lst_stats["li_merged"]
                    + lst_stats["p_list_merged"]
                    + lst_stats["single_lists_unwrapped"]
                    + lst_stats["topic_runs_normalized"]
                )
                summary["icon_legend_unstacked"] += unstack_icon_legend_strips(zin, name, body, extra_files)
                summary["small_icons_styled"] += tag_small_icon_figures(zin, name, body)

            micro = polish_vi_microtypography(root, is_bilingual=is_bilingual, tone_style=tone_style)
            for k, v in micro.items():
                summary["micro_typography"][k] += v

            link_stats = ensure_xhtml_links_foundation(root, name, foundation_css_path)
            summary["foundation_links_ensured"] += link_stats["link_added_or_moved"]
            summary["html_lang_fixed"] += link_stats["lang_fixed"]
            summary["html_title_fixed"] += link_stats["title_fixed"]

            updated[name] = etree.tostring(root, encoding="utf-8", xml_declaration=True)

        for name in css_names:
            if name == foundation_css_path:
                continue
            if name.endswith("page_styles.css"):
                updated[name] = PAGE_CSS.encode("utf-8")
            else:
                raw_css = zin.read(name).decode("utf-8", errors="ignore")
                cleaned_css, ast_stats = sanitize_publisher_css(raw_css)
                cleaned_css, list_css_fixes = clean_list_css_negative_indents(cleaned_css)
                summary["lists_normalized"]["css_list_rules_fixed"] += list_css_fixes
                for sk in summary["css_ast_stats"]:
                    summary["css_ast_stats"][sk] += ast_stats.get(sk, 0)
                if ast_stats.get("colors_cleaned", 0) > 0:
                    summary["css_colors_cleaned"] += 1
                cleaned_css, ff_stripped = strip_incomplete_font_faces(
                    cleaned_css, bad_font_basenames, css_path=name, epub_namelist=set(namelist)
                )
                summary["incomplete_font_faces_stripped"] += ff_stripped
                cleaned_css, dangling_removed = strip_dangling_css_urls(
                    cleaned_css, css_path=name, epub_namelist=set(namelist)
                )
                summary["css_ast_stats"]["traps_cleaned"] += dangling_removed
                updated[name] = cleaned_css.encode("utf-8")

        updated[foundation_css_path] = editorial_css.encode("utf-8")

        # Register design101-foundation.css, EPUB 3.x svg properties, and sliced icon PNGs inside the OPF manifest
        if opf_path and opf_path in namelist:
            opf_bytes = zin.read(opf_path)
            opf_bytes, opf_mod = ensure_foundation_in_opf(opf_bytes, opf_path, foundation_css_path)
            opf_ns = "http://www.idpf.org/2007/opf"
            opf_dir = posixpath.dirname(opf_path)
            opf_root = parse_xml_safe(opf_bytes)
            opf_tree_mod = False
            manifest_el = opf_root.find(f"{{{opf_ns}}}manifest")
            if manifest_el is not None:
                if (opf_root.get("version") or "").strip().startswith("3"):
                    svg_docs = {
                        hname
                        for hname, hroot in parsed_html.items()
                        if any(isinstance(e.tag, str) and localname(e).lower() == "svg" for e in hroot.iter())
                    }
                    if svg_docs:
                        for it in manifest_el:
                            if not isinstance(it.tag, str) or localname(it).lower() != "item":
                                continue
                            href = (it.get("href") or "").strip()
                            norm_h = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
                            if norm_h in svg_docs:
                                props = (it.get("properties") or "").split()
                                if "svg" not in props:
                                    props.append("svg")
                                    it.set("properties", " ".join(props))
                                    opf_tree_mod = True
                if extra_files:
                    existing_hrefs = {it.get("href") for it in manifest_el}
                    existing_ids = {it.get("id") for it in manifest_el}
                    for e_idx, new_zip_path in enumerate(sorted(extra_files.keys()), start=1):
                        rel_href = posixpath.relpath(new_zip_path, opf_dir) if opf_dir else new_zip_path
                        if rel_href in existing_hrefs:
                            continue
                        item_id = f"icon_slice_{e_idx}"
                        while item_id in existing_ids:
                            e_idx += 1
                            item_id = f"icon_slice_{e_idx}"
                        existing_ids.add(item_id)
                        it = etree.SubElement(manifest_el, f"{{{opf_ns}}}item")
                        it.set("id", item_id)
                        it.set("href", rel_href)
                        it.set("media-type", "image/png")
                        opf_tree_mod = True
            if opf_tree_mod:
                opf_bytes = etree.tostring(opf_root, encoding="utf-8", xml_declaration=True, pretty_print=True)
                opf_mod = True
            if opf_mod:
                updated[opf_path] = opf_bytes

        written_names: set[str] = set()
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            # W3C EPUB conformance: mimetype MUST be the first entry and stored uncompressed.
            if "mimetype" in namelist:
                zout.writestr("mimetype", zin.read("mimetype"), compress_type=zipfile.ZIP_STORED)
                written_names.add("mimetype")
            for item in zin.infolist():
                if item.filename in written_names:
                    continue
                if item.filename in updated:
                    zout.writestr(item.filename, updated[item.filename], compress_type=zipfile.ZIP_DEFLATED)
                else:
                    zout.writestr(item, zin.read(item.filename))
                written_names.add(item.filename)
            for new_name, payload in extra_files.items():
                if new_name not in written_names:
                    zout.writestr(new_name, payload, compress_type=zipfile.ZIP_DEFLATED)
                    written_names.add(new_name)
            for new_name, payload in updated.items():
                if new_name not in written_names:
                    zout.writestr(new_name, payload, compress_type=zipfile.ZIP_DEFLATED)
                    written_names.add(new_name)

    shutil.move(tmp_path, epub_path)
    return summary


def clean_ocr_heading_artifacts(root) -> int:
    """Clean generic OCR artifacts in headings/TOC labels (e.g., 'Part |' -> 'Part I',
    'Part Il' -> 'Part II', 'Part lV' -> 'Part IV', leading '_ ' / '| - ' / stray ' _ ')."""
    fixed = 0
    part_fixes = [
        (re.compile(r"\bPart\s+\|(?=\s|$)"), "Part I"),
        (re.compile(r"\bPart\s+Il(?=\s|$)"), "Part II"),
        (re.compile(r"\bPart\s+Ii(?=\s|$)"), "Part III"),
        (re.compile(r"\bPart\s+lV(?=\s|$)"), "Part IV"),
    ]
    lead_junk_re = re.compile(r"^[ \t]*(?:\|\s*-\s*|_\s+|©\s+)")
    mid_underscore_re = re.compile(r"(?<=\w)\s+_\s+(?=\w)")

    for el in root.iter():
        tag = localname(el).lower() if isinstance(el.tag, str) else ""
        if tag not in ("h1", "h2", "h3", "h4", "a", "text"):
            continue
        if el.text:
            orig = el.text
            t = orig
            for pat, repl in part_fixes:
                t = pat.sub(repl, t)
            t = lead_junk_re.sub("", t)
            t = mid_underscore_re.sub(" ", t)
            if t != orig:
                el.text = t
                fixed += 1
    return fixed


def clean_source_epub(epub_path: str) -> dict:
    """Pre-translation source hygiene: strip OCR symbol/droplet junk paragraphs,
    broken OCR list-bullet prefixes, and OCR heading artifacts BEFORE translating in Calibre."""
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"EPUB not found: {epub_path}")
    tmp_path = epub_path + ".clean-source.tmp"
    summary = {
        "epub": epub_path,
        "mode": "clean_source",
        "files_processed": 0,
        "double_bullets_cleaned": 0,
        "lists_normalized": {
            "ul_paren_to_ol": 0,
            "ol_manual_num_stripped": 0,
            "li_symbol_stripped": 0,
            "p_square_to_ul_groups": 0,
            "p_square_to_ul_items": 0,
            "p_rparen_to_dot": 0,
            "css_list_rules_fixed": 0,
        },
        "symbol_garbage_removed": 0,
        "headings_cleaned": 0,
    }
    with zipfile.ZipFile(epub_path, "r") as zin, zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
        namelist = zin.namelist()
        written: set[str] = set()
        if "mimetype" in namelist:
            zout.writestr("mimetype", zin.read("mimetype"), compress_type=zipfile.ZIP_STORED)
            written.add("mimetype")
        for info in zin.infolist():
            if info.filename in written:
                continue
            data = zin.read(info.filename)
            if info.filename.lower().endswith((".xhtml", ".html", ".htm", ".ncx")):
                try:
                    root = parse_xml_safe(data)
                    if info.filename.lower().endswith((".xhtml", ".html", ".htm")):
                        body = root.find("./x:body", namespaces=NS)
                        if body is not None:
                            summary["double_bullets_cleaned"] += clean_double_list_bullets(body)
                            if "nav" not in info.filename.lower() and "toc" not in info.filename.lower():
                                ln_stats = normalize_list_structures(body)
                                for k_ln, v_ln in ln_stats.items():
                                    summary["lists_normalized"][k_ln] += v_ln
                            summary["symbol_garbage_removed"] += strip_symbol_font_garbage(body)
                    summary["headings_cleaned"] += clean_ocr_heading_artifacts(root)
                    data = etree.tostring(root, encoding="utf-8", xml_declaration=True)
                    summary["files_processed"] += 1
                except Exception:
                    pass
                zout.writestr(info.filename, data, compress_type=zipfile.ZIP_DEFLATED)
            elif info.filename.lower().endswith(".css"):
                try:
                    raw_css = data.decode("utf-8", errors="ignore")
                    cleaned_css, list_css_fixes = clean_list_css_negative_indents(raw_css)
                    summary["lists_normalized"]["css_list_rules_fixed"] += list_css_fixes
                    if list_css_fixes > 0:
                        data = cleaned_css.encode("utf-8")
                except Exception:
                    pass
                zout.writestr(info.filename, data, compress_type=zipfile.ZIP_DEFLATED)
            else:
                zout.writestr(info, data)
            written.add(info.filename)
    shutil.move(tmp_path, epub_path)
    return summary


def main():
    parser = argparse.ArgumentParser(description="Sanitize and polish Vietnamese EPUB typography with Design 101 laws.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--clean-source", action="store_true", help="Pre-translation OCR source cleanup only (junk paragraphs, broken list bullets, heading artifacts) without injecting Vietnamese CSS.")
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

    if args.clean_source:
        res = clean_source_epub(args.epub_path)
    else:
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
