"""Blitz + Readium CSS foundation and CSS AST sanitizer for Design 101 Vietnamese EPUBs.

100% offline. Uses Calibre's bundled css_parser for safe CSS AST sanitization so
publisher stylesheets cannot override Vietnamese diacritic safety, Dark/Sepia themes,
or reader user-settings sliders on Apple Books and Boox E-ink devices.
"""

from __future__ import annotations

import logging
import posixpath
import re
from lxml import etree

from kit.security import XHTML_NS, localname, parse_xml_safe

try:
    import css_parser  # type: ignore

    css_parser.log.setLevel(logging.CRITICAL)
    HAS_CSS_PARSER = True
except Exception:
    css_parser = None
    HAS_CSS_PARSER = False

OPF_NS = "http://www.idpf.org/2007/opf"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"

FOUNDATION_CSS_FILENAME = "design101-foundation.css"
FOUNDATION_MANIFEST_ID = "design101-foundation-css"
EDITORIAL_MARKER_V3 = "/* Editorial Design 101 - Blitz+Readium Foundation v3 */"
EDITORIAL_END_MARKER_V3 = "/* End Editorial Design 101 Foundation v3 */"
EDITORIAL_MARKER_V2 = "/* Editorial Design 101 - ebook-vn-studio v2 */"
EDITORIAL_END_MARKER_V2 = "/* End Editorial Design 101 */"
EDITORIAL_MARKER_V1 = "/* Editorial Vietnamese Ebook Typography */"

NAMED_DARK_NEUTRALS = frozenset({"black"})
NAMED_LIGHT_NEUTRALS = frozenset(
    {
        "white",
        "snow",
        "ivory",
        "ghostwhite",
        "whitesmoke",
        "floralwhite",
        "seashell",
        "oldlace",
        "linen",
    }
)

HEADING_OR_SPECIAL_RE = re.compile(
    r"(?:^|[\s>+~,(])(?:h[1-6]|figcaption|caption|code|pre|samp|kbd|var|tt|sup|sub|small|nav)(?:$|[\s.#:\[>+~,])|\.toc-|\bheading_",
    re.IGNORECASE,
)
NARROW_BLOCK_RE = re.compile(
    r"(?:^|[\s>+~,(])(?:blockquote|td|th|aside)(?:$|[\s.#:\[>+~,])|\.callout-box\b",
    re.IGNORECASE,
)
PROSE_FONT_LOCK_RE = re.compile(
    r"(?:^|[\s>+~,(])(?:html|body|p|div|li|span)(?:$|[\s.#:\[>+~,])",
    re.IGNORECASE,
)


def _rgb_to_luminance_and_sat(r: int, g: int, b: int) -> tuple[float, float]:
    rn, gn, bn = max(0, min(255, r)) / 255.0, max(0, min(255, g)) / 255.0, max(0, min(255, b)) / 255.0
    lum = 0.2126 * rn + 0.7152 * gn + 0.0722 * bn
    cmax = max(rn, gn, bn)
    cmin = min(rn, gn, bn)
    sat = 0.0 if cmax == 0 else (cmax - cmin) / cmax
    return lum, sat


def parse_css_color_rgb(val: str) -> tuple[int, int, int] | None:
    """Parse hex or rgb()/rgba() color tokens into (r, g, b) or None."""
    cleaned = re.sub(r"\s*!important\s*$", "", (val or "").strip().lower())
    if not cleaned or cleaned in ("inherit", "initial", "unset", "currentcolor", "transparent", "none"):
        return None
    if cleaned in NAMED_DARK_NEUTRALS:
        return (0, 0, 0)
    if cleaned in NAMED_LIGHT_NEUTRALS:
        return (255, 255, 255)

    m_hex = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})", cleaned)
    if m_hex:
        hx = m_hex.group(1)
        if len(hx) in (3, 4):
            return (int(hx[0] * 2, 16), int(hx[1] * 2, 16), int(hx[2] * 2, 16))
        return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

    m_rgb = re.fullmatch(
        r"rgba?\(\s*([0-9.]+%?)\s*[,\s]\s*([0-9.]+%?)\s*[,\s]\s*([0-9.]+%?)(?:\s*[,/]\s*([0-9.]+%?))?\s*\)",
        cleaned,
    )
    if m_rgb:
        alpha_raw = m_rgb.group(4)
        if alpha_raw is not None:
            alpha = float(alpha_raw[:-1]) / 100.0 if alpha_raw.endswith("%") else float(alpha_raw)
            if alpha < 0.75:
                return None

        def _ch(tok: str) -> int:
            if tok.endswith("%"):
                return int(round(float(tok[:-1]) * 2.55))
            return int(round(float(tok)))

        return (_ch(m_rgb.group(1)), _ch(m_rgb.group(2)), _ch(m_rgb.group(3)))

    return None


def is_dark_neutral_color(val: str) -> bool:
    """True for hardcoded black/near-black neutral text colors (including InDesign #231f20, #333)."""
    rgb = parse_css_color_rgb(val)
    if rgb is None:
        return False
    lum, sat = _rgb_to_luminance_and_sat(*rgb)
    # Preserve mid-gray bilingual text (#888888 has lum ~ 0.53) and colored accents.
    return lum <= 0.22 and sat <= 0.18


def is_light_neutral_color(val: str) -> bool:
    """True for hardcoded white/near-white opaque backgrounds that blind readers in Dark/Sepia mode."""
    rgb = parse_css_color_rgb(val)
    if rgb is None:
        return False
    lum, sat = _rgb_to_luminance_and_sat(*rgb)
    return lum >= 0.90 and sat <= 0.10


def is_crushing_prose_line_height(val: str, has_important: bool = False) -> bool:
    """True if a publisher line-height crushes Vietnamese 2-layer diacritics or locks reader sliders."""
    cleaned = re.sub(r"\s*!important\s*$", "", (val or "").strip().lower())
    if not cleaned or cleaned in ("inherit", "normal", "unset"):
        return False
    if has_important:
        return True
    m_unitless = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)", cleaned)
    if m_unitless:
        return float(m_unitless.group(1)) < 1.38
    m_em = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(em|rem)", cleaned)
    if m_em:
        return float(m_em.group(1)) < 1.38
    m_pct = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)%", cleaned)
    if m_pct:
        return float(m_pct.group(1)) < 138.0
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(pt|px|cm|mm|in)", cleaned):
        return True
    return False


def is_fixed_prose_font_size(val: str, has_important: bool = False) -> bool:
    """True if font-size uses fixed pt/px units or !important that locks user font scaling."""
    cleaned = re.sub(r"\s*!important\s*$", "", (val or "").strip().lower())
    if has_important:
        return True
    return bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(pt|px|cm|mm|in)", cleaned))


def is_overflowing_fixed_width(val: str) -> bool:
    """True if a fixed width exceeds comfortable 6-inch E-ink portrait bounds."""
    cleaned = re.sub(r"\s*!important\s*$", "", (val or "").strip().lower())
    m_px = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)px", cleaned)
    if m_px and float(m_px.group(1)) > 300.0:
        return True
    m_pt = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)pt", cleaned)
    if m_pt and float(m_pt.group(1)) > 225.0:
        return True
    return False


def is_negative_letter_spacing(val: str) -> bool:
    cleaned = re.sub(r"\s*!important\s*$", "", (val or "").strip().lower())
    return bool(re.match(r"^-[0-9.]+", cleaned))


def _strip_legacy_editorial_blocks(css_text: str) -> str:
    """Remove previously injected v1, v2, or v3 editorial blocks for clean idempotency."""
    out = css_text
    for start_m, end_m in (
        (EDITORIAL_MARKER_V3, EDITORIAL_END_MARKER_V3),
        (EDITORIAL_MARKER_V2, EDITORIAL_END_MARKER_V2),
    ):
        if start_m in out and end_m in out:
            pat = re.escape(start_m) + r".*?" + re.escape(end_m) + r"\s*"
            out = re.sub(pat, "", out, flags=re.DOTALL)
    if EDITORIAL_MARKER_V1 in out:
        idx = out.find(EDITORIAL_MARKER_V1)
        out = out[:idx]
    return out.rstrip()


def _sanitize_style_rule(rule, stats: dict) -> bool:
    """Mutate a css_parser CSSStyleRule in place, removing publisher traps. Returns True if modified."""
    sel_txt = (rule.selectorText or "").strip()
    is_special = bool(HEADING_OR_SPECIAL_RE.search(sel_txt))
    is_narrow = bool(NARROW_BLOCK_RE.search(sel_txt))
    is_prose_target = bool(PROSE_FONT_LOCK_RE.search(sel_txt)) and not is_special
    is_heading_s4a = "heading_s4a" in sel_txt

    to_remove: list[str] = []
    for prop in list(rule.style):
        pname = prop.name.strip().lower()
        pval = prop.value.strip()
        prio = bool((prop.priority or "").strip())

        if pname == "color" and is_dark_neutral_color(pval):
            to_remove.append(prop.name)
            stats["colors_cleaned"] += 1
        elif pname in ("background", "background-color") and is_light_neutral_color(pval):
            to_remove.append(prop.name)
            stats["colors_cleaned"] += 1
        elif pname in ("transform", "-webkit-transform") and "skewx(" in pval.lower():
            to_remove.append(prop.name)
            stats["traps_cleaned"] += 1
        elif pname == "letter-spacing" and is_negative_letter_spacing(pval) and not is_special:
            to_remove.append(prop.name)
            stats["traps_cleaned"] += 1
        elif pname == "text-transform" and pval.lower() == "uppercase" and is_prose_target and not is_heading_s4a:
            to_remove.append(prop.name)
            stats["traps_cleaned"] += 1
        elif pname == "line-height" and is_prose_target and is_crushing_prose_line_height(pval, has_important=prio):
            to_remove.append(prop.name)
            stats["line_heights_unlocked"] += 1
        elif pname == "font-size" and is_prose_target and is_fixed_prose_font_size(pval, has_important=prio):
            to_remove.append(prop.name)
            stats["font_sizes_unlocked"] += 1
        elif pname == "font-family" and sel_txt.lower() in ("body", ".calibre", "body.calibre") and pval.lower() in ("serif", "sans-serif"):
            to_remove.append(prop.name)
            stats["font_sizes_unlocked"] += 1
        elif pname == "font-size" and re.fullmatch(r"0\.[567]\d*em", pval.lower()) and not any(
            k in sel_txt.lower() for k in ("sup", "sub")
        ):
            # Unlock tiny Calibre 0.75em table/caption rules so Design 101 0.92em/0.86em wins on E-ink.
            to_remove.append(prop.name)
            stats["font_sizes_unlocked"] += 1
        elif pname == "text-align" and is_narrow and pval.lower() == "justify":
            to_remove.append(prop.name)
            stats["traps_cleaned"] += 1
        elif pname in ("width", "min-width") and is_overflowing_fixed_width(pval):
            to_remove.append(prop.name)
            stats["widths_unlocked"] += 1

    if not to_remove:
        return False
    for name in to_remove:
        rule.style.removeProperty(name)
    return True


def _regex_fallback_clean_css(css_text: str) -> tuple[str, dict]:
    """Regex fallback if a publisher CSS file cannot be parsed by css_parser."""
    stats = {
        "colors_cleaned": 0,
        "traps_cleaned": 0,
        "line_heights_unlocked": 0,
        "font_sizes_unlocked": 0,
        "widths_unlocked": 0,
        "parser_used": "regex_fallback",
    }
    out = re.sub(
        r"(?i)\bcolor\s*:\s*(?:#000000|#000|#111111|#111|#222222|#222|#333333|#333|#231f20|#1a1a1a|black|rgb\(\s*[0-5]?\d\s*,\s*[0-5]?\d\s*,\s*[0-5]?\d\s*\))(?:\s*!important)?\s*;?",
        "",
        css_text,
    )
    out2 = re.sub(
        r"(?i)\bbackground(?:-color)?\s*:\s*(?:#ffffff|#fff|#fefefe|#fafafa|#f5f5f5|white|rgb\(\s*2[45]\d\s*,\s*2[45]\d\s*,\s*2[45]\d\s*\))(?:\s*!important)?\s*;?",
        "",
        out,
    )
    if out2 != css_text:
        stats["colors_cleaned"] += 1
    out3 = re.sub(r"(?i)(?:-webkit-)?transform\s*:\s*[^;{}]*skewX\([^)]*\)[^;{}]*;?", "", out2)
    out4 = re.sub(r"(?i)\bletter-spacing\s*:\s*-\d+(?:\.\d+)?(?:px|em|rem|pt)(?:\s*!important)?\s*;?", "", out3)
    if out4 != out2:
        stats["traps_cleaned"] += 1
    return out4, stats


def sanitize_publisher_css(css_text: str) -> tuple[str, dict]:
    """Strip legacy injected blocks and sanitize publisher layout traps via CSS AST."""
    base = _strip_legacy_editorial_blocks(css_text)
    if not base.strip():
        return "", {
            "colors_cleaned": 0,
            "traps_cleaned": 0,
            "line_heights_unlocked": 0,
            "font_sizes_unlocked": 0,
            "widths_unlocked": 0,
            "parser_used": "empty",
        }

    if not HAS_CSS_PARSER:
        return _regex_fallback_clean_css(base)

    stats = {
        "colors_cleaned": 0,
        "traps_cleaned": 0,
        "line_heights_unlocked": 0,
        "font_sizes_unlocked": 0,
        "widths_unlocked": 0,
        "parser_used": "css_parser",
    }
    try:
        sheet = css_parser.parseString(base, validate=False)
        changed = False
        for rule in sheet.cssRules:
            if rule.type == rule.STYLE_RULE:
                if _sanitize_style_rule(rule, stats):
                    changed = True
            elif rule.type == rule.MEDIA_RULE:
                for sub in rule.cssRules:
                    if sub.type == sub.STYLE_RULE and _sanitize_style_rule(sub, stats):
                        changed = True
        if not changed:
            return base, stats
        serialized = sheet.cssText
        out_str = serialized.decode("utf-8", errors="ignore") if isinstance(serialized, bytes) else str(serialized)
        return out_str, stats
    except Exception:
        return _regex_fallback_clean_css(base)


def build_foundation_css(resolved_profile: str, preserve_publisher_layout: bool = False) -> str:
    """Build Blitz + Readium + Design 101 v3 Vietnamese editorial stylesheet.

    Design principles:
    - Blitz: Safe cross-reader reset, sup/sub line-height: 0, multi-prefix hyphenation control,
      line-height inherited from body so reader sliders work on Apple Books, Boox & KOReader.
    - Readium: Zero opaque black/white color traps, currentColor + translucent borders,
      prefers-color-scheme dark calibration, no forced body font-family or side margins.
    - Design 101 Vietnamese: 1.25 modular heading scale, >=2.5x Gestalt proximity,
      fiction vs nonfiction rhythm, 1.65 diacritic line-height floor, anti-river narrow blocks.
    """
    blitz_readium_base = """/* Layer 1: Blitz Cross-Reader Reset & Readium User-Settings Safety */
article, aside, figcaption, figure, footer, header, main, nav, section {
  display: block;
}
html {
  -webkit-text-size-adjust: 100%;
}
body, body.calibre {
  line-height: 1.65;
  widows: 2;
  orphans: 2;
  overflow-wrap: break-word;
  word-wrap: break-word;
}
h1, h2, h3, h4, h5, h6, p, li, a, td, th, blockquote {
  overflow-wrap: break-word;
  word-wrap: break-word;
}
[hidden], nav[hidden], nav.guidelist {
  display: none !important;
}
sup, sub {
  font-size: 0.75em;
  line-height: 0;
  position: relative;
  vertical-align: baseline;
}
sup {
  top: -0.45em;
}
sub {
  bottom: -0.25em;
}
img, svg {
  max-width: 100%;
  height: auto;
}
hr {
  border: 0;
  border-top: 1px solid currentColor;
  opacity: 0.28;
  width: 32%;
  margin: 1.5em auto;
}
figure, .figure-block {
  page-break-inside: avoid;
  break-inside: avoid;
  margin: 1.1em auto;
  text-align: center;
}
figcaption, figcaption p, p.caption {
  font-size: 0.86em;
  line-height: 1.45;
  opacity: 0.84;
  margin: 0.35em 0 0.9em 0;
  text-align: center;
  hyphens: none;
  -webkit-hyphens: none;
  -epub-hyphens: none;
}"""

    shared_editorial_tail = """/* Layer 2: Anti-River, Emphasis Discipline, Tables, TOC & Code Guard */
table {
  border-collapse: collapse;
  width: 100%;
  max-width: 100%;
  margin: 1em 0;
  font-size: 0.92em;
}
th, td {
  border: 1px solid rgba(127, 127, 127, 0.28);
  padding: 0.42em 0.58em;
  vertical-align: top;
}
table.icon-legend {
  border-collapse: collapse;
  border: none;
  width: 100%;
  margin: 0.7em 0 1em 0;
}
table.icon-legend tr, table.icon-legend td {
  border: none;
  background: transparent;
  vertical-align: top;
}
table.icon-legend td.icon-cell {
  width: 56px;
  padding: 0.35em 0.65em 0.85em 0;
  text-align: center;
}
table.icon-legend td.icon-cell img {
  width: 48px;
  max-width: 48px !important;
  height: auto;
  display: block;
  margin: 0 auto;
}
table.icon-legend td.icon-desc {
  padding: 0.25em 0 0.85em 0;
  text-align: left;
}
table.icon-legend td.icon-desc p {
  margin: 0;
  line-height: inherit;
}
figure.icon-figure {
  margin: 0.55em 0 0.22em 0;
  text-align: left;
}
figure.icon-figure img {
  max-width: 56px !important;
  width: auto;
  height: auto;
  margin: 0 !important;
  display: inline-block;
}
blockquote, blockquote p, th, td, td p, th p, aside, aside p, p.callout-box {
  text-align: left;
  hyphens: none;
  -webkit-hyphens: none;
  -epub-hyphens: none;
}
h1, h2, h3, h4, h5, h6 {
  hyphens: none;
  -webkit-hyphens: none;
  -epub-hyphens: none;
  page-break-after: avoid;
  break-after: avoid;
}
body p u, body li u, body blockquote u {
  text-decoration: none;
  font-style: italic;
}
body p:not(.heading_s4a), body li, body blockquote {
  text-transform: none;
  letter-spacing: normal;
}
nav#toc ol, nav[role="doc-toc"] ol, ol.toc-root, ol.toc-sublist {
  list-style: none;
  margin: 0;
  padding-left: 0;
  page-break-before: auto;
  break-before: auto;
  page-break-inside: auto;
  break-inside: auto;
}
ol.toc-sublist, nav#toc ol ol {
  padding-left: 1.15em;
  margin-top: 0.18em;
}
nav#toc a, ol.toc-root a {
  text-decoration: none;
  color: inherit;
}
nav ol li.toc-part, ol.toc-root li.toc-part, li.toc-part {
  list-style: none;
  margin: 1.35em 0 0.35em 0;
  padding-top: 0.55em;
  border-top: 1px solid rgba(127, 127, 127, 0.28);
  font-size: 1.06em;
  font-weight: 700;
  line-height: 1.32;
  page-break-inside: auto;
  break-inside: auto;
  page-break-after: auto;
  break-after: auto;
}
nav ol li.toc-chap, ol.toc-root li.toc-chap, li.toc-chap {
  list-style: none;
  margin: 0.68em 0 0.22em 0;
  font-size: 0.98em;
  font-weight: 700;
  line-height: 1.38;
  page-break-inside: auto;
  break-inside: auto;
  page-break-after: auto;
  break-after: auto;
}
li.toc-part > a, li.toc-chap > a {
  display: block;
  page-break-after: avoid;
  break-after: avoid;
}
nav ol li.toc-sec, ol.toc-root li.toc-sec, li.toc-sec, li.toc-head-1 {
  list-style: none;
  margin: 0.20em 0;
  font-size: 0.91em;
  font-weight: 400;
  line-height: 1.40;
  opacity: 0.90;
}
nav ol li.toc-subsec, ol.toc-root li.toc-subsec, li.toc-subsec, li.toc-head-2 {
  list-style: none;
  margin: 0.13em 0;
  font-size: 0.85em;
  font-weight: 400;
  line-height: 1.36;
  opacity: 0.74;
}
pre {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: monospace;
  font-size: 0.88em;
  line-height: 1.45;
  margin: 0.9em 0;
  padding: 0.65em 0.85em;
  border-left: 3px solid currentColor;
  page-break-inside: avoid;
  break-inside: avoid;
}
code, samp, kbd, var, tt {
  font-family: monospace;
  font-size: 0.92em;
}
@media (prefers-color-scheme: dark) {
  p.callout-box {
    background-color: rgba(255, 255, 255, 0.06);
  }
  th, td {
    border-color: rgba(255, 255, 255, 0.22);
  }
}"""

    if preserve_publisher_layout:
        return f"""{EDITORIAL_MARKER_V3}
/* Profile: {resolved_profile} (publisher-structured) */
{blitz_readium_base}
/* Layer 3: Design 101 Hierarchy (Publisher-Structured Respect Mode) */
h1, h2, h3, h4, h5, h6 {{
  line-height: 1.32;
}}
h1 {{
  font-size: 1.48em;
  font-weight: 700;
  margin: 1.4em 0 0.55em 0;
}}
h2 {{
  font-size: 1.22em;
  font-weight: 700;
  margin: 1.25em 0 0.42em 0;
}}
h3 {{
  font-size: 1.06em;
  font-weight: 600;
  margin: 1.05em 0 0.34em 0;
}}
h4, h5, h6 {{
  font-size: 0.98em;
  font-weight: 600;
  margin: 0.85em 0 0.25em 0;
}}
p.body-para, body p:not([class]) {{
  line-height: inherit;
  margin: 0 0 0.72em 0;
}}
p.quote-attrib {{
  font-family: inherit;
  font-size: 0.9em;
  font-weight: normal;
  font-style: italic;
  line-height: 1.45;
  opacity: 0.82;
  margin: 0.12em 0 1.1em 1.15em;
  text-align: left;
}}
p.quote-attrib + p.quote-attrib {{
  margin-top: -0.95em;
}}
blockquote.pull-quote {{
  margin: 0.9em 0 0.9em 0.5em;
  padding: 0.12em 0 0.12em 0.85em;
  border-left: 2px solid rgba(127, 127, 127, 0.45);
  font-style: italic;
}}
blockquote.pull-quote p {{
  margin: 0;
  font-style: italic;
  line-height: 1.58;
}}
p.toc-num {{
  font-family: inherit;
  font-size: 0.92em;
  font-weight: 600;
  opacity: 0.72;
  margin: 0.35em 0 0.1em 0;
}}
p.list-topic {{
  display: block;
  margin: 1.15em 0 0.38em 0;
  text-indent: 0;
  text-align: left;
  line-height: inherit;
  page-break-after: avoid;
  break-after: avoid;
}}
p.list-topic + ul, p.list-topic + ol {{
  margin-top: 0.25em;
}}
{shared_editorial_tail}
{EDITORIAL_END_MARKER_V3}
"""

    if resolved_profile == "fiction":
        rhythm_css = """/* Rhythm: Fiction (continuous book flow, Blitz line-height inheritance) */
p.body-para,
body p:not([class*="toc"]):not([class*="list-"]):not([class*="callout"]):not([class*="heading"]):not([class*="caption"]):not([class*="glossary"]) {
  display: block;
  margin: 0 0 0.16em 0;
  text-indent: 1.4em;
  line-height: inherit;
}
h1 + p, h2 + p, h3 + p, hr + p, blockquote + p, p.subheading + p, p.first-para {
  text-indent: 0;
}"""
    else:
        rhythm_css = """/* Rhythm: Non-Fiction (scannable open paragraphs, Blitz line-height inheritance) */
p.body-para,
body p:not([class*="toc"]):not([class*="list-"]):not([class*="callout"]):not([class*="heading"]):not([class*="caption"]):not([class*="glossary"]) {
  display: block;
  margin: 0 0 0.82em 0;
  text-indent: 0;
  line-height: inherit;
}"""

    return f"""{EDITORIAL_MARKER_V3}
/* Profile: {resolved_profile} */
{blitz_readium_base}
/* Layer 3: Design 101 Hierarchy (1.25 Scale) & Gestalt Proximity (>= 2.5x) */
h1, h1.heading_s4c, h1.heading_s4k, p.heading_s4c {{
  font-size: 1.55em;
  font-weight: 700;
  line-height: 1.26;
  margin: 1.65em 0 0.65em 0;
}}
h1.heading_s4a {{
  font-size: 0.88em;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  opacity: 0.75;
  margin: 1.8em 0 0.25em 0;
}}
h2 {{
  font-size: 1.28em;
  font-weight: 700;
  line-height: 1.30;
  margin: 1.5em 0 0.55em 0;
}}
h3, p.subheading {{
  display: block;
  font-size: 1.12em;
  font-weight: 600;
  line-height: 1.35;
  margin: 1.35em 0 0.45em 0;
}}
h4, h5, h6 {{
  font-size: 1.02em;
  font-weight: 600;
  line-height: 1.40;
  margin: 1.2em 0 0.4em 0;
}}
blockquote {{
  font-size: 0.95em;
  line-height: 1.58;
  margin: 1.1em 1.2em;
  padding: 0.1em 0 0.1em 0.9em;
  border-left: 2px solid currentColor;
  opacity: 0.92;
}}
{rhythm_css}
ul:not(.toc-root):not(.toc-sublist):not([class*="toc"]) {{
  list-style-type: disc;
  margin: 0.45em 0 0.55em 0;
  padding-left: 1.45em;
}}
ol:not(.toc-root):not(.toc-sublist):not([class*="toc"]) {{
  list-style-type: decimal;
  margin: 0.45em 0 0.55em 0;
  padding-left: 1.55em;
}}
ul:not([class*="toc"]) ul,
ol:not([class*="toc"]) ul {{
  list-style-type: circle;
  margin: 0.22em 0 0.28em 0;
  padding-left: 1.35em;
}}
ul:not([class*="toc"]) > li:not([class*="toc"]),
ol:not([class*="toc"]) > li:not([class*="toc"]) {{
  list-style-type: inherit;
  margin: 0.22em 0;
  margin-left: 0;
  padding-left: 0;
  text-indent: 0;
  line-height: inherit;
}}
p.list-bullet {{
  display: block;
  margin: 0.35em 0;
  padding-left: 1.35em;
  text-indent: -0.95em;
  line-height: inherit;
}}
p.list-subbullet {{
  display: block;
  margin: 0.28em 0;
  padding-left: 2.5em;
  text-indent: -1.0em;
  line-height: inherit;
}}
p.callout-box {{
  display: block;
  margin: 1.15em 0;
  padding: 0.7em 0.95em;
  border-left: 3px solid currentColor;
  background-color: rgba(127, 127, 127, 0.08);
  border-radius: 4px;
  line-height: inherit;
}}
p.glossary-item {{
  display: block;
  margin: 0.45em 0;
  line-height: inherit;
}}
{shared_editorial_tail}
{EDITORIAL_END_MARKER_V3}
"""


def find_opf_path(zf) -> str | None:
    """Resolve the OPF package path from META-INF/container.xml or fallback scan."""
    namelist = set(zf.namelist())
    if "META-INF/container.xml" in namelist:
        try:
            root = parse_xml_safe(zf.read("META-INF/container.xml"))
            rf = root.find(f".//{{{CONTAINER_NS}}}rootfile")
            if rf is not None:
                fp = (rf.get("full-path") or "").strip()
                if fp and fp in namelist:
                    return fp
        except Exception:
            pass
    for n in sorted(namelist):
        if n.lower().endswith(".opf"):
            return n
    return None


def resolve_foundation_css_path(opf_path: str | None, existing_css: list[str]) -> str:
    """Choose the canonical ZIP path for design101-foundation.css."""
    for c in existing_css:
        if posixpath.basename(c) == FOUNDATION_CSS_FILENAME:
            return c
    opf_dir = posixpath.dirname(opf_path) if opf_path else ""
    if existing_css:
        css_dirs = {posixpath.dirname(c) for c in existing_css if not c.endswith("page_styles.css")}
        if len(css_dirs) == 1:
            only_dir = next(iter(css_dirs))
            if not opf_dir or only_dir == opf_dir or only_dir.startswith(opf_dir + "/"):
                return posixpath.join(only_dir, FOUNDATION_CSS_FILENAME) if only_dir else FOUNDATION_CSS_FILENAME
    return posixpath.join(opf_dir, FOUNDATION_CSS_FILENAME) if opf_dir else FOUNDATION_CSS_FILENAME


def ensure_foundation_in_opf(opf_bytes: bytes, opf_path: str, foundation_css_path: str) -> tuple[bytes, bool]:
    """Register design101-foundation.css in OPF <manifest> if missing. Returns (bytes, modified)."""
    root = parse_xml_safe(opf_bytes)
    opf_dir = posixpath.dirname(opf_path)
    rel_href = posixpath.relpath(foundation_css_path, opf_dir) if opf_dir else foundation_css_path

    manifest = None
    for el in root:
        if isinstance(el.tag, str) and localname(el).lower() == "manifest":
            manifest = el
            break
    if manifest is None:
        return opf_bytes, False

    existing_ids: set[str] = set()
    for item in manifest:
        if not isinstance(item.tag, str) or localname(item).lower() != "item":
            continue
        if item.get("id"):
            existing_ids.add(item.get("id"))
        href = (item.get("href") or "").strip()
        norm_item = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
        if norm_item == posixpath.normpath(foundation_css_path):
            return opf_bytes, False

    item_ns = f"{{{OPF_NS}}}" if root.tag.startswith(f"{{{OPF_NS}}}") else ""
    new_id = FOUNDATION_MANIFEST_ID
    suffix = 1
    while new_id in existing_ids:
        new_id = f"{FOUNDATION_MANIFEST_ID}-{suffix}"
        suffix += 1

    item_el = etree.SubElement(manifest, f"{item_ns}item")
    item_el.set("id", new_id)
    item_el.set("href", rel_href)
    item_el.set("media-type", "text/css")
    return etree.tostring(root, encoding="utf-8", xml_declaration=True), True


def ensure_xhtml_links_foundation(root, html_zip_path: str, foundation_css_path: str, ensure_vi_lang: bool = True) -> dict:
    """Ensure <head> links design101-foundation.css LAST, has non-empty <title>, and valid lang."""
    stats = {"link_added_or_moved": 0, "title_fixed": 0, "lang_fixed": 0}
    html_dir = posixpath.dirname(html_zip_path)
    rel_href = posixpath.relpath(foundation_css_path, html_dir) if html_dir else foundation_css_path

    # Ensure root <html> lang metadata when document contains Vietnamese prose
    if ensure_vi_lang:
        xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
        if not root.get("lang") and not root.get(xml_lang):
            body = root.find("./x:body", namespaces={"x": XHTML_NS})
            has_vi = body is not None and any(
                isinstance(el.tag, str) and el.get("lang") == "vi" for el in body.iter()
            )
            if has_vi:
                root.set("lang", "vi")
                root.set(xml_lang, "vi")
                stats["lang_fixed"] += 1

    head = root.find(f"./{{{XHTML_NS}}}head")
    if head is None:
        head = etree.Element(f"{{{XHTML_NS}}}head")
        root.insert(0, head)

    # Ensure non-empty <title> for W3C EPUBCheck / accessibility compliance
    title_el = head.find(f"./{{{XHTML_NS}}}title")
    if title_el is None:
        title_el = etree.Element(f"{{{XHTML_NS}}}title")
        title_el.text = posixpath.splitext(posixpath.basename(html_zip_path))[0]
        head.insert(0, title_el)
        stats["title_fixed"] += 1
    elif not (title_el.text or "").strip():
        title_el.text = posixpath.splitext(posixpath.basename(html_zip_path))[0]
        stats["title_fixed"] += 1

    # Find existing links to foundation CSS; remove duplicates and append as final stylesheet link
    existing_links = [
        el for el in list(head)
        if isinstance(el.tag, str) and localname(el).lower() == "link"
        and (el.get("rel") or "").strip().lower() == "stylesheet"
    ]
    already_last = (
        bool(existing_links)
        and posixpath.normpath(posixpath.join(html_dir, existing_links[-1].get("href", "")))
        == posixpath.normpath(foundation_css_path)
        and sum(
            1 for lk in existing_links
            if posixpath.normpath(posixpath.join(html_dir, lk.get("href", ""))) == posixpath.normpath(foundation_css_path)
        ) == 1
    )
    if already_last:
        return stats

    for lk in existing_links:
        href = (lk.get("href") or "").strip()
        resolved = posixpath.normpath(posixpath.join(html_dir, href)) if html_dir else posixpath.normpath(href)
        if resolved == posixpath.normpath(foundation_css_path):
            head.remove(lk)

    new_link = etree.SubElement(head, f"{{{XHTML_NS}}}link")
    new_link.set("rel", "stylesheet")
    new_link.set("type", "text/css")
    new_link.set("href", rel_href)
    stats["link_added_or_moved"] += 1
    return stats
