"""100% offline Vietnamese linguistics, tone-placement, encoding, and embedded font inspector.

Distilled from design-os-vietnamese (pure Python stdlib, zero network imports):
  - Open-syllable oa/oe/uy tone normalization (default: traditional book style 'old')
  - Invariant qu+y tone repair (qúy -> quý) with foreign-word protection (Chloé, Zoé)
  - Legacy encoding / UTF-8 mojibake detection (ENC001)
  - Binary TrueType/OpenType (.ttf/.otf) cmap Format 4 & Format 12 Vietnamese glyph check
"""

import re
import struct
import zipfile

DEFAULT_TONE_STYLE = "old"

VN_CHAR = (
    r"a-zA-ZăâđêôơưĂÂĐÊÔƠƯ"
    r"áàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩị"
    r"óòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ"
    r"ÁÀẢÃẠẤẦẨẪẬẮẰẲẴẶÉÈẺẼẸẾỀỂỄỆÍÌỈĨỊ"
    r"ÓÒỎÕỌỐỒỔỖỘỚỜỞỠỢÚÙỦŨỤỨỪỬỮỰÝỲỶỸỴ"
)

TONE_OLD_RE = re.compile(rf"(?<![{VN_CHAR}])[{VN_CHAR}]*[òóỏõọÒÓỎÕỌ][aeAE](?![{VN_CHAR}])")
TONE_OLD_UY_RE = re.compile(rf"(?<![{VN_CHAR}])[{VN_CHAR}]*(?<![qQ])[ùúủũụÙÚỦŨỤ][yY](?![{VN_CHAR}])")
TONE_NEW_RE = re.compile(rf"(?<![{VN_CHAR}])[{VN_CHAR}]*[oO][àáảãạèéẻẽẹÀÁẢÃẠÈÉẺẼẸ](?![{VN_CHAR}])")
TONE_NEW_UY_RE = re.compile(rf"(?<![{VN_CHAR}])[{VN_CHAR}]*(?<![qQ])[uU][ỳýỷỹỵỲÝỶỸỴ](?![{VN_CHAR}])")

_OLD_TO_NEW_PAIRS = {
    # oa
    "òa": "oà", "óa": "oá", "ỏa": "oả", "õa": "oã", "ọa": "oạ",
    "Òa": "Oà", "Óa": "Oá", "Ỏa": "Oả", "Õa": "Oã", "Ọa": "Oạ",
    "ÒA": "OÀ", "ÓA": "OÁ", "ỎA": "OẢ", "ÕA": "OÃ", "ỌA": "OẠ",
    # oe
    "òe": "oè", "óe": "oé", "ỏe": "oẻ", "õe": "oẽ", "ọe": "oẹ",
    "Òe": "Oè", "Óe": "Oé", "Ỏe": "Oẻ", "Õe": "Oẽ", "Ọe": "Oẹ",
    "ÒE": "OÈ", "ÓE": "OÉ", "ỎE": "OẺ", "ÕE": "OẼ", "ỌE": "OẸ",
    # uy
    "ùy": "uỳ", "úy": "uý", "ủy": "uỷ", "ũy": "uỹ", "ụy": "uỵ",
    "Ùy": "Uỳ", "Úy": "Uý", "Ủy": "Uỷ", "Ũy": "Uỹ", "Ụy": "Uỵ",
    "ÙY": "UỲ", "ÚY": "UÝ", "ỦY": "UỶ", "ŨY": "UỸ", "ỤY": "UỴ",
}
_NEW_TO_OLD_PAIRS = {v: k for k, v in _OLD_TO_NEW_PAIRS.items()}

INVARIANT_QUY_MAP = {
    "qùy": "quỳ", "qúy": "quý", "qủy": "quỷ", "qũy": "quỹ", "qụy": "quỵ",
    "Qùy": "Quỳ", "Qúy": "Quý", "Qủy": "Quỷ", "Qũy": "Quỹ", "Qụy": "Quỵ",
    "QÙY": "QUỲ", "QÚY": "QUÝ", "QỦY": "QUỶ", "QŨY": "QUỸ", "QỤY": "QUỴ",
}
INVARIANT_QUY_RE = re.compile(
    rf"(?<![{VN_CHAR}])({'|'.join(INVARIANT_QUY_MAP)})(?![{VN_CHAR}])"
)

FOREIGN_WORD_GUARD_RE = re.compile(
    r"[fjwzFJWZ]|^(?:chl|br|cl|dr|fl|fr|gl|gr|pl|pr|sc|sk|sl|sm|sn|sp|st|sw)",
    re.IGNORECASE,
)

MOJIBAKE_RE = re.compile(
    r"(?:Ã¡|Ã\xa0|áº¡|áº£|Ã£|Ã¢|áº¥|áº§|áº©|áº«|áº­|Äƒ|áº¯|áº±|áº³|áºµ|áº·|"
    r"Ã©|Ã¨|áº¹|áº»|áº½|Ãª|áº¿|á»[\x81\x9d\xa0]|á»ƒ|á»…|á»‡|Ä‘|Ä\x90|Æ°|á»©|á»«|á»­|á»¯|á»±|"
    r"Æ¡|á»›|á»Ÿ|á»¡|á»£|Ã´|á»‘|á»“|á»•|á»—|á»™)"
)

# All 134 precomposed Vietnamese letters (132 accented/modified vowels + Đ/đ)
REQUIRED_VI_LETTERS = (
    "ăâđêôơưĂÂĐÊÔƠƯ"
    "áàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩị"
    "óòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ"
    "ÁÀẢÃẠẤẦẨẪẬẮẰẲẴẶÉÈẺẼẸẾỀỂỄỆÍÌỈĨỊ"
    "ÓÒỎÕỌỐỒỔỖỘỚỜỞỠỢÚÙỦŨỤỨỪỬỮỰÝỲỶỸỴ"
)
KNOWN_Y_GAP = "ỲỳỴỵỶỷỸỹ"


def fix_invariant_tones(text: str) -> tuple[str, int]:
    """Repair misplaced tone marks on invariant qu+y syllables (e.g., qúy -> quý)."""
    changes = 0

    def _repl(match: re.Match) -> str:
        nonlocal changes
        word = match.group(1)
        fixed = INVARIANT_QUY_MAP.get(word, word)
        if fixed != word:
            changes += 1
        return fixed

    out = INVARIANT_QUY_RE.sub(_repl, text)
    return out, changes


def normalize_tone_style(text: str, style: str = DEFAULT_TONE_STYLE) -> tuple[str, int]:
    """Normalize open-syllable oa/oe/uy tone placement to 'old' (hòa) or 'new' (hoà)."""
    if style not in ("old", "new"):
        return text, 0

    out, changes = fix_invariant_tones(text)
    mapping = _NEW_TO_OLD_PAIRS if style == "old" else _OLD_TO_NEW_PAIRS

    def _replace_word(match: re.Match) -> str:
        nonlocal changes
        word = match.group(0)
        if FOREIGN_WORD_GUARD_RE.search(word):
            return word
        for src, dst in mapping.items():
            if word.endswith(src):
                changes += 1
                return word[: -len(src)] + dst
        return word

    if style == "old":
        out = TONE_NEW_RE.sub(_replace_word, out)
        out = TONE_NEW_UY_RE.sub(_replace_word, out)
    else:
        out = TONE_OLD_RE.sub(_replace_word, out)
        out = TONE_OLD_UY_RE.sub(_replace_word, out)
    return out, changes


def inspect_tone_and_encoding(text: str, expected_style: str = DEFAULT_TONE_STYLE) -> dict:
    """Inspect text for UTF-8 mojibake, invariant tone errors, and oa/oe/uy style drift."""
    mojibake_hits = len(MOJIBAKE_RE.findall(text))
    invariant_tone_errors = len(INVARIANT_QUY_RE.findall(text))

    old_words = [
        m.group(0)
        for regex in (TONE_OLD_RE, TONE_OLD_UY_RE)
        for m in regex.finditer(text)
        if not FOREIGN_WORD_GUARD_RE.search(m.group(0))
    ]
    new_words = [
        m.group(0)
        for regex in (TONE_NEW_RE, TONE_NEW_UY_RE)
        for m in regex.finditer(text)
        if not FOREIGN_WORD_GUARD_RE.search(m.group(0))
    ]

    old_cnt = len(old_words)
    new_cnt = len(new_words)
    drift_cnt = new_cnt if expected_style == "old" else old_cnt

    return {
        "mojibake_hits": mojibake_hits,
        "invariant_tone_errors": invariant_tone_errors,
        "old_style_words": old_cnt,
        "new_style_words": new_cnt,
        "non_conforming_tone_words": invariant_tone_errors + drift_cnt,
    }


def _extract_sfnt_cmap_ranges(data: bytes) -> list[tuple[int, int]]:
    if len(data) < 12:
        raise ValueError("file too short to be a TTF/OTF font")
    _sfnt_version, num_tables = struct.unpack(">IH", data[:6])
    cmap_offset = None
    for i in range(num_tables):
        rec_pos = 12 + i * 16
        if rec_pos + 16 > len(data):
            break
        tag, _checksum, offset, _length = struct.unpack(">4sIII", data[rec_pos : rec_pos + 16])
        if tag == b"cmap":
            cmap_offset = offset
            break
    if cmap_offset is None or cmap_offset + 4 > len(data):
        raise ValueError("no cmap table found")

    _version, num_subtables = struct.unpack(">HH", data[cmap_offset : cmap_offset + 4])
    ranges: list[tuple[int, int]] = []
    for i in range(num_subtables):
        sub_rec = cmap_offset + 4 + i * 8
        if sub_rec + 8 > len(data):
            break
        platform_id, _encoding_id, sub_offset = struct.unpack(">HHI", data[sub_rec : sub_rec + 8])
        if platform_id not in (0, 3):
            continue
        pos = cmap_offset + sub_offset
        if pos + 2 > len(data):
            continue
        fmt = struct.unpack(">H", data[pos : pos + 2])[0]
        if fmt == 4 and pos + 14 <= len(data):
            seg_count_x2 = struct.unpack(">H", data[pos + 6 : pos + 8])[0]
            seg_count = seg_count_x2 // 2
            end_codes_pos = pos + 14
            start_codes_pos = end_codes_pos + seg_count_x2 + 2
            if start_codes_pos + seg_count_x2 > len(data):
                continue
            end_codes = struct.unpack(f">{seg_count}H", data[end_codes_pos : end_codes_pos + seg_count_x2])
            start_codes = struct.unpack(f">{seg_count}H", data[start_codes_pos : start_codes_pos + seg_count_x2])
            for s, e in zip(start_codes, end_codes):
                if s != 0xFFFF:
                    ranges.append((s, e))
        elif fmt == 12 and pos + 16 <= len(data):
            num_groups = struct.unpack(">I", data[pos + 12 : pos + 16])[0]
            grp_pos = pos + 16
            for _ in range(num_groups):
                if grp_pos + 12 > len(data):
                    break
                s, e, _gid = struct.unpack(">III", data[grp_pos : grp_pos + 12])
                ranges.append((s, e))
                grp_pos += 12
    if not ranges:
        raise ValueError("no Unicode cmap subtables found")
    return ranges


def inspect_ttf_otf_bytes(data: bytes) -> dict:
    """Inspect binary TTF/OTF bytes for full 134-letter Vietnamese cmap coverage + U+20AB."""
    try:
        ranges = _extract_sfnt_cmap_ranges(data)
    except ValueError as exc:
        return {
            "valid_sfnt": False,
            "ok": False,
            "missing_count": len(REQUIRED_VI_LETTERS),
            "missing_sample": list(REQUIRED_VI_LETTERS[:12]),
            "missing_y_diacritics": list(KNOWN_Y_GAP),
            "has_dong_sign": False,
            "error": str(exc),
        }

    def _covered(cp: int) -> bool:
        return any(start <= cp <= end for start, end in ranges)

    missing = [ch for ch in REQUIRED_VI_LETTERS if not _covered(ord(ch))]
    return {
        "valid_sfnt": True,
        "ok": len(missing) == 0,
        "missing_count": len(missing),
        "missing_sample": missing[:12],
        "missing_y_diacritics": [ch for ch in KNOWN_Y_GAP if ch in missing],
        "has_dong_sign": _covered(0x20AB),
        "error": None,
    }


def inspect_epub_embedded_fonts(zf: zipfile.ZipFile) -> dict:
    """Inspect all embedded .ttf/.otf font files inside an open EPUB ZipFile."""
    font_members = sorted(
        n for n in zf.namelist() if n.lower().endswith((".ttf", ".otf"))
    )
    incomplete: list[dict] = []
    for member in font_members:
        report = inspect_ttf_otf_bytes(zf.read(member))
        if not report["ok"]:
            report["file"] = member
            incomplete.append(report)
    return {
        "fonts_checked": len(font_members),
        "incomplete_fonts": incomplete,
        "ok": len(incomplete) == 0,
    }
