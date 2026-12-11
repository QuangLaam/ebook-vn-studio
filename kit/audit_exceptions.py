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

from kit.compare_books import _resolve_spine_and_ncx
from kit.extract_glossary import select_domain_packs
from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members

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
            for p in root.findall(f".//{{{XHTML_NS}}}p"):
                txt = " ".join("".join(p.itertext()).split())
                if txt:
                    paras.append({"text": txt, "lang": p.get("lang") or ""})
            body = root.find(f".//{{{XHTML_NS}}}body")
            full_text = " ".join("".join(body.itertext()).split()) if body is not None else " ".join(x["text"] for x in paras)
            stem = os.path.splitext(posixpath.basename(path))[0].lower()
            chapters.append({
                "file": path,
                "stem": stem,
                "paras": paras,
                "text": full_text,
                "chars": len(full_text),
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
) -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"Translated EPUB not found: {epub_path}")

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

    for idx, ch in enumerate(vi_chapters):
        fname = ch["file"]
        stem = ch["stem"]
        text = ch["text"]
        text_low = text.lower()
        is_meta_file = _is_front_or_back_matter(stem)

        # 1. Repeated English parenthetical clutter within a chapter
        ch_parens: Counter[str] = Counter()
        for m in re.finditer(r"\(([A-Za-z][A-Za-z0-9\s’'-]{4,42})\)", text):
            inner = " ".join(m.group(1).split())
            if VI_DIACRITIC_RE.search(inner):
                continue
            if BENIGN_PAREN_RE.search(inner):
                continue
            # Require at least one letter-rich term (not pure roman numeral/acronym)
            if len(re.findall(r"[A-Za-z]", inner)) < 5:
                continue
            key = inner.lower()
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

        # 3. Untranslated English prose leaks (mode == only, skip front/back matter)
        if mode == "only" and not is_meta_file:
            en_leaks = []
            for p_idx, p in enumerate(ch["paras"]):
                pt = p["text"]
                if VI_DIACRITIC_RE.search(pt):
                    continue
                no_urls = re.sub(r"https?://\S+|\S+@\S+", "", pt)
                en_words = re.findall(r"\b[A-Za-z]{4,}\b", no_urls)
                if len(en_words) >= 7:
                    en_leaks.append({"para_index": p_idx, "en_words": len(en_words), "preview": _preview(pt)})
            if en_leaks:
                flagged_files.add(fname)
                exceptions.append({
                    "severity": "P0_CRITICAL",
                    "code": "untranslated_english_leak",
                    "file": fname,
                    "details": {"count": len(en_leaks), "samples": en_leaks[:3]},
                })

        # 4. Translationese density hotspot per chapter
        words_vi = len(re.findall(r"\b[^\W\d_]+\b", text))
        if words_vi >= 250 and not is_meta_file:
            calque_total = 0
            calque_breakdown: Counter[str] = Counter()
            for pat, label in TRANSLATIONESE_PATTERNS:
                cnt = len(pat.findall(text))
                if cnt:
                    calque_total += cnt
                    calque_breakdown[label] += cnt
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
            if not src_ch or src_ch["chars"] < 600:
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
            "book_wide_repeated_english_parentheticals": book_repeated_parens,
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
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any P0_CRITICAL issue is found.")
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    args = parser.parse_args()

    res = audit_epub_exceptions(args.epub_path, source_path=args.source, mode=args.mode)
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
