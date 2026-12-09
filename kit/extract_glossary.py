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

DEFAULT_DOMAIN_BANK = os.path.join(REPO_ROOT, "kit", "assets", "domain_glossary_vi.txt")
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


def build_glossary(
    epub_path: str,
    top_n: int = 25,
    min_count: int = 3,
    domain_bank_path: str | None = DEFAULT_DOMAIN_BANK,
    extra_glossary_path: str | None = None,
    include_proper_nouns: bool = False,
) -> dict:
    full_text, prose_text, headings = _extract_book_texts(epub_path)

    # 1. Match curated English -> Vietnamese pairs that actually occur in this book
    matched_entries: list[dict] = []
    seen_src: set[str] = set()
    unsafe_skipped = 0

    for bank_path, source_kind in ((extra_glossary_path, "extra"), (domain_bank_path, "domain")):
        for src, dst in load_glossary_bank(bank_path or ""):
            if src in seen_src:
                continue
            if not _is_safe_substring_term(src):
                unsafe_skipped += 1
                continue
            cnt = full_text.count(src)
            if cnt > 0:
                seen_src.add(src)
                matched_entries.append({
                    "term": src,
                    "translation": dst,
                    "count": cnt,
                    "source": source_kind,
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
        "matched_domain_count": sum(1 for e in matched_entries if e["source"] == "domain"),
        "matched_extra_count": sum(1 for e in matched_entries if e["source"] == "extra"),
        "active_entries_count": len(active_entries),
        "review_candidates_count": len(review_candidates),
        "unsafe_skipped": unsafe_skipped,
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
        "--include-proper-nouns",
        action="store_true",
        help="Also write extracted proper-noun candidates (Term -> Term) into the output glossary.",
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
        include_proper_nouns=args.include_proper_nouns,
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
