"""Shared deterministic code/monospace & bibliography classifier across ebook-vn-studio kit modules.

Ensures translator patching, typography polishing, 9-gate verification, parity checks,
and exception auditing all share one consistent model of code vs. human prose.
"""

from __future__ import annotations

import re

from kit.security import XHTML_NS, localname

INLINE_CODE_TAGS = frozenset({"code", "samp", "kbd", "var", "tt"})
BLOCK_CODE_TAGS = frozenset({"pre"})
ALL_CODE_TAGS = INLINE_CODE_TAGS | BLOCK_CODE_TAGS
CODE_CLASS_HINTS = (
    "code",
    "listing",
    "source",
    "program",
    "monospace",
    "console",
    "terminal",
    "hdl",
    "pseudo",
    "syntax",
    "consolas",
    "courier",
)

_CODE_LINE_PATTERNS = (
    re.compile(r"\b(?:def|class|import|from|return|elif|while|async|await|lambda)\s+[A-Za-z_]", re.ASCII),
    re.compile(r"\b(?:print|input|len|range|open|str|int|float|list|dict)\s*\(", re.ASCII),
    re.compile(r"\bfor\s+[A-Za-z_]\w*\s+in\s+", re.ASCII),
    re.compile(r"\bself\.[A-Za-z_]\w*", re.ASCII),
    re.compile(r"\b(?:SELECT|INSERT|UPDATE|DELETE|CREATE\s+TABLE|WHERE|FROM)\b", re.ASCII),
    re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?:\s+[a-zA-Z-]+=\"[^\"]*\")*\s*/?>"),
    re.compile(r"[A-Za-z_]\w*\s*(?:==|!=|<=|>=|\+=|-=)\s*"),
    re.compile(r"[A-Za-z_]\w*\s*=\s*(?:\{|\[|\"|'|True\b|False\b|None\b|\d+)"),
    re.compile(r"\b(?:CHIP|PARTS:|BUILTIN|CLOCKED|IN\s+\w+|OUT\s+\w+|0;JMP|D=M|M=D)\b"),
    re.compile(r"^\s*(?:IF|ELSE|ELSE\s+IF|ENDIF|END\s+IF|WHILE|END\s+WHILE|REPEAT|UNTIL|SET|DISPLAY|PRINT)\b"),
    re.compile(r"(?:^|\s)#\s*[A-Za-z][A-Za-z0-9\s,'\"()-]{3,}$"),
)

_BIBLIO_PATTERNS = (
    re.compile(r"^(?:\d{1,3}\.\s+)?[A-Z][a-zA-Z’'.-]+,\s+[A-Z]\.(?:\s*[A-Z]\.)?.*\(\d{4}(?:[/\-]\d{2,4})?[a-z]?\)"),
    re.compile(r"\b(?:ISBN|ISSN|DOI|doi\.org|University\s+(?:of\s+[A-Z][A-Za-z\s]+\s+)?Press|Publishing|Publishers|Harper\s+(?:and|&)\s+Row|Random\s+House|Foreign\s+Affairs|Ed\.|Eds\.|Vol\.|pp\.\s*\d+)\b"),
    re.compile(r"\(\d{4}\)\.\s+[A-Z][^.]+\.\s+[A-Z]"),
    # Numbered endnote citations: "4. Eric M. Jackson, The PayPal Wars: ..." or '12. Author, “Title”' or "27. site.com/path"
    re.compile(r"^\d{1,3}\.\s+(?:(?:[A-Z][A-Za-z’'.-]+\s*){1,4},\s*(?:[“\"][^”\"]+[”\"]|[A-Z][^,]+:)|[“\"][A-Z][^”\"]+[”\"]|[a-z0-9.-]+\.(?:com|org|edu|net|io)/\S+)"),
    # Numbered author-title-journal entries without quotes (e.g. "5. Schlesinger, A. Origins of the cold war. Foreign Affairs, ...")
    re.compile(r"^\d{1,3}\.\s+[A-Z][a-zA-Z’'.-]+,\s+[A-Z]\.(?:\s*[A-Z]\.)?\s+[A-Z][^.]+\.\s+[A-Z]"),
    # Front-matter English copyright notices
    re.compile(r"(?:Copyright\s*©|All\s+rights\s+reserved|\bFirst\s+Edition\b)", re.I),
    # ALL-CAPS mathematical/business formula lines (e.g. "VIRALITY = PAYLOAD × CONVERSION RATE × FREQUENCY")
    re.compile(r"^[(\s]*[A-Z0-9][A-Z0-9\s+()/&-]+[×=][A-Z0-9\s×=+()/&-]+$"),
)


def _has_code_class_or_style(el) -> bool:
    cls = (el.get("class") or "").lower()
    if cls and any(h in cls for h in CODE_CLASS_HINTS):
        return True
    style = (el.get("style") or "").lower()
    if "font-family" in style and any(f in style for f in ("monospace", "courier", "consolas", "menlo", "fira code")):
        return True
    return False


def looks_like_code_text(text: str, br_count: int = 0) -> bool:
    """Deterministically detect source code or pseudocode blocks even when wrapped in plain <p>."""
    if not text:
        return False
    clean = text.strip()
    if not clean:
        return False
    hits = sum(1 for pat in _CODE_LINE_PATTERNS if pat.search(clean))
    if hits >= 2:
        return True
    if br_count >= 2 and hits >= 1:
        return True
    # Dense symbol ratio (brackets, semicolons, underscores, operators) typical of code
    sym_cnt = len(re.findall(r"[{}[\];=<>_\\()]", clean))
    if len(clean) >= 25 and (sym_cnt / len(clean)) >= 0.14 and hits >= 1:
        return True
    return False


def is_code_element(el) -> bool:
    """Return True if el is a code/monospace element, sits inside one, or is a code-listing <p>."""
    if el is None or not isinstance(el.tag, str):
        return False
    cur = el
    while cur is not None:
        if isinstance(cur.tag, str):
            tag = localname(cur).lower()
            if tag in ALL_CODE_TAGS or _has_code_class_or_style(cur):
                return True
        cur = cur.getparent()

    tag = localname(el).lower()
    if tag == "p":
        # Check if all non-whitespace child content is wrapped inside inline code tags
        child_tags = [localname(c).lower() for c in el if isinstance(c.tag, str)]
        if child_tags and all(t in ALL_CODE_TAGS or t == "br" for t in child_tags):
            direct_txt = (el.text or "").strip() + "".join((c.tail or "").strip() for c in el)
            if not direct_txt:
                return True
        br_count = len(el.findall(f".//{{{XHTML_NS}}}br"))
        txt = "".join(el.itertext()).strip()
        if looks_like_code_text(txt, br_count=br_count):
            return True
    return False


def extract_prose_without_code(el) -> str:
    """Extract only human prose from an XML element, stripping code/monospace subtrees."""
    parts: list[str] = []

    def walk(node) -> None:
        if not isinstance(node.tag, str):
            return
        tag = localname(node).lower()
        if tag in ALL_CODE_TAGS or tag in ("script", "style", "svg") or _has_code_class_or_style(node):
            return
        if node.text:
            parts.append(node.text)
        for ch in node:
            walk(ch)
            if ch.tail:
                parts.append(ch.tail)

    if is_code_element(el):
        return ""
    walk(el)
    return " ".join("".join(parts).split())


def is_bibliography_or_citation(text: str) -> bool:
    """Detect bibliographic references where keeping English titles/publishers is expected."""
    clean = " ".join((text or "").split())
    if not clean or len(clean) > 420:
        return False
    return any(pat.search(clean) for pat in _BIBLIO_PATTERNS)
