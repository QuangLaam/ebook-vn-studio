"""Build a safe, longest-first Ebook Translator glossary from the Vietnamese domain bank + optional book overrides.

IMPORTANT: Calibre Ebook Translator's Glossary.replace() performs case-sensitive substring
str.replace() with NO word boundaries, and any `Term\\nTerm` entry FREEZES that English phrase
untranslated. Therefore:
  1. Never emit short/ambiguous tokens (< 6 chars or bare 2-7 char ALL-CAPS) that collide inside words.
  2. Never auto-freeze English headings or translatable noun phrases (`Term\\nTerm`) into glossary.txt;
     only emit curated English -> Vietnamese pairs (from `--domain-bank` and `--extra`) by default,
     and report recurring book-specific proper nouns in `review_candidates` for optional curation.
  3. Always sort entries LONGEST source phrase first so longer terms match before substrings.
  4. Keep target Vietnamese terms clean and single-choice (no repeated `(English)` parenthetical tails
     or `A / B` slash options that stamp robotic clutter into every occurrence via str.replace()).
"""

import argparse
import json
import os
import re
import sys
import zipfile
from collections import Counter

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.security import localname, parse_xml_safe, validate_zip_members
from kit.vi_linguistics import DEFAULT_TONE_STYLE, normalize_tone_style

DEFAULT_DOMAIN_BANK = os.path.join(REPO_ROOT, "kit", "assets", "domain_glossary_vi.txt")
DEFAULT_DOMAIN_PACKS_JSON = os.path.join(REPO_ROOT, "kit", "assets", "domain_packs_vi.json")
DEFAULT_CALIBRE_GLOSSARY = os.path.expanduser(
    "~/Library/Preferences/calibre/plugins/ebook-translator/glossary.txt"
)

COMMON_STARTERS = frozenset({
    "The", "This", "That", "These", "Those", "When", "Where", "While", "What", "Which", "Who",
    "Why", "How", "In", "On", "At", "To", "For", "From", "With", "Without", "By", "As", "If",
    "But", "And", "Or", "So", "Yet", "Nor", "Not", "No", "Yes", "We", "You", "They", "He", "She",
    "It", "Our", "Your", "Their", "His", "Her", "Its", "My", "Chapter", "Part", "Section",
    "Figure", "Table", "Appendix", "Introduction", "Preface", "Acknowledgements", "Conclusion",
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
    "Saturday", "Sunday", "However", "Therefore", "Moreover", "Furthermore", "Meanwhile",
    "Although", "Because", "Since", "Even", "Every", "Many", "Some", "Most", "All", "One", "Two",
    "Question", "Bonus", "Answers", "Feedback", "Remember", "Tip", "Warning", "Technical",
    "Dummies", "Index", "Glossary",
})

NON_PROPER_TITLE_WORDS = frozenset({
    "Your", "My", "Our", "Their", "People", "Thinking", "Skills", "World", "Head", "Minds",
    "Ideas", "Like", "Is", "Are", "Was", "Were", "Be", "Been", "Being", "About", "Into", "Over",
    "Under", "Between", "Through", "Against", "During", "Before", "After",
})


def load_glossary_bank(bank_path: str) -> list[tuple[str, str]]:
    """Load 2-line Bookfere glossary pairs from a text file."""
    if not bank_path or not os.path.exists(bank_path):
        return []
    with open(bank_path, "r", encoding="utf-8") as f:
        raw = f.read().strip().lstrip("\ufeff")
    if not raw:
        return []
    pairs: list[tuple[str, str]] = []
    for block in re.split(r"\n{2,}", raw):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        src = lines[0]
        dst = lines[1] if len(lines) >= 2 else src
        pairs.append((src, dst))
    return pairs


def load_keep_en_terms(path: str | None) -> list[str]:
    """Load English terms to keep verbatim from a 1-line-per-term or 2-line Bookfere glossary file."""
    if not path or not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read().strip().lstrip("\ufeff")
    if not raw:
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for block in re.split(r"\n{2,}", raw):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        if not lines:
            continue
        if len(lines) == 2 and lines[0] == lines[1]:
            cands = [lines[0]]
        else:
            cands = lines
        for cand in cands:
            if cand not in seen:
                seen.add(cand)
                terms.append(cand)
    return terms


def _has_word_boundary_collision(term: str, full_text: str) -> tuple[bool, int, int]:
    """Detect whether Calibre's naive str.replace() would match inside a larger word."""
    naive_hits = full_text.count(term)
    if naive_hits == 0:
        return False, 0, 0
    boundary_hits = len(re.findall(rf"(?<!\w){re.escape(term)}(?!\w)", full_text))
    return (naive_hits > boundary_hits), naive_hits, boundary_hits


def _is_semantically_sane_pack_pair(en: str, vi: str) -> tuple[bool, str | None]:
    """Catch malformed or broken domain-pack mappings before they enter glossary.txt."""
    en_s = en.strip()
    vi_s = vi.strip()
    if not en_s or not vi_s:
        return False, "empty_term_or_translation"
    if len(re.findall(r"[^\W_]", vi_s)) < 2:
        return False, "non_lexical_translation"
    # Catch broken template fragments like "user story" -> "là người dùng"
    if len(en_s.split()) >= 2 and re.match(r"^là\s+\S+", vi_s, flags=re.IGNORECASE):
        return False, "copula_fragment_translation"
    return True, None


def _is_safe_substring_term(term: str) -> bool:
    """Guard against Calibre Glossary.replace() substring collisions."""
    if len(term) < 6:
        return False
    if " " not in term and "-" not in term and len(term) < 8:
        return False
    if term.isupper() and len(term) < 8:
        return False
    return True


def _extract_book_texts(epub_path: str) -> tuple[str, str, set[str]]:
    """Return (full_text, prose_only_text, heading_texts) from an EPUB."""
    full_parts: list[str] = []
    prose_parts: list[str] = []
    headings: set[str] = set()

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        for name in sorted(zf.namelist()):
            if not name.endswith((".xhtml", ".html", ".htm")):
                continue
            try:
                root = parse_xml_safe(zf.read(name))
            except Exception:
                continue
            full_txt = " ".join(t.strip() for t in root.itertext() if t and t.strip())
            if full_txt:
                full_parts.append(full_txt)
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                tg = localname(el).lower()
                if tg in ("h1", "h2", "h3", "h4", "h5", "h6", "title"):
                    ht = " ".join("".join(el.itertext()).split())
                    if ht:
                        headings.add(ht)
                elif tg == "p":
                    pt = " ".join("".join(el.itertext()).split())
                    if pt:
                        prose_parts.append(pt)

    return "\n".join(full_parts), "\n".join(prose_parts), headings


def select_domain_packs(
    full_text: str,
    domains_spec: str = "auto",
    packs_path: str = DEFAULT_DOMAIN_PACKS_JSON,
) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """Select relevant domain packs from domain_packs_vi.json based on book content or explicit spec."""
    spec = (domains_spec or "auto").strip()
    if spec.lower() == "none" or not packs_path or not os.path.exists(packs_path):
        return [], []
    try:
        with open(packs_path, "r", encoding="utf-8") as f:
            packs_data = json.load(f).get("domain_glossaries") or {}
    except Exception:
        return [], []

    stats: list[tuple[str, int, int, list[dict]]] = []
    for domain, entries in packs_data.items():
        distinct_seen: set[str] = set()
        total_hits = 0
        for item in entries:
            en = item.get("en") or ""
            if not en:
                continue
            cnt = full_text.count(en)
            if cnt > 0:
                distinct_seen.add(en.lower())
                total_hits += cnt
        stats.append((domain, len(distinct_seen), total_hits, entries))

    selected: list[tuple[str, int, int, list[dict]]] = []
    spec_low = spec.lower()
    if spec_low == "auto":
        qualified = [s for s in stats if s[1] >= 3 and s[2] >= 8]
        qualified.sort(key=lambda s: (-s[1], -s[2], s[0]))
        selected = qualified[:2]
    elif spec_low == "all":
        selected = [s for s in stats if s[1] >= 1]
        selected.sort(key=lambda s: (-s[1], -s[2], s[0]))
    else:
        tokens = [t.strip().lower() for t in spec.split(",") if t.strip()]
        for s in stats:
            dom_low = s[0].lower()
            if any(dom_low == tok or dom_low.startswith(tok) for tok in tokens):
                selected.append(s)

    activated_summary: list[dict] = []
    pairs: list[tuple[str, str, str]] = []
    for domain, distinct_cnt, total_hits, entries in selected:
        activated_summary.append({
            "domain": domain,
            "distinct_concepts": distinct_cnt,
            "total_hits": total_hits,
        })
        for item in entries:
            en = item.get("en") or ""
            vi = item.get("vi") or ""
            if en and vi:
                pairs.append((en, vi, f"pack:{domain}"))
    return activated_summary, pairs


def build_glossary(
    epub_path: str,
    top_n: int = 25,
    min_count: int = 3,
    domain_bank_path: str | None = DEFAULT_DOMAIN_BANK,
    extra_glossary_path: str | None = None,
    keep_en_path: str | None = None,
    policy: str = "translate",
    include_proper_nouns: bool = False,
    domains: str = "auto",
    tone_style: str = DEFAULT_TONE_STYLE,
) -> dict:
    full_text, prose_text, headings = _extract_book_texts(epub_path)

    # 1. Match curated English -> Vietnamese pairs and explicit keep_en locks
    matched_entries: list[dict] = []
    seen_src: set[str] = set()
    keep_en_lower: set[str] = set()
    prompt_only_keep_en: list[dict] = []
    collision_quarantined: list[dict] = []
    pack_sanity_rejected: list[dict] = []
    unsafe_skipped = 0

    for term in load_keep_en_terms(keep_en_path):
        keep_en_lower.add(term.lower())
        collides, naive_hits, boundary_hits = _has_word_boundary_collision(term, full_text)
        if boundary_hits == 0 and naive_hits == 0:
            continue
        if not _is_safe_substring_term(term) or collides:
            prompt_only_keep_en.append({
                "term": term,
                "boundary_hits": boundary_hits,
                "reason": "word_boundary_collision" if collides else "short_or_ambiguous_token",
            })
            if collides:
                collision_quarantined.append({
                    "term": term,
                    "source": "keep_en",
                    "naive_hits": naive_hits,
                    "boundary_hits": boundary_hits,
                })
            continue
        if term not in seen_src:
            seen_src.add(term)
            matched_entries.append({
                "term": term,
                "translation": term,
                "count": boundary_hits,
                "source": "keep_en",
                "policy": "keep_en",
            })

    candidates: list[tuple[str, str, str]] = []
    for bank_path, source_kind in ((extra_glossary_path, "extra"), (domain_bank_path, "domain")):
        for src, dst in load_glossary_bank(bank_path or ""):
            candidates.append((src, dst, source_kind))

    activated_packs, pack_pairs = select_domain_packs(full_text, domains_spec=domains)
    candidates.extend(pack_pairs)

    for src, dst, source_kind in candidates:
        if src in seen_src:
            continue
        if src.lower() in keep_en_lower and src != dst:
            continue
        if str(source_kind).startswith("pack:"):
            sane, reason = _is_semantically_sane_pack_pair(src, dst)
            if not sane:
                pack_sanity_rejected.append({"term": src, "translation": dst, "source": source_kind, "reason": reason})
                continue
        if not _is_safe_substring_term(src):
            unsafe_skipped += 1
            continue
        collides, naive_hits, boundary_hits = _has_word_boundary_collision(src, full_text)
        if naive_hits == 0:
            continue
        if collides:
            collision_quarantined.append({
                "term": src,
                "source": source_kind,
                "naive_hits": naive_hits,
                "boundary_hits": boundary_hits,
            })
            continue
        seen_src.add(src)
        norm_dst, _ = normalize_tone_style(dst, style=tone_style)
        entry_policy = "keep_en" if src == norm_dst else policy
        matched_entries.append({
            "term": src,
            "translation": norm_dst,
            "count": boundary_hits,
            "source": source_kind,
            "policy": entry_policy,
        })

    # 2. Scan body prose ONLY for recurring proper-noun candidates (never auto-freeze headings)
    phrase_counts: Counter[str] = Counter()
    for m in re.finditer(
        r"\b([A-Z][a-z’'-]+(?:\s+[A-Z][a-z’'-]+){1,2})\b",
        prose_text,
    ):
        cand = re.sub(r"\s+", " ", m.group(1)).strip()
        words = cand.split()
        if words[0] in COMMON_STARTERS or any(w in NON_PROPER_TITLE_WORDS for w in words):
            continue
        if any(w.endswith("ing") for w in words):
            continue
        if not _is_safe_substring_term(cand):
            continue
        if any(cand in h for h in headings):
            continue
        phrase_counts[cand] += 1

    review_candidates: list[dict] = []
    seen_lower = {s.lower() for s in seen_src}
    for term, count in phrase_counts.most_common(top_n * 3):
        if count < min_count:
            break
        if term in seen_src or term.lower() in seen_lower:
            continue
        seen_lower.add(term.lower())
        review_candidates.append({
            "term": term,
            "translation": term,
            "count": count,
            "source": "proper_noun",
        })
        if len(review_candidates) >= top_n:
            break

    active_entries = list(matched_entries)
    if include_proper_nouns:
        active_entries.extend(review_candidates)

    # 3. Sort LONGEST source phrase first for str.replace() safety
    active_entries.sort(key=lambda x: (-len(x["term"]), -x["count"], x["term"]))

    # 4. Flag parenthetical English tails or `A / B` slash options that cause str.replace() clutter
    clutter_warnings: list[dict] = []
    for e in active_entries:
        dst = e["translation"]
        if re.search(r"\([A-Za-z][A-Za-z0-9\s-]{2,}\)", dst):
            clutter_warnings.append({"term": e["term"], "issue": "parenthetical_english_tail"})
        if " / " in dst:
            clutter_warnings.append({"term": e["term"], "issue": "slash_alternatives"})

    return {
        "epub": epub_path,
        "domain_bank": domain_bank_path,
        "policy": policy,
        "tone_style": tone_style,
        "activated_domain_packs": activated_packs,
        "matched_keep_en_count": sum(1 for e in matched_entries if e["source"] == "keep_en"),
        "matched_domain_count": sum(1 for e in matched_entries if e["source"] == "domain"),
        "matched_extra_count": sum(1 for e in matched_entries if e["source"] == "extra"),
        "matched_pack_count": sum(1 for e in matched_entries if str(e["source"]).startswith("pack:")),
        "active_entries_count": len(active_entries),
        "review_candidates_count": len(review_candidates),
        "unsafe_skipped": unsafe_skipped,
        "collision_quarantined_count": len(collision_quarantined),
        "collision_quarantined": collision_quarantined[:20],
        "prompt_only_keep_en": prompt_only_keep_en[:30],
        "pack_sanity_rejected": pack_sanity_rejected[:20],
        "clutter_warnings": clutter_warnings,
        "entries": active_entries,
        "review_candidates": review_candidates,
    }


def write_bookfere_glossary(entries: list[dict], out_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    blocks = [f"{e['term']}\n{e['translation']}" for e in entries]
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(blocks) + ("\n" if blocks else ""))


def main():
    parser = argparse.ArgumentParser(
        description="Build a safe, longest-first Ebook Translator glossary from domain bank + source EPUB offline."
    )
    parser.add_argument("epub_path", help="Path to source EPUB.")
    parser.add_argument("--top", type=int, default=25, help="Max proper-noun candidates to surface for review.")
    parser.add_argument("--min-count", type=int, default=3, help="Minimum frequency threshold for candidates.")
    parser.add_argument(
        "--domain-bank",
        default=DEFAULT_DOMAIN_BANK,
        help="Path to reusable Vietnamese domain glossary bank (2-line format).",
    )
    parser.add_argument("--no-domain-bank", action="store_true", help="Disable merging domain glossary bank.")
    parser.add_argument("--extra", default=None, help="Optional book-specific custom glossary file to merge first.")
    parser.add_argument(
        "--keep-en",
        default=None,
        help="Optional file listing specialized English terms/practices to preserve verbatim in English.",
    )
    parser.add_argument(
        "--policy",
        choices=("translate", "keep_en_technical", "bilingual_first_use"),
        default="translate",
        help="Terminology policy metadata for glossary generation (default: translate).",
    )
    parser.add_argument(
        "--include-proper-nouns",
        action="store_true",
        help="Also write extracted proper-noun candidates (Term -> Term) into the output glossary.",
    )
    parser.add_argument(
        "--domains",
        default="auto",
        help="Domain packs from domain_packs_vi.json: 'auto', 'all', 'none', or comma-separated slugs.",
    )
    parser.add_argument(
        "--tone-style",
        choices=("old", "new"),
        default=DEFAULT_TONE_STYLE,
        help="Vietnamese oa/oe/uy tone placement style for glossary targets (default: old).",
    )
    parser.add_argument(
        "--out",
        default=None,
        help=f"Output glossary .txt path (e.g. {DEFAULT_CALIBRE_GLOSSARY}).",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    args = parser.parse_args()

    res = build_glossary(
        args.epub_path,
        top_n=args.top,
        min_count=args.min_count,
        domain_bank_path=None if args.no_domain_bank else args.domain_bank,
        extra_glossary_path=args.extra,
        keep_en_path=args.keep_en,
        policy=args.policy,
        include_proper_nouns=args.include_proper_nouns,
        domains=args.domains,
        tone_style=args.tone_style,
    )
    if args.out:
        out_path = os.path.expanduser(args.out)
        write_bookfere_glossary(res["entries"], out_path)
        res["output_path"] = out_path

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for e in res["entries"]:
            print(f"{e['count']:4d}  [{e['source']}]  {e['term']}  ->  {e['translation']}")


if __name__ == "__main__":
    main()
