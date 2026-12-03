"""Extract recurring proper nouns and acronyms from an English EPUB into Ebook Translator glossary format."""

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

from kit.security import parse_xml_safe, validate_zip_members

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
})


def extract_glossary_candidates(epub_path: str, top_n: int = 40, min_count: int = 3) -> list[dict]:
    phrase_counts: Counter[str] = Counter()
    acronym_counts: Counter[str] = Counter()

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        for name in sorted(zf.namelist()):
            if not name.endswith((".xhtml", ".html", ".htm")):
                continue
            root = parse_xml_safe(zf.read(name))
            text = " ".join(t.strip() for t in root.itertext() if t and t.strip())

            # Multi-word capitalized proper nouns (2-4 words)
            for m in re.finditer(r"\b([A-Z][a-zA-Z’'-]+(?:\s+(?:of|the|and|for|in)?\s*[A-Z][a-zA-Z’'-]+){1,3})\b", text):
                cand = re.sub(r"\s+", " ", m.group(1)).strip()
                first = cand.split()[0]
                if first in COMMON_STARTERS or len(cand) < 5:
                    continue
                phrase_counts[cand] += 1

            # Uppercase acronyms (2-6 chars)
            for m in re.finditer(r"\b([A-Z]{2,6}(?:™|®)?)\b", text):
                acr = m.group(1)
                if acr in {"US", "UK", "OK", "AM", "PM", "TV", "II", "III", "IV", "VI"}:
                    continue
                acronym_counts[acr] += 1

    results = []
    combined = list(phrase_counts.most_common(top_n * 2)) + list(acronym_counts.most_common(top_n))
    seen = set()
    for term, count in sorted(combined, key=lambda x: (-x[1], -len(x[0]))):
        if count < min_count or term in seen:
            continue
        seen.add(term)
        results.append({"term": term, "count": count})
        if len(results) >= top_n:
            break
    return results


def main():
    parser = argparse.ArgumentParser(description="Extract candidate glossary terms from source EPUB offline.")
    parser.add_argument("epub_path", help="Path to source EPUB.")
    parser.add_argument("--top", type=int, default=40, help="Max terms to extract.")
    parser.add_argument("--min-count", type=int, default=3, help="Minimum frequency threshold.")
    parser.add_argument("--out", default=None, help="Optional output glossary .txt file (2-line bookfere format).")
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    args = parser.parse_args()

    items = extract_glossary_candidates(args.epub_path, top_n=args.top, min_count=args.min_count)
    if args.out:
        blocks = [f"{item['term']}\n{item['term']}" for item in items]
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n\n".join(blocks))

    if args.json:
        print(json.dumps({"epub": args.epub_path, "count": len(items), "terms": items}, ensure_ascii=False, indent=2))
    else:
        for item in items:
            print(f"{item['count']:4d}  {item['term']}")


if __name__ == "__main__":
    main()
