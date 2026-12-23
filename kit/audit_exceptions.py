"""100% offline Risk-Based / Exception-Only Bilingual Audit for translated Vietnamese EPUBs.

Distills ISO 17100 §5.3.3 (Bilingual Revision) for AI book pipelines: instead of blindly
re-editing 100% of chapters with a second LLM pass (causing over-editing and 2x API cost),
this deterministic tool scans the translated EPUB (and optional --source) to isolate ONLY
high-risk chapters/paragraphs:
  - P0_CRITICAL: suspected silent summarization/truncation, untranslated English prose leaks
  - P1_HIGH:     missing numeric facts (years/percentages), repeated (English) glossary clutter
  - P2_POLISH:   translationese density hotspots, competing terminology variant drift

Security: Indirect Prompt Injection safe — emits metrics, file names, indices, and single-line
previews truncated to <= 60 characters only. Zero network imports.
"""

import argparse
import json
import os
import posixpath
import re
import sys
import zipfile
from collections import Counter

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.code_guard import (
    INLINE_CODE_TAGS,
    extract_prose_without_code,
    is_bibliography_or_citation,
    is_code_element,
)
from kit.compare_books import _resolve_spine_and_ncx
from kit.extract_glossary import load_keep_en_terms, select_domain_packs
from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members
from kit.semantic_fidelity import (
    count_long_dense_sentences_unified,
    inspect_bilingual_fidelity,
    inspect_passive_polarity_vi,
    split_sentences_vi,
)

VI_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)

# High-signal English-to-Vietnamese calque ("translationese") markers
TRANSLATIONESE_PATTERNS = [
    (re.compile(r"\bmột sự\s+[a-zà-ỹ]{2,}", re.I), "một sự ..."),
    (re.compile(r"\bviệc mà\b", re.I), "việc mà"),
    (re.compile(r"\bcủa anh ấy\b|\bcủa cô ấy\b|\bcủa họ ấy\b", re.I), "của anh ấy/cô ấy"),
    (re.compile(r"\bnó mất thời gian\b|\bnó tốn thời gian\b", re.I), "nó mất/tốn thời gian"),
    (re.compile(r"\bchạy ra khỏi thời gian\b", re.I), "chạy ra khỏi thời gian"),
    (re.compile(r"\bbởi vì rằng\b", re.I), "bởi vì rằng"),
    (re.compile(r"\bnhững gì mà\b", re.I), "những gì mà"),
    (re.compile(r"\bđược tìm thấy bởi\b|\bđược tạo ra bởi\b", re.I), "bị động bởi"),
    (re.compile(r"\bnó\s+là\s+(?:rất\s+)?(?:quan\s+trọng|cần\s+thiết)\s+để\b", re.I), "nó là quan trọng/cần thiết để"),
    (re.compile(r"\b(?:làm|thực\s+hiện)\s+một\s+quyết\s+định\b", re.I), "làm/thực hiện một quyết định"),
    (re.compile(r"\blấy\s+một\s+hành\s+động\b", re.I), "lấy một hành động"),
    (re.compile(r"\bđiều\s+tương\s+tự\s+(?:cũng\s+)?đúng\s+với\b", re.I), "điều tương tự đúng với"),
    (re.compile(r"\bchỉ\s+vì\s+[^,.\n]{3,40}\s+nên\s+là\b", re.I), "chỉ vì ... nên là"),
    (re.compile(r"\bbị\s+(?:nâng\s+cấp|thăng\s+chức|khen\s+thưởng|trao\s+tặng)\b", re.I), "bị + động từ tích cực"),
]

# High-signal Vietnamese AI-translation tells ("mùi AI") adapted from human/ai-tells.md.
# Intentionally EXCLUDES em-dash (—) and curly-quote (“ ”) bans to preserve Design 101 print typography.
AI_TELL_PATTERNS = [
    (re.compile(r"\bkhông\s+chỉ\b[^.!?\n]{3,80}\bmà\s+còn\b", re.I), "không chỉ ... mà còn"),
    (re.compile(r"\b(?:điều\s+)?đáng\s+chú\s+ý\s+là\b", re.I), "đáng chú ý là"),
    (re.compile(r"\b(?:cần\s+lưu\s+ý\s+rằng|điều\s+quan\s+trọng\s+(?:cần\s+nhớ|là\s+phải))\b", re.I), "cần lưu ý / quan trọng là"),
    (re.compile(r"\b(?:xét\s+)?về\s+bản\s+chất\b", re.I), "về bản chất"),
    (re.compile(r"\btrong\s+(?:thế\s+giới|bối\s+cảnh|kỷ\s+nguyên)\s+[^,.!?\n]{2,35}\s+ngày\s+nay\b", re.I), "trong thế giới/bối cảnh ... ngày nay"),
    (re.compile(r"\bhãy\s+cùng\s+(?:đi\s+sâu|khám\s+phá|tìm\s+hiểu)\b", re.I), "hãy cùng đi sâu/khám phá"),
    (re.compile(r"\bđóng\s+vai\s+trò\s+(?:then\s+chốt|quan\s+trọng|cốt\s+lõi|sống\s+còn)\b", re.I), "đóng vai trò then chốt/quan trọng"),
    (re.compile(r"\blà\s+minh\s+chứng\s+(?:cho|rõ\s+nét)\b", re.I), "là minh chứng cho"),
    (re.compile(r"\b(?:nâng|đưa)\s+[^,.!?\n]{0,30}\s+lên\s+(?:một\s+)?tầm\s+cao\s+mới\b", re.I), "lên một tầm cao mới"),
    (re.compile(r"(?:^|[.!?]\s+)(?:tóm\s+lại|nhìn\s+chung|kết\s+luận\s+lại)\s*,", re.I), "tóm lại / nhìn chung"),
]

# Stiff non-fiction 3rd-person pronoun calque ("anh ta / cô ta / của anh ấy") tracked for book-wide style health
GENERIC_PRONOUN_CALQUE_RE = re.compile(r"\b(?:anh\s+ta|cô\s+ta|của\s+anh\s+ấy|của\s+cô\s+ấy)\b", re.I)

# Academic / human word-for-word translationese & broken OCR tokens common in downloaded Vietnamese ebooks
ACADEMIC_STIFFNESS_PATTERNS = [
    (re.compile(r"\bmột\s+cách\s+(?:có\s+)?[a-zà-ỹ]{2,}\b", re.I), "một cách ..."),
    (re.compile(r"\b(?:được|bị)\s+[a-zà-ỹ]{2,}(?:\s+[a-zà-ỹ]{2,}){0,3}\s+bởi\b", re.I), "thể bị động ... bởi"),
    (re.compile(r"\bxét\s+như\b", re.I), "xét như"),
    (re.compile(r"\btrong\s+chừng\s+mực\b", re.I), "trong chừng mực"),
    (re.compile(r"\bbên\s+trong\s+các\s+(?:bộ\s+môn|nghệ\s+thuật|lĩnh\s+vực)\b", re.I), "bên trong các bộ môn/lĩnh vực"),
    (re.compile(r"\bđược\s+hướng\s+đạo\b", re.I), "được hướng đạo"),
    (re.compile(r"\bcâu\s+hỏi\s+đi\s+trước\b", re.I), "câu hỏi đi trước (prior questions)"),
    (re.compile(r"\bngười\s+tiêu\s+dùng\s+thông\s+tin\b", re.I), "người tiêu dùng thông tin"),
    (re.compile(r"\bđường\s+hướng\s+tư\s+tưởng\b", re.I), "đường hướng tư tưởng"),
    (re.compile(r"\b(?:của|trong|cho)\s+việc\s+[a-zà-ỹ]{2,}", re.I), "của/trong/cho việc ..."),
    (re.compile(r"\b[A-ZÀ-Ỹ]\s*/\s*[a-zà-ỹ]{2,}\b|\b(?:đư'|b')\s*[a-zà-ỹ]*", re.I), "lỗi rớt ký tự OCR"),
]


# Opaque word-for-word academic/cross-disciplinary calques that obscure meaning in Vietnamese
OPAQUE_CALQUE_PATTERNS = [
    (re.compile(r"\b(?:suy\s+luận|tư\s+duy)\s+bên\b", re.I), "suy luận/tư duy bên (lateral -> đa chiều)"),
    (re.compile(r"\btính\s+phản\s+giòn\b|\bphản\s+mong\s+manh\b", re.I), "tính phản giòn / phản mong manh (antifragile -> sức bật nghịch cảnh / vững mạnh qua biến động)"),
    (re.compile(r"\btính\s+phi\s+tuyến\b", re.I), "tính phi tuyến (nonlinearity -> biến động không theo đường thẳng)"),
    (re.compile(r"\b(?:vị\s+)?thống\s+đốc\s+đạo\s+đức\b", re.I), "thống đốc đạo đức (moral governor -> chốt hãm đạo đức)"),
    (re.compile(r"\bva\s+chạm\s+sản\s+sinh\b", re.I), "va chạm sản sinh (productive collision -> va chạm tạo đột phá)"),
    (re.compile(r"\brủi\s+ro\s+bất\s+đối\s+xứng\b(?!\s*\()", re.I), "rủi ro bất đối xứng chưa giải nghĩa (asymmetric risk -> rủi ro lệch cán cân)"),
    (re.compile(r"\blập\s+luận\s+cá\s+trích\s+đỏ\b|\bmùi\s+cá\s+trích\s+đỏ\b", re.I), "cá trích đỏ calque (red herring -> chiêu đánh lạc hướng)"),
    (re.compile(r"\bđánh\s+lạc\s+hướng\s+bằng\s+cách\s+đặt\s+câu\s+hỏi\b|\b(?:cầu|nài)\s+xin\s+câu\s+hỏi\b", re.I), "begging the question calque (-> ngụy biện giả định trước điều cần chứng minh)"),
    (re.compile(r"\bluật\s+sư\s+của\s+quỷ\b(?!\s*[—–(-])", re.I), "luật sư của quỷ chưa giải nghĩa (devil's advocate -> người đóng vai phản biện)"),
    (re.compile(r"\bngười\s+biện\s+hộ\s+cho\s+(?:ác\s+)?quỷ\b", re.I), "người biện hộ cho ác quỷ (devil's advocate -> người đóng vai phản biện)"),
    (re.compile(r"\bsự\s+biến\s+thái\s+đối\s+kháng\b|\bbiến\s+thái\s+\d+\b", re.I), "biến thái calque (metamorphosis -> hóa thân)"),
    (re.compile(r"\bphản\s+mỏng\s+manh\b", re.I), "phản mỏng manh (antifragile -> sức bật nghịch cảnh / bật dậy từ khủng hoảng)"),
    (re.compile(r"\bbóng\s+ma\s+của\s+quá\s+khứ\s+tương\s+lai\b", re.I), "bóng ma của quá khứ tương lai (ghosts of future past -> lời nhắc từ hai phiên bản tương lai)"),
    (re.compile(r"\bvượt\s+lên\s+trên\s+và\s+xa\s+hơn\b", re.I), "vượt lên trên và xa hơn (above and beyond -> vượt xa mong đợi)"),
    (re.compile(r"\bđồng\s+đô\s+và\s+lẽ\s+phải\b", re.I), "đồng đô và lẽ phải (dollars and sense -> tiền bạc và sự tỉnh táo)"),
    (re.compile(r"\bcon\s+voi\s+trị\s+giá\b", re.I), "con voi trị giá... (elephant in the room -> vấn đề khổng lồ ai cũng thấy mà hay né tránh)"),
    (re.compile(r"\bmù\s+quáng\s+vì\s+sự\s+hài\s+lòng\b", re.I), "mù quáng vì sự hài lòng (blinded by delight -> mù quáng vì cơn sốt làm khách trầm trồ)"),
]


def _count_mid_title_case(text: str) -> int:
    """Count English-style Mid-Sentence Title Case words while sparing Vietnamese proper names."""
    if not text or text.isupper():
        return 0
    tokens = text.split()
    hits = 0
    for i in range(1, len(tokens)):
        prev = tokens[i - 1]
        cur = tokens[i].strip("“”\"'(),.;:!?[]")
        if not cur or len(cur) < 2 or not cur[0].isupper() or not any(ch.islower() for ch in cur[1:]):
            continue
        if prev[-1] in '.!?:;"\u201c\u201d\u2018\u2019(\u2014\u2013-':
            continue
        prev_clean = prev.strip("“”\"'(),.;:!?[]")
        if not prev_clean:
            continue
        if prev_clean.islower() or (i == 1 and prev_clean[0].isupper() and prev_clean[1:].islower()):
            hits += 1
    return hits


def _count_long_dense_sentences(prose_text: str) -> int:
    """Shared abbreviation/decimal-safe dense-sentence metric."""
    return count_long_dense_sentences_unified(prose_text)[1]


def _count_uniform_cadence_runs(prose_text: str) -> int:
    """Count robotic runs of >=4 truly consecutive sentences (>=6w each) with nearly identical word counts."""
    sents = split_sentences_vi(prose_text)
    lengths = [len(re.findall(r"\b[^\W\d_]+\b", s)) for s in sents]
    lengths = [n for n in lengths if n > 0]
    runs = 0
    i = 0
    while i + 3 < len(lengths):
        window = lengths[i : i + 4]
        if min(window) >= 6 and max(window) - min(window) <= 3:
            runs += 1
            i += 4
        else:
            i += 1
    return runs

DEFAULT_DOMAIN_PACKS_JSON = os.path.join(REPO_ROOT, "kit", "assets", "domain_packs_vi.json")


def _load_calque_trap_patterns(
    allowed_domains: set[str] | None = None,
    packs_path: str = DEFAULT_DOMAIN_PACKS_JSON,
) -> list[tuple[re.Pattern, dict]]:
    if allowed_domains is not None and not allowed_domains:
        return []
    if not packs_path or not os.path.exists(packs_path):
        return []
    try:
        with open(packs_path, "r", encoding="utf-8") as f:
            traps = json.load(f).get("calque_traps") or []
    except Exception:
        return []
    compiled = []
    for item in traps:
        calque = (item.get("calque") or "").strip().lower()
        if not calque:
            continue
        if allowed_domains is not None:
            if item.get("domain") not in allowed_domains:
                continue
        elif len(calque.split()) < 4:
            continue
        compiled.append((re.compile(rf"(?<!\w){re.escape(calque)}(?!\w)"), item))
    return compiled

# Known competing Vietnamese translations of core domain terms (drift check)
COMPETING_TERM_GROUPS = {
    "confirmation_bias": ("thiên kiến xác nhận", "định kiến xác nhận", "xu hướng xác nhận"),
    "cognitive_bias": ("thiên kiến nhận thức", "định kiến nhận thức", "thành kiến nhận thức"),
    "cognitive_dissonance": ("bất hòa nhận thức", "mâu thuẫn nhận thức", "xung đột nhận thức"),
    "straw_man": ("ngụy biện người rơm", "ngụy biện bù nhìn", "lập luận người rơm"),
    "critical_thinking": ("tư duy phản biện", "tư duy phê phán"),
    "critical_reading": ("đọc phản biện", "đọc phê phán"),
    "critical_writing": ("viết phản biện", "viết phê phán"),
    "critical_listening": ("nghe phản biện", "nghe phê phán"),
    "critical_reader": ("độc giả phản biện", "độc giả phê phán", "người đọc phê phán"),
    "slippery_slope": ("ngụy biện trượt dốc", "lập luận trượt dốc", "con dốc trơn trượt"),
    "red_herring": ("ngụy biện đánh lạc hướng", "cá trích đỏ"),
    "begging_the_question": ("giả định điều cần chứng minh", "cầu xin câu hỏi", "đặt câu hỏi vòng vo"),
    "sunk_cost": ("chi phí chìm", "chi phí đã mất"),
    "critical_adjective": ("tư duy phản biện", "có phê phán", "óc phê phán"),
    "logic_spelling": ("logic", "lô gic"),
    "antifragility": ("phản giòn", "phản mong manh", "chống mong manh", "vững mạnh qua biến động"),
    "diagonal_thinking": ("tư duy chéo", "tư duy đường chéo"),
    "lateral_reasoning": ("suy luận bên", "tư duy bên", "suy luận đa chiều", "tư duy đa chiều"),
    "nonlinearity": ("tính phi tuyến", "phi tuyến tính", "không theo đường thẳng"),
}

# Ignore benign parentheticals like (see Chapter 3), (Figure 2.1), (p. 12), (e.g. ...)
BENIGN_PAREN_RE = re.compile(
    r"^(?:see\b|cf\.|e\.g\.|i\.e\.|fig\.|figure\b|chapter\b|part\b|section\b|page\b|p\.\s*\d|pp\.\s*\d|"
    r"isbn|copyright|edition|author|editor|vol\.|no\.|etc\.|or\s|and\s|also\s)",
    re.I,
)


def _preview(text: str, limit: int = 60) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def _extract_spine_chapters(epub_path: str) -> list[dict]:
    chapters: list[dict] = []
    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        namelist = set(zf.namelist())
        spine_files, _ = _resolve_spine_and_ncx(zf, namelist)
        for path in spine_files:
            if path not in namelist or not path.endswith((".xhtml", ".html", ".htm")):
                continue
            try:
                root = parse_xml_safe(zf.read(path))
            except Exception:
                continue
            paras = []
            prose_parts = []
            code_paras_skipped = 0
            inline_code_tags = 0
            for el in root.iter():
                if isinstance(el.tag, str) and localname(el).lower() in INLINE_CODE_TAGS:
                    inline_code_tags += 1
            for p in root.findall(f".//{{{XHTML_NS}}}p"):
                txt = " ".join("".join(p.itertext()).split())
                if not txt:
                    continue
                code_flag = is_code_element(p)
                if code_flag:
                    code_paras_skipped += 1
                prose_txt = "" if code_flag else extract_prose_without_code(p)
                paras.append({
                    "text": txt,
                    "prose_text": prose_txt,
                    "lang": p.get("lang") or "",
                    "is_code": code_flag,
                    "is_biblio": is_bibliography_or_citation(prose_txt),
                })
            # Collect prose across leaf p, li, blockquote, and h1-h6 (excluding code & <nav>)
            # so bullet-heavy guides are measured accurately in style_health.
            _style_tags = {"p", "li", "blockquote", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"}
            _heading_tags = {"h1", "h2", "h3", "h4", "h5", "h6"}
            heading_texts = []
            block_sequence = []
            body = root.find(f".//{{{XHTML_NS}}}body")
            if body is not None:
                for el in body.iter():
                    if not isinstance(el.tag, str):
                        continue
                    el_tag = localname(el).lower()
                    if el_tag not in _style_tags:
                        continue
                    if el_tag in ("blockquote", "li", "td", "th") and any(
                        isinstance(ch.tag, str) and localname(ch).lower() in _style_tags
                        for ch in el.iterdescendants()
                    ):
                        continue
                    if any(isinstance(anc.tag, str) and localname(anc).lower() == "nav" for anc in el.iterancestors()):
                        continue
                    if is_code_element(el):
                        continue
                    p_txt = extract_prose_without_code(el)
                    if p_txt:
                        prose_parts.append(p_txt)
                        tag_cls = "heading" if el_tag in _heading_tags else ("cell" if el_tag in ("td", "th") else el_tag)
                        block_sequence.append((tag_cls, p_txt))
                        if el_tag in _heading_tags:
                            heading_texts.append(p_txt)
            if not block_sequence:
                block_sequence = [("p", x["prose_text"]) for x in paras if not x["is_code"] and x["prose_text"]]
            full_text = " ".join("".join(body.itertext()).split()) if body is not None else " ".join(x["text"] for x in paras)
            prose_text = " ".join(prose_parts) if prose_parts else full_text
            stem = os.path.splitext(posixpath.basename(path))[0].lower()
            chapters.append({
                "file": path,
                "stem": stem,
                "paras": paras,
                "headings": heading_texts,
                "block_sequence": block_sequence,
                "text": full_text,
                "prose_text": prose_text,
                "chars": len(full_text),
                "code_paras_skipped": code_paras_skipped,
                "inline_code_tags": inline_code_tags,
            })
    return chapters


def _extract_facts(text: str) -> tuple[set[str], set[str]]:
    years = set(re.findall(r"\b(?:1[5-9]\d{2}|20[0-3]\d)\b", text))
    pcts = set(re.findall(r"\b\d+(?:[.,]\d+)?\s*%", text))
    pcts = {p.replace(" ", "").replace(",", ".") for p in pcts}
    return years, pcts


def _is_front_or_back_matter(stem: str) -> bool:
    return any(
        k in stem
        for k in ("cover", "title", "copy", "toc", "nav", "index", "ack", "dedic", "about", "colophon", "advert", "fm", "bm")
    )


def audit_epub_exceptions(
    epub_path: str,
    source_path: str | None = None,
    mode: str = "only",
    keep_en_path: str | None = None,
) -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"Translated EPUB not found: {epub_path}")

    keep_en_terms = sorted(load_keep_en_terms(keep_en_path), key=len, reverse=True)
    keep_en_lower = {t.lower() for t in keep_en_terms}
    keep_en_re = (
        re.compile(r"(?<!\w)(?:" + "|".join(re.escape(t) for t in keep_en_terms) + r")(?!\w)", re.IGNORECASE)
        if keep_en_terms
        else None
    )

    vi_chapters = _extract_spine_chapters(epub_path)
    src_by_stem: dict[str, dict] = {}
    src_chapters: list[dict] = []
    if source_path:
        if not os.path.exists(source_path):
            raise FileNotFoundError(f"Source EPUB not found: {source_path}")
        if source_path.lower().endswith(".epub"):
            src_chapters = _extract_spine_chapters(source_path)
            src_by_stem = {c["stem"]: c for c in src_chapters}

    exceptions: list[dict] = []
    book_paren_counts: Counter[str] = Counter()
    book_term_hits: dict[str, Counter[str]] = {k: Counter() for k in COMPETING_TERM_GROUPS}
    if src_chapters:
        detected_packs, _ = select_domain_packs(" ".join(c["text"] for c in src_chapters), domains_spec="auto")
        calque_trap_patterns = _load_calque_trap_patterns(allowed_domains={d["domain"] for d in detected_packs})
    else:
        calque_trap_patterns = _load_calque_trap_patterns(allowed_domains=None)
    flagged_files: set[str] = set()
    style_pronoun_total = 0
    style_pronoun_chapters = 0
    style_trans_total = 0
    style_ai_total = 0
    style_academic_total = 0
    style_long_dense_total = 0
    style_opaque_total = 0
    style_heading_tc_total = 0
    style_hotspots: list[dict] = []
    passive_polarity_total = 0
    fidelity_exact_paras_checked = 0
    fidelity_approx_chapters_skipped = 0
    fidelity_scope_drops = 0
    fidelity_negation_drops = 0
    fidelity_numeric_drops = 0
    fidelity_hedge_advisories = 0

    for idx, ch in enumerate(vi_chapters):
        fname = ch["file"]
        stem = ch["stem"]
        text = ch["text"]
        prose_text = ch.get("prose_text") or text
        text_low = prose_text.lower()
        is_meta_file = _is_front_or_back_matter(stem)

        # 1. Repeated English parenthetical clutter within prose (excluding code spans & kept terms)
        ch_parens: Counter[str] = Counter()
        for m in re.finditer(r"\(([A-Za-z][A-Za-z0-9\s’'-]{4,42})\)", prose_text):
            inner = " ".join(m.group(1).split())
            if VI_DIACRITIC_RE.search(inner):
                continue
            if BENIGN_PAREN_RE.search(inner):
                continue
            # Require at least one letter-rich term (not pure roman numeral/acronym or code identifier with _ / operator)
            if len(re.findall(r"[A-Za-z]", inner)) < 5 or "_" in inner or re.search(r"[=+\-/*<>]", inner):
                continue
            key = inner.lower()
            if key in keep_en_lower:
                continue
            ch_parens[key] += 1
            book_paren_counts[key] += 1

        noisy_parens = [(k, v) for k, v in ch_parens.most_common(5) if v >= 3]
        if noisy_parens:
            flagged_files.add(fname)
            exceptions.append({
                "severity": "P1_HIGH",
                "code": "repeated_parenthetical_clutter",
                "file": fname,
                "details": {
                    "repeated_terms": [{"term": k, "count": v} for k, v in noisy_parens],
                },
            })

        # 2. Mechanical glossary slash artifacts inside prose (e.g. "bù nhìn / người rơm")
        slash_hits = re.findall(r"[\wÀ-ỹ]{2,}\s+/\s+[\wÀ-ỹ]{2,}", text)
        slash_terms = Counter(s.lower() for s in slash_hits if VI_DIACRITIC_RE.search(s))
        repeated_slashes = [(k, v) for k, v in slash_terms.most_common(3) if v >= 2]
        if repeated_slashes:
            flagged_files.add(fname)
            exceptions.append({
                "severity": "P1_HIGH",
                "code": "slash_glossary_artifact",
                "file": fname,
                "details": {"patterns": [{"text": _preview(k, 40), "count": v} for k, v in repeated_slashes]},
            })

        # 3. Untranslated English prose leaks (mode == only, skip front/back matter, code blocks, and kept EN terms)
        if mode == "only" and not is_meta_file:
            en_leaks = []
            biblio_en = []
            for p_idx, p in enumerate(ch["paras"]):
                if p.get("is_code"):
                    continue
                pt = p.get("prose_text") or p["text"]
                if not pt or VI_DIACRITIC_RE.search(pt):
                    continue
                no_urls = re.sub(r"https?://\S+|\S+@\S+", "", pt)
                cleaned = keep_en_re.sub(" ", no_urls) if keep_en_re else no_urls
                en_words = re.findall(r"\b[A-Za-z]{4,}\b", cleaned)
                if len(en_words) >= 7:
                    item = {"para_index": p_idx, "en_words": len(en_words), "preview": _preview(pt)}
                    if p.get("is_biblio"):
                        biblio_en.append(item)
                    else:
                        en_leaks.append(item)
            if en_leaks:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P0_CRITICAL",
                    "code": "untranslated_english_leak",
                    "file": fname,
                    "details": {"count": len(en_leaks), "samples": en_leaks[:3]},
                })
            if biblio_en:
                exceptions.append({
                    "severity": "P2_POLISH",
                    "code": "bibliography_english_citation",
                    "file": fname,
                    "details": {"count": len(biblio_en), "samples": biblio_en[:3]},
                })

            en_headings = []
            _is_splash_title_page = (len(ch.get("paras") or []) == 0 and len(ch.get("headings") or []) == 1)
            for h_idx, h_txt in enumerate(() if _is_splash_title_page else (ch.get("headings") or [])):
                if not h_txt or VI_DIACRITIC_RE.search(h_txt):
                    continue
                if is_bibliography_or_citation(h_txt):
                    continue
                if re.match(r"^(?:chapter|part|section|appendix|figure|table)\s+(?:\d+|[IVXLCDM]+)\b[\s:.-]*$", h_txt.strip(), re.I):
                    continue
                no_urls = re.sub(r"https?://\S+|\S+@\S+", "", h_txt)
                cleaned_h = keep_en_re.sub(" ", no_urls) if keep_en_re else no_urls
                h_words = re.findall(r"\b[A-Za-z]{4,}\b", cleaned_h)
                has_lower_or_func = (
                    any(w[0].islower() for w in cleaned_h.split() if w.isalpha())
                    or bool(re.search(r"\b(?:the|of|and|with|into|from|when|what|how|why|pleading|herrings?|thinking|arguments?)\b|\b[a-z]{3,}ing\b", cleaned_h, re.I))
                )
                if len(h_words) >= 2 and has_lower_or_func:
                    en_headings.append({"heading_index": h_idx, "en_words": len(h_words), "preview": _preview(h_txt)})
            if en_headings:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P0_CRITICAL",
                    "code": "untranslated_english_heading",
                    "file": fname,
                    "details": {"count": len(en_headings), "samples": en_headings[:4]},
                })

        # 4. Translationese density hotspot per chapter (prose only)
        words_vi = len(re.findall(r"\b[^\W\d_]+\b", prose_text))
        ch_calque_hits = 0
        ch_ai_hits = 0
        ch_pronoun_hits = 0
        ch_acad_hits = 0
        ch_long_dense = 0
        ch_opaque_hits = 0
        ch_heading_tc_hits = 0
        if not is_meta_file:
            ch_pronoun_hits = len(GENERIC_PRONOUN_CALQUE_RE.findall(prose_text))
            if ch_pronoun_hits:
                style_pronoun_total += ch_pronoun_hits
                style_pronoun_chapters += 1
            for pat, _label in ACADEMIC_STIFFNESS_PATTERNS:
                ch_acad_hits += len(pat.findall(prose_text))
            style_academic_total += ch_acad_hits
            non_hdr_blocks = [
                bt
                for t_cls, bt in (ch.get("block_sequence") or [])
                if t_cls != "heading" and bt and not is_bibliography_or_citation(bt)
            ]
            ch_long_dense = (
                sum(_count_long_dense_sentences(bt) for bt in non_hdr_blocks)
                if non_hdr_blocks is not None and ch.get("block_sequence") is not None
                else _count_long_dense_sentences(prose_text)
            )
            style_long_dense_total += ch_long_dense
            for p in ch.get("paras") or []:
                if not p.get("is_code") and not p.get("is_biblio"):
                    passive_polarity_total += len(inspect_passive_polarity_vi(p.get("prose_text") or ""))
            opaque_breakdown: Counter[str] = Counter()
            for pat, label in OPAQUE_CALQUE_PATTERNS:
                cnt = len(pat.findall(prose_text))
                if cnt:
                    ch_opaque_hits += cnt
                    opaque_breakdown[label] += cnt
            style_opaque_total += ch_opaque_hits
            if ch_opaque_hits > 0:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P2_POLISH",
                    "code": "opaque_academic_calque",
                    "file": fname,
                    "details": {
                        "hits": ch_opaque_hits,
                        "top_markers": dict(opaque_breakdown.most_common(6)),
                    },
                })
            tc_heading_samples = []
            for h_txt in ch.get("headings") or []:
                if _count_mid_title_case(h_txt) >= 2:
                    ch_heading_tc_hits += 1
                    if len(tc_heading_samples) < 3:
                        tc_heading_samples.append(_preview(h_txt, 55))
            style_heading_tc_total += ch_heading_tc_hits
            if ch_heading_tc_hits > 0:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P2_POLISH",
                    "code": "heading_english_title_case",
                    "file": fname,
                    "details": {
                        "count": ch_heading_tc_hits,
                        "samples": tc_heading_samples,
                    },
                })
        if words_vi >= 250 and not is_meta_file:
            calque_total = 0
            calque_breakdown: Counter[str] = Counter()
            for pat, label in TRANSLATIONESE_PATTERNS:
                cnt = len(pat.findall(prose_text))
                if cnt:
                    calque_total += cnt
                    calque_breakdown[label] += cnt
            ch_calque_hits = calque_total
            style_trans_total += calque_total
            density_per_1k = round((calque_total / words_vi) * 1000.0, 2)
            if calque_total >= 4 and density_per_1k >= 6.0:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P2_POLISH",
                    "code": "translationese_hotspot",
                    "file": fname,
                    "details": {
                        "hits": calque_total,
                        "words": words_vi,
                        "per_1k_words": density_per_1k,
                        "top_markers": dict(calque_breakdown.most_common(4)),
                    },
                })

        # 4b. Domain calque traps from design-os-vietnamese packs
        if not is_meta_file and calque_trap_patterns:
            trap_hits = 0
            trap_samples = []
            for pat, meta in calque_trap_patterns:
                cnt = len(pat.findall(text_low))
                if cnt:
                    trap_hits += cnt
                    if len(trap_samples) < 5:
                        trap_samples.append({
                            "calque": _preview(meta.get("calque", ""), 50),
                            "suggest": _preview(meta.get("suggest", ""), 50),
                            "domain": meta.get("domain", ""),
                            "count": cnt,
                        })
            if trap_hits > 0:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P2_POLISH",
                    "code": "domain_calque_suspects",
                    "file": fname,
                    "details": {"hits": trap_hits, "samples": trap_samples},
                })

        # 4c. Vietnamese AI-tells ("mùi AI") & robotic uniform cadence hotspot (prose only)
        if words_vi >= 250 and not is_meta_file:
            ai_total = 0
            ai_breakdown: Counter[str] = Counter()
            for pat, label in AI_TELL_PATTERNS:
                cnt = len(pat.findall(prose_text))
                if cnt:
                    ai_total += cnt
                    ai_breakdown[label] += cnt
            uniform_runs = _count_uniform_cadence_runs(prose_text)
            if uniform_runs >= 2:
                ai_total += uniform_runs
                ai_breakdown["nhịp câu đều máy móc"] += uniform_runs
            ch_ai_hits = ai_total
            style_ai_total += ai_total
            ai_per_1k = round((ai_total / words_vi) * 1000.0, 2)
            if ai_total >= 4 and ai_per_1k >= 5.0:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P2_POLISH",
                    "code": "ai_slop_hotspot",
                    "file": fname,
                    "details": {
                        "hits": ai_total,
                        "words": words_vi,
                        "per_1k_words": ai_per_1k,
                        "top_markers": dict(ai_breakdown.most_common(4)),
                    },
                })

        if not is_meta_file and (ch_pronoun_hits + ch_calque_hits + ch_ai_hits + ch_acad_hits + ch_opaque_hits) >= 4:
            style_hotspots.append({
                "file": fname,
                "pronoun_calques": ch_pronoun_hits,
                "translationese": ch_calque_hits,
                "ai_tells": ch_ai_hits,
                "academic_stiffness": ch_acad_hits,
                "opaque_calques": ch_opaque_hits,
                "heading_title_case": ch_heading_tc_hits,
                "long_dense_sentences": ch_long_dense,
                "total": ch_pronoun_hits + ch_calque_hits + ch_ai_hits + ch_acad_hits + ch_opaque_hits,
            })

        # 5. Track competing domain term variants across the book
        for group, variants in COMPETING_TERM_GROUPS.items():
            for v in variants:
                c = text_low.count(v)
                if c:
                    book_term_hits[group][v] += c

    # 6. Source-paired chapter checks (group Calibre *_split_NNN files back to base chapter stem)
    paired_chapters_checked = 0
    if src_by_stem:
        grouped_vi: dict[str, dict] = {}
        for ch in vi_chapters:
            base_stem = re.sub(r"_split_\d+$", "", ch["stem"])
            grp = grouped_vi.setdefault(base_stem, {"files": [], "text_parts": [], "chars": 0})
            grp["files"].append(ch["file"])
            grp["text_parts"].append(ch["text"])
            grp["chars"] += ch["chars"]

        for base_stem, grp in grouped_vi.items():
            if _is_front_or_back_matter(base_stem):
                continue
            src_ch = src_by_stem.get(base_stem)
            if not src_ch:
                continue

            # Paragraph-level semantic fidelity tally ONLY on structurally ordered exact 1-to-1 match
            if len(grp["files"]) == 1:
                vi_single = next((c for c in vi_chapters if c["file"] == grp["files"][0]), None)
                src_seq = src_ch.get("block_sequence") or []
                vi_seq = (vi_single.get("block_sequence") or []) if vi_single else []
                structurally_compatible = (
                    bool(vi_single)
                    and bool(src_seq)
                    and len(src_seq) == len(vi_seq)
                    and all(
                        s_cls == v_cls
                        and not (
                            (len(sp.strip()) >= 120 and len(vp.strip()) <= 10)
                            or (len(vp.strip()) >= 120 and len(sp.strip()) <= 10)
                        )
                        for (s_cls, sp), (v_cls, vp) in zip(src_seq, vi_seq)
                    )
                )
                if structurally_compatible:
                    for (s_cls, s_p), (_v_cls, v_p) in zip(src_seq, vi_seq):
                        if s_cls == "heading" or is_bibliography_or_citation(v_p):
                            continue
                        fidelity_exact_paras_checked += 1
                        fid = inspect_bilingual_fidelity(s_p, v_p, "exact_1to1")
                        for h in fid["hard_issues"]:
                            if "scope_qualifier_drop" in h:
                                fidelity_scope_drops += 1
                            elif "negation_drop" in h:
                                fidelity_negation_drops += 1
                            elif "numeric_fact_drop" in h:
                                fidelity_numeric_drops += 1
                        for adv in fid["advisory_issues"]:
                            if "hedge_overcertainty" in adv:
                                fidelity_hedge_advisories += 1
                else:
                    fidelity_approx_chapters_skipped += 1
            else:
                fidelity_approx_chapters_skipped += 1

            if src_ch["chars"] < 600:
                continue
            paired_chapters_checked += 1
            rep_file = grp["files"][0]
            vi_combined_text = " ".join(grp["text_parts"])
            ratio = round(grp["chars"] / max(1, src_ch["chars"]), 3)
            if ratio < 0.72:
                flagged_files.add(rep_file)
                exceptions.append({
                    "severity": "P0_CRITICAL",
                    "code": "suspected_truncation_or_summary",
                    "file": rep_file,
                    "details": {
                        "source_file": src_ch["file"],
                        "translated_files": grp["files"],
                        "source_chars": src_ch["chars"],
                        "translated_chars": grp["chars"],
                        "char_ratio": ratio,
                    },
                })
            src_years, src_pcts = _extract_facts(src_ch["text"])
            vi_years, vi_pcts = _extract_facts(vi_combined_text)
            missing_years = sorted(src_years - vi_years)
            missing_pcts = sorted(src_pcts - vi_pcts)
            total_facts = len(src_years) + len(src_pcts)
            missing_total = len(missing_years) + len(missing_pcts)
            if total_facts >= 3 and (missing_total / total_facts) > 0.15:
                flagged_files.add(rep_file)
                exceptions.append({
                    "severity": "P1_HIGH",
                    "code": "missing_numeric_facts",
                    "file": rep_file,
                    "details": {
                        "source_file": src_ch["file"],
                        "source_facts": total_facts,
                        "missing_count": missing_total,
                        "missing_years": missing_years[:6],
                        "missing_percentages": missing_pcts[:6],
                    },
                })

    # Book-wide inline code/monospace markup preservation check
    src_inline_code_total = sum(c.get("inline_code_tags", 0) for c in src_chapters)
    vi_inline_code_total = sum(c.get("inline_code_tags", 0) for c in vi_chapters)
    if src_inline_code_total >= 20 and vi_inline_code_total < int(src_inline_code_total * 0.25):
        exceptions.append({
            "severity": "P1_HIGH",
            "code": "inline_code_markup_drop",
            "file": "__BOOK_WIDE__",
            "details": {
                "source_inline_code_tags": src_inline_code_total,
                "translated_inline_code_tags": vi_inline_code_total,
                "retention_ratio": round(vi_inline_code_total / max(1, src_inline_code_total), 3),
            },
        })

    # Book-wide checks: competing terminology variant drift & book-wide repeated parentheticals
    term_drifts = []
    for group, counts in book_term_hits.items():
        if len(counts) >= 2:
            term_drifts.append({"concept": group, "variants": dict(counts.most_common())})
    if term_drifts:
        exceptions.append({
            "severity": "P2_POLISH",
            "code": "term_variant_drift",
            "file": "__BOOK_WIDE__",
            "details": {"drifts": term_drifts},
        })

    book_repeated_parens = [{"term": k, "count": v} for k, v in book_paren_counts.most_common(10) if v >= 5]

    sev_counts = Counter(e["severity"] for e in exceptions)
    total_ch = max(1, len(vi_chapters))
    review_pct = round((len(flagged_files) / total_ch) * 100.0, 1)

    return {
        "epub": epub_path,
        "source": source_path,
        "mode": mode,
        "summary": {
            "total_spine_files": len(vi_chapters),
            "paired_chapters_checked": paired_chapters_checked,
            "flagged_files_count": len(flagged_files),
            "exception_review_ratio_pct": review_pct,
            "p0_critical": sev_counts.get("P0_CRITICAL", 0),
            "p1_high": sev_counts.get("P1_HIGH", 0),
            "p2_polish": sev_counts.get("P2_POLISH", 0),
            "code_paras_skipped": sum(c.get("code_paras_skipped", 0) for c in vi_chapters),
            "book_wide_repeated_english_parentheticals": book_repeated_parens,
            "style_health": {
                "generic_pronoun_calques": style_pronoun_total,
                "chapters_with_pronoun_calques": style_pronoun_chapters,
                "translationese_hits": style_trans_total,
                "ai_tell_hits": style_ai_total,
                "academic_stiffness_hits": style_academic_total,
                "opaque_calque_hits": style_opaque_total,
                "heading_title_case_hits": style_heading_tc_total,
                "long_dense_sentences": style_long_dense_total,
                "top_hotspot_chapters": sorted(style_hotspots, key=lambda x: -x["total"])[:5],
            },
            "fidelity_health": {
                "exact_aligned_paras_checked": fidelity_exact_paras_checked,
                "approx_chapters_skipped": fidelity_approx_chapters_skipped,
                "scope_qualifier_drops": fidelity_scope_drops,
                "negation_drops": fidelity_negation_drops,
                "numeric_fact_drops": fidelity_numeric_drops,
                "hedge_overcertainty_advisories": fidelity_hedge_advisories,
                "passive_polarity_suspects": passive_polarity_total,
            },
        },
        "exceptions": sorted(
            exceptions,
            key=lambda e: ({"P0_CRITICAL": 0, "P1_HIGH": 1, "P2_POLISH": 2}[e["severity"]], e["file"], e["code"]),
        ),
        "clean_pass": sev_counts.get("P0_CRITICAL", 0) == 0,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Run 100% offline Exception-Only Bilingual Audit to pinpoint high-risk chapters/paragraphs."
    )
    parser.add_argument("epub_path", help="Path to translated EPUB.")
    parser.add_argument("--source", default=None, help="Optional original source EPUB for chapter ratio & fact recall.")
    parser.add_argument("--mode", choices=("only", "bilingual"), default="only", help="Expected edition mode.")
    parser.add_argument(
        "--keep-en",
        default=None,
        help="Optional file of intentionally kept English terms excluded from untranslated leak / parenthetical flags.",
    )
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any P0_CRITICAL issue is found.")
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    args = parser.parse_args()

    res = audit_epub_exceptions(
        args.epub_path,
        source_path=args.source,
        mode=args.mode,
        keep_en_path=args.keep_en,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        s = res["summary"]
        print(
            f"AUDIT: flagged {s['flagged_files_count']}/{s['total_spine_files']} files "
            f"({s['exception_review_ratio_pct']}%) | P0={s['p0_critical']} P1={s['p1_high']} P2={s['p2_polish']}"
        )
    if args.strict and not res["clean_pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
