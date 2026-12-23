"""100% offline Semantic Fidelity & Book-Safe Plain Vietnamese Inspector.

Implements Step 3 of the Codex-refined architecture:
1. Abbreviation- and decimal-safe Vietnamese/English sentence splitting so metrics and extraction share
   one exact denominator.
2. Compound-morpheme pre-masking so lexicalized Vietnamese words ('sự thật', 'việc làm', 'tính năng',
   'thiết bị', 'chuẩn bị', 'bạn đọc', 'Quý II') never trigger false-positive nominalization or passive flags.
3. Conditional Bilingual Fidelity Checks (ONLY when alignment_confidence is exact_1to1 or anchor_offset):
   - Scope / boundary qualifier drops ('only if', 'only when', 'unless', 'except when', 'provided that')
   - Explicit clausal negation drops ('never', 'cannot', 'must not', 'do not', 'not every', 'no longer')
   - Epistemic hedge over-certainty ('may/might/tend to' upgraded to 'luôn luôn / chắc chắn 100%')
   - Numeric / year / percentage drops (handling 3.5 <-> 3,5 and 1..10 word equivalents)
4. Monolingual advisory passive polarity ('bị' vs 'được') review flags (never auto-replaced).
5. Book-safe Plain Vietnamese checks distilled from design-os-vietnamese while explicitly preserving
   Design 101 print em-dashes ('—') and reasoned 26–34 word book sentences.

Security: 100% pure Python stdlib, zero network imports, emits structured codes and short truncated previews only.
"""

from __future__ import annotations

import re

INLINE_MARKER_RE = re.compile(r"«/?t\d+/?»")

# Abbreviation & initial protection for sentence splitting
_ABBREV_DOT_RE = re.compile(
    r"\b(?:e\.g|i\.e|cf|vs|dr|mr|ms|mrs|prof|st|jr|sr|inc|ltd|co|corp|vol|no|fig|figs|pp|ed|eds|al|etc|"
    r"tp|ths|ts|pgs|gs|cn|ks|tr|q|p|ch|sec)\.",
    re.IGNORECASE,
)
_SINGLE_INITIAL_RE = re.compile(r"\b([A-ZÀ-Ỹ])\.")
_DECIMAL_DOT_RE = re.compile(r"(?<=\d)\.(?=\d)")
_DOT_SENTINEL = "\uE000"

# Natural lexicalized Vietnamese compounds where sự/việc/tính is a bound lexical root, NOT clunky translationese
LEXICALIZED_NOMINAL_EXEMPT_RE = re.compile(
    r"\b(?:"
    r"sự\s+(?:thật|thực|cố|kiện|nghiệp|sống|vật|việc|tình|thể|vụ|tích|ố)|"
    r"việc\s+(?:làm|nhà|ước|riêng|chung|công|tư)|"
    r"tính\s+(?:cách|chất|năng|toán|mạng|từ|danh|sổ|tiền|điểm|giờ|ngày|phí|thuế|lãi|đến|từ|theo|cả|riêng|chung)"
    r")\b",
    re.IGNORECASE,
)

HARMFUL_NOMINAL_CHAIN_RE = re.compile(r"\b(?:sự|việc|tính)\s+[a-zà-ỹ]{2,}\s+[a-zà-ỹ]{2,}", re.IGNORECASE)
HARMFUL_NOMINAL_TOKEN_RE = re.compile(r"\b(?:sự|việc|tính)\s+[a-zà-ỹ]{2,}", re.IGNORECASE)

# Compound words containing 'bị' or 'được' as bound morphemes or post-verbal modal auxiliaries
_PASSIVE_COMPOUND_MASK_RE = re.compile(
    r"\b(?:"
    r"thiết\s+bị|trang\s+bị|chuẩn\s+bị|hậu\s+bị|dự\s+bị|bị\s+cáo|bị\s+đơn|bị\s+can|bị\s+động|bị\s+thương|"
    r"đạt\s+được|thu\s+được|có\s+được|làm\s+được|nhận\s+được|hiểu\s+được|thấy\s+được|"
    r"giành\s+được|tìm\s+được|học\s+được|giữ\s+được|tạo\s+được|xây\s+được|đo\s+được|nắm\s+được"
    r")\b",
    re.IGNORECASE,
)

_BI_POSITIVE_SUSPECT_RE = re.compile(
    r"\bbị\s+(?:thành\s+công|khen\s+thưởng|khen\s+ngợi|thăng\s+chức|thăng\s+tiến|"
    r"vinh\s+danh|tôn\s+vinh|hưởng\s+lợi|trao\s+giải|trao\s+tặng|cải\s+thiện\s+rõ\s+rệt|"
    r"tối\s+ưu\s+hóa\s+thành\s+công|chữa\s+khỏi)\b",
    re.IGNORECASE,
)
_DUOC_CATASTROPHE_SUSPECT_RE = re.compile(
    r"\bđược\s+(?:tử\s+vong|thiệt\s+mạng|phá\s+sản|nhiễm\s+độc|ngộ\s+độc|"
    r"chấn\s+thương\s+nặng|lừa\s+đảo|bức\s+hại|thảm\s+sát)\b",
    re.IGNORECASE,
)

# Book-safe Plain Vietnamese patterns (PLAIN002, PLAIN003, PLAIN004, PLAIN007 adapted for books;
# deliberately EXCLUDES PLAIN001 >25w cap and PLAIN006 em-dash '—' ban to protect Design 101 book prose)
_AUDIT_SCAFFOLD_RE = re.compile(r"\b(?:FACT|INFERENCE|ASSUMPTION|UNKNOWN)\s*:")
_BOOK_META_OPENER_RE = re.compile(
    r"^(?:\s*[“\"'(\[]*)(?:"
    r"cần\s+lưu\s+ý\s+rằng\s*,|"
    r"điều\s+quan\s+trọng\s+cần\s+(?:lưu\s+ý|nhấn\s+mạnh)\s+là\b|"
    r"một\s+điều\s+không\s+thể\s+phủ\s+nhận\s+là\b|"
    r"bản\s+(?:đánh\s+giá|rà\s+soát)\s+này\s+cho\s+thấy\b"
    r")",
    re.IGNORECASE,
)
_BOOK_STACKED_FILLER_RE = re.compile(
    r"\b(?:"
    r"tiến\s+hành\s+thực\s+hiện|"
    r"thực\s+hiện\s+việc\s+[a-zà-ỹ]{2,}|"
    r"tiến\s+hành\s+việc\s+[a-zà-ỹ]{2,}|"
    r"một\s+cách\s+đầy\s+[a-zà-ỹ]{2,}"
    r")\b",
    re.IGNORECASE,
)

# Bilingual fidelity regexes
_EN_SCOPE_QUALIFIER_RE = re.compile(
    r"\b(?:only\s+if|only\s+when|unless|except\s+when|except\s+if|except\s+for|provided\s+that|on\s+condition\s+that)\b",
    re.IGNORECASE,
)
_VI_SCOPE_MARKER_RE = re.compile(
    r"\b(?:"
    r"chỉ\s+khi|chỉ\s+trong\s+trường\s+hợp|duy\s+nhất\s+khi|chỉ\s+đúng\s+khi|chỉ\s+xảy\s+ra\s+khi|"
    r"trừ\s+khi|trừ\s+phi|trừ\s+trường\s+hợp|ngoại\s+trừ|ngoài\s+trừ|"
    r"miễn\s+là|với\s+điều\s+kiện|nếu\s+không|khi\s+và\s+chỉ\s+khi"
    r")\b|"
    r"\bchỉ\b[^.!?;]{1,45}\b(?:nếu|khi)\b",
    re.IGNORECASE,
)

_EN_BENIGN_NEG_IDIOM_RE = re.compile(
    r"\b(?:"
    r"not\s+only|no\s+wonder|no\s+doubt|cannot\s+help\s+but|can['’]t\s+help\s+but|"
    r"not\s+uncommon|not\s+unusual|not\s+unlikely|not\s+insignificant|"
    r"not\s+to\s+mention|none\s+other\s+than|no\s+less\s+than|no\s+more\s+than\s+a\s+few|"
    r"why\s+not\b|or\s+not\b|whether\s+or\s+not"
    r")\b",
    re.IGNORECASE,
)
_EN_STRONG_NEGATION_RE = re.compile(
    r"\b(?:"
    r"never|neither|cannot|can['’]t|must\s+not|mustn['’]t|"
    r"do\s+not|don['’]t|does\s+not|doesn['’]t|did\s+not|didn['’]t|"
    r"will\s+not|won['’]t|should\s+not|shouldn['’]t|would\s+not|wouldn['’]t|"
    r"is\s+not|isn['’]t|are\s+not|aren['’]t|was\s+not|wasn['’]t|were\s+not|weren['’]t|"
    r"not\s+every|not\s+all|not\s+always|no\s+longer|nowhere"
    r")\b",
    re.IGNORECASE,
)
_VI_NEGATION_MARKER_RE = re.compile(
    r"\b(?:"
    r"không|chẳng|chả|chưa|chớ|đừng|đâu\s+có|hết\s+còn|không\s+còn|chấm\s+dứt|"
    r"ngừng|tránh|cấm|từ\s+chối|bác\s+bỏ|phủ\s+nhận|thiếu|vắng|ngoài\s+tầm|"
    r"vô\s+[a-zà-ỹ]{2,}|phi\s+[a-zà-ỹ]{2,}|bất\s+[a-zà-ỹ]{2,}|khó\s+lòng|hiếm\s+khi|ít\s+khi"
    r")\b",
    re.IGNORECASE,
)

_EN_HEDGE_RE = re.compile(
    r"\b(?:may|might|could|tend\s+to|tends\s+to|tended\s+to|often|usually|sometimes|occasionally|rarely|seldom|unlikely|perhaps|possibly|suggests\s+that|hypothesis)\b",
    re.IGNORECASE,
)
_EN_STRONG_CERTAINTY_RE = re.compile(
    r"\b(?:always|never|must|certainly|undeniably|inevitably|100%)\b",
    re.IGNORECASE,
)
_VI_ABSOLUTE_OVERCERTAINTY_RE = re.compile(
    r"\b(?:luôn\s+luôn|chắc\s+chắn\s+100%|tuyệt\s+đối\s+phải|tất\s+yếu\s+phải|không\s+bao\s+giờ\s+sai)\b",
    re.IGNORECASE,
)
_VI_HEDGE_MARKER_RE = re.compile(
    r"\b(?:có\s+thể|thường|đôi\s+khi|thỉnh\s+thoảng|hiếm\s+khi|ít\s+khi|xu\s+hướng|nhiều\s+khả\s+năng|dường\s+như|có\s+lẽ|gợi\s+ý|giả\s+thuyết)\b",
    re.IGNORECASE,
)

_NUM_WORD_EQUIV: dict[str, tuple[str, ...]] = {
    "0": ("không", "zero"),
    "1": ("một",),
    "2": ("hai",),
    "3": ("ba",),
    "4": ("bốn",),
    "6": ("sáu",),
    "7": ("bảy",),
    "8": ("tám",),
    "9": ("chín",),
    "10": ("mười",),
    "12": ("mười hai",),
    "15": ("mười lăm",),
    "20": ("hai mươi",),
    "50": ("năm mươi", "một nửa"),
    "100": ("một trăm",),
    "1000": ("một nghìn", "một ngàn"),
}

_CALENDAR_NAM_RE = re.compile(
    r"(?:"
    r"\bnăm\s+(?:nay|ngoái|sau|trước|tới|qua|mới|cũ|đầu|cuối|học|tài\s+chính|tài\s+khóa|ngân\s+sách|"
    r"dương\s+lịch|âm\s+lịch|nhuận|ánh\s+sáng|kế\s+tiếp|tiếp\s+theo|vừa\s+qua|vừa\s+rồi|đó|ấy|này|kia|xưa|\d{4})\b|"
    r"\b(?:hằng|hàng|mỗi|các|nhiều|vài|mấy|qua\s+các|nửa|tròn|quanh|\d+|"
    r"một|mốt|hai|ba|bốn|tư|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|nghìn|ngàn|triệu|tỷ)\s+năm\b|"
    r"\b(?:trong|suốt|theo|đầu|cuối|giữa|cả|sang)\s+năm\b(?=\s*(?:trời|ròng)\b|\s*[,.;:!?)]|\s*$)"
    r")",
    re.IGNORECASE,
)


def strip_inline_markers(text: str) -> str:
    return re.sub(r"\s+", " ", INLINE_MARKER_RE.sub(" ", text or "")).strip()


def split_sentences_vi(text: str) -> list[str]:
    """Split Vietnamese/English prose into sentences without breaking on decimals or common abbreviations."""
    clean = strip_inline_markers(text)
    if not clean:
        return []
    masked = _DECIMAL_DOT_RE.sub(_DOT_SENTINEL, clean)
    # Mask every dot in the abbreviation (including the internal dot in ``e.g.``),
    # otherwise a later sentence split would still create ``e`` / ``g`` fragments.
    masked = _ABBREV_DOT_RE.sub(lambda m: m.group(0).replace(".", _DOT_SENTINEL), masked)
    masked = _SINGLE_INITIAL_RE.sub(lambda m: m.group(1) + _DOT_SENTINEL, masked)
    parts = [p.replace(_DOT_SENTINEL, ".").strip() for p in re.split(r"[.!?…]+", masked)]
    return [p for p in parts if p]


def mask_lexicalized_nominals(text: str) -> str:
    """Mask natural everyday Vietnamese compounds ('sự thật', 'việc làm', 'tính năng') before counting nominalizations."""
    clean = strip_inline_markers(text)
    return LEXICALIZED_NOMINAL_EXEMPT_RE.sub(" _LEX_ ", clean)


def count_harmful_nominal_chains(text: str) -> int:
    masked = mask_lexicalized_nominals(text)
    return len(HARMFUL_NOMINAL_CHAIN_RE.findall(masked))


def count_harmful_nominal_tokens(text: str) -> int:
    masked = mask_lexicalized_nominals(text)
    return len(HARMFUL_NOMINAL_TOKEN_RE.findall(masked))


def count_long_dense_sentences_unified(
    text: str,
    long_word_threshold: int = 35,
    clause_word_threshold: int = 25,
    clause_punct_threshold: int = 5,
) -> tuple[int, int, list[int]]:
    """Unified sentence-length & dense-clause counter used by BOTH reporting metrics and ticket extraction.

    Preserves natural 26–34w reasoned book sentences (up to 4 commas/semicolons or em-dashes),
    while catching sentences >= 35 words or 25–34w sentences overloaded with >= 5 commas/semicolons.
    Returns (long_ge_threshold_count, dense_or_long_count, all_valid_sentence_lengths).
    """
    long_cnt = 0
    dense_cnt = 0
    lengths: list[int] = []
    for sent in split_sentences_vi(text):
        words = len(sent.split())
        if words >= 5:
            lengths.append(words)
        punct = sent.count(",") + sent.count(";")
        if words >= long_word_threshold:
            long_cnt += 1
            dense_cnt += 1
        elif words >= clause_word_threshold and punct >= clause_punct_threshold:
            dense_cnt += 1
    return long_cnt, dense_cnt, lengths


def inspect_passive_polarity_vi(vi_text: str) -> list[str]:
    """Return advisory passive-polarity suspect codes ('bị' + positive or 'được' + catastrophe) after masking compounds."""
    clean = strip_inline_markers(vi_text)
    if not clean:
        return []
    masked = _PASSIVE_COMPOUND_MASK_RE.sub(" _CMP_ ", clean)
    flags: list[str] = []
    m_bi = _BI_POSITIVE_SUSPECT_RE.search(masked)
    if m_bi:
        flags.append(f"passive_polarity_suspect:bi_positive:{m_bi.group(0).lower()}")
    m_duoc = _DUOC_CATASTROPHE_SUSPECT_RE.search(masked)
    if m_duoc:
        flags.append(f"passive_polarity_suspect:duoc_catastrophe:{m_duoc.group(0).lower()}")
    return flags


def inspect_book_plain_vi(vi_text: str, is_heading: bool = False) -> list[str]:
    """Book-safe subset of Plain Vietnamese rules (preserves Design 101 em-dashes '—' and 26–34w reasoned sentences)."""
    clean = strip_inline_markers(vi_text)
    if not clean:
        return []
    reasons: list[str] = []
    if _AUDIT_SCAFFOLD_RE.search(clean):
        reasons.append("book_plain:audit_scaffold_leak")
    if not is_heading:
        if _BOOK_META_OPENER_RE.search(clean):
            reasons.append("book_plain:empty_meta_opener")
        if _BOOK_STACKED_FILLER_RE.search(clean):
            reasons.append("book_plain:stacked_filler_verbs")
        for sent in split_sentences_vi(clean):
            paren_pairs = min(sent.count("("), sent.count(")"))
            if paren_pairs > 3:
                reasons.append("book_plain:excessive_parentheses_gt3")
                break
    return reasons


def _extract_meaningful_en_numbers(src_en: str) -> list[tuple[str, bool]]:
    """Return list of (normalized_digits, is_percent) from English prose."""
    clean = strip_inline_markers(src_en)
    out: list[tuple[str, bool]] = []
    seen: set[tuple[str, bool]] = set()
    for m in re.finditer(r"(?<![A-Za-z0-9])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*(%?)", clean):
        int_part = m.group(1).replace(",", "")
        dec_part = m.group(2)
        is_pct = bool(m.group(3) == "%")
        norm = f"{int_part}.{dec_part}" if dec_part else int_part
        if len(norm) > 24:
            continue
        key = (norm, is_pct)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


_VI_NUMBER_TOKEN_RE = re.compile(
    r"(?<![0-9])("
    r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|"
    r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|"
    r"\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d+)?|"
    r"\d+(?:[.,]\d+)?"
    r")(?:\s*(%|phần\s+trăm\b))?",
    re.IGNORECASE,
)


def _extract_normalized_vi_numbers(vi_clean_low: str) -> set[tuple[str, bool]]:
    """Tokenize complete Vietnamese numeric literals so '5' never matches inside '5 000', '5.000', or '3,5'."""
    found: set[tuple[str, bool]] = set()
    for m in _VI_NUMBER_TOKEN_RE.finditer(vi_clean_low):
        raw = m.group(1)
        has_pct = bool(m.group(2))
        norms: list[str] = []
        if " " in raw or "\u00a0" in raw:
            compact = raw.replace(" ", "").replace("\u00a0", "")
            norms.append(compact.replace(",", "."))
        elif "." in raw and "," in raw:
            if raw.rfind(",") > raw.rfind("."):
                norms.append(raw.replace(".", "").replace(",", "."))
            else:
                norms.append(raw.replace(",", ""))
        elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
            norms.append(raw.replace(".", ""))
            if raw.count(".") == 1:
                norms.append(raw)
        elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", raw):
            norms.append(raw.replace(",", ""))
            if raw.count(",") == 1:
                norms.append(raw.replace(",", "."))
        else:
            norms.append(raw.replace(",", "."))
        for n_val in norms:
            found.add((n_val, False))
            if has_pct:
                found.add((n_val, True))
    return found


def _vi_contains_number(vi_clean_low: str, norm_num: str, is_pct: bool) -> bool:
    vi_nums = _extract_normalized_vi_numbers(vi_clean_low)
    if (norm_num, is_pct) in vi_nums:
        return True

    _num_pre = r"(?<!mười\s)(?<!mươi\s)(?<!lẻ\s)(?<!linh\s)(?<!trăm\s)(?<!nghìn\s)(?<!ngàn\s)"
    _num_post = r"(?!\s*(?:một|mốt|hai|ba|bốn|tư|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|nghìn|ngàn|triệu|tỷ|lẻ|linh)\b)"

    # Special handling for 5 ('năm'): preserve "năm năm" ("5 years") while masking "lẻ/linh năm năm" ("105 years") and calendar-year 'năm'
    if norm_num == "5":
        pre_masked = re.sub(r"\b(?:lẻ|linh)\s+năm\s+năm\b", " lẻ năm _YEAR_ ", vi_clean_low)
        pre_masked = re.sub(rf"{_num_pre}\bnăm\s+năm\b", " năm _YEAR_ ", pre_masked)
        masked_vi = _CALENDAR_NAM_RE.sub(" _YEAR_ ", pre_masked)
        if is_pct:
            return bool(re.search(rf"{_num_pre}\bnăm\s+phần\s+trăm\b", masked_vi))
        return bool(re.search(rf"{_num_pre}\bnăm\b{_num_post}", masked_vi))

    # Check unambiguous Vietnamese number words (guarding against compound teens/tens/hundreds like 'mười hai', 'hai mươi ba', 'một trăm lẻ năm')
    word_equivs = _NUM_WORD_EQUIV.get(norm_num, ())
    for w in word_equivs:
        if w == "một nửa":
            if is_pct and norm_num == "50" and re.search(rf"\b{re.escape(w)}\b", vi_clean_low):
                return True
        elif not is_pct:
            if re.search(rf"{_num_pre}\b{re.escape(w)}\b{_num_post}", vi_clean_low):
                return True
        else:
            if re.search(rf"{_num_pre}\b{re.escape(w)}\b{_num_post}\s+phần\s+trăm\b", vi_clean_low):
                return True
    return False


def inspect_bilingual_fidelity(
    src_en: str,
    vi_text: str,
    alignment_confidence: str = "exact_1to1",
) -> dict:
    """Inspect English -> Vietnamese semantic fidelity, gated strictly by alignment_confidence.

    Never compares against src_en when alignment_confidence is 'proportional_approx' or 'unaligned',
    preventing false edits from shifted neighboring English paragraphs.
    """
    vi_clean = strip_inline_markers(vi_text)
    passive_flags = inspect_passive_polarity_vi(vi_clean)

    trusted_align = alignment_confidence in ("exact_1to1", "anchor_offset") and bool((src_en or "").strip())
    if not trusted_align:
        return {
            "status": "skipped_untrusted_alignment",
            "bilingual_checked": False,
            "hard_issues": [],
            "advisory_issues": passive_flags,
        }

    en_clean = strip_inline_markers(src_en)
    vi_low = vi_clean.lower()
    hard_issues: list[str] = []
    advisory_issues: list[str] = list(passive_flags)

    # 1. Conditional boundary / scope qualifier preservation (strictly monotonic: issues(c+1) is a strict subset of issues(c))
    en_scopes = [re.sub(r"\s+", " ", m.group(0).lower()) for m in _EN_SCOPE_QUALIFIER_RE.finditer(en_clean)]
    if en_scopes:
        vi_scope_cnt = len(_VI_SCOPE_MARKER_RE.findall(vi_clean))
        for k in range(vi_scope_cnt + 1, len(en_scopes) + 1):
            if k == 1:
                hard_issues.append(f"fidelity:scope_qualifier_drop:{en_scopes[0]}")
            else:
                hard_issues.append(f"fidelity:scope_qualifier_drop:occurrence_{k}:{en_scopes[k - 1]}")

    # 2. Explicit clausal negation preservation (strictly monotonic: issues(c+1) is a strict subset of issues(c))
    en_wo_benign = _EN_BENIGN_NEG_IDIOM_RE.sub(" ", en_clean)
    en_negs = [re.sub(r"\s+", " ", m.group(0).lower()) for m in _EN_STRONG_NEGATION_RE.finditer(en_wo_benign)]
    if en_negs:
        vi_neg_cnt = len(_VI_NEGATION_MARKER_RE.findall(vi_clean))
        for k in range(vi_neg_cnt + 1, len(en_negs) + 1):
            if k == 1:
                hard_issues.append(f"fidelity:negation_drop:{en_negs[0]}")
            else:
                hard_issues.append(f"fidelity:negation_drop:occurrence_{k}:{en_negs[k - 1]}")

    # 3. Epistemic hedge over-certainty ('may/might/tend to' -> 'luôn luôn / chắc chắn 100%')
    if _EN_HEDGE_RE.search(en_clean) and not _EN_STRONG_CERTAINTY_RE.search(en_clean):
        if _VI_ABSOLUTE_OVERCERTAINTY_RE.search(vi_clean) and not _VI_HEDGE_MARKER_RE.search(vi_clean):
            advisory_issues.append("fidelity:hedge_overcertainty")

    # 4. Numeric / percentage / year fact preservation (emit one granular issue <=52 chars per missing number so regressions never hide)
    for norm_num, is_pct in _extract_meaningful_en_numbers(en_clean):
        if not _vi_contains_number(vi_low, norm_num, is_pct):
            tok = f"{norm_num}%" if is_pct else norm_num
            tok = tok[:21] + "..." if len(tok) > 24 else tok
            hard_issues.append(f"fidelity:numeric_fact_drop:{tok}")

    return {
        "status": "checked",
        "bilingual_checked": True,
        "hard_issues": hard_issues,
        "advisory_issues": advisory_issues,
    }
