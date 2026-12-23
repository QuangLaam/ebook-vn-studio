"""100% offline deterministic Book Profile & Voice/Pronoun Card generator for Pre-Translation Gate #0.

Distills Book Translation 101 Step 1-2 (read whole book -> lock voice & pronoun sheet) into a
compact, prompt-injection-safe 4-line [BOOK CONTEXT] card anchored into Calibre's DeepSeek prompt
so parallel 3,000-char chunks stay globally consistent in voice and Vietnamese xưng hô.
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

from kit.doctor_and_patch import BOOK_CONTEXT_END, BOOK_CONTEXT_START, apply_plugin_config_patch
from kit.extract_glossary import COMMON_STARTERS, NON_PROPER_TITLE_WORDS, select_domain_packs
from kit.security import localname, parse_xml_safe, validate_zip_members
from kit.concept_cards import format_approved_cards_for_book_context, load_concept_cards

VOICE_PRESETS = {
    "technical_standard": {
        "label": "Technical Standard / Reference Specification",
        "tone": "Authoritative, precise, neutral, objective Vietnamese technical prose; never casual, chatty, or witty.",
        "pronouns": 'Use impersonal, subjectless Vietnamese or inclusive "chúng ta" consistently; avoid casual "tôi"/"bạn".',
        "extra": "Preserve definitions, inputs/outputs, tables, formulas, and code verbatim; never flatten technical precision.",
    },
    "nonfiction_practical": {
        "label": "Non-fiction / Practical Guide",
        "tone": "Clear, engaging, approachable, occasionally witty; avoid stiff academic jargon or robotic translationese.",
        "pronouns": 'Author/narrator -> "tôi" (or "chúng tôi" for collective); address reader directly as "bạn" consistently.',
        "extra": "Keep exercises, tips, examples, and headings crisp and actionable.",
    },
    "nonfiction_academic": {
        "label": "Non-fiction / Analytical & Academic",
        "tone": "Lucid, rigorous, objective, well-structured Vietnamese prose; preserve logical precision.",
        "pronouns": 'Use neutral/inclusive Vietnamese ("chúng ta", "người đọc", or impersonal subject) consistently unless the author explicitly uses "tôi".',
        "extra": "Keep conceptual frameworks, citations, and numerical reasoning exact.",
    },
    "thinking_philosophy": {
        "label": "Thinking / Logic / Philosophy",
        "tone": "Clear, lively, wry yet rigorous Vietnamese prose; unpack abstract concepts into plain language instead of literal academic calques.",
        "pronouns": 'Author/narrator -> "tôi" (or "chúng ta" for shared reasoning); address reader directly as "bạn" consistently.',
        "extra": (
            "Bridge cultural and philosophical subtext for Vietnamese readers: "
            "(1) add a 3–5 word framing tag for unfamiliar local media/institutions on first mention (e.g., Daily Mail, BBC); "
            "(2) surface both meanings of wordplay, satire, or double-entendre references (e.g., Monty Python's Argument Clinic); "
            "(3) pair Western idioms/fallacies with their plain-Vietnamese essence plus original image (e.g., red herring, straw man, Humpty Dumpty); "
            "(4) translate language-trap specimens naturally and keep the short English trigger phrase in parentheses."
        ),
    },
    "nonfiction_memoir": {
        "label": "Non-fiction / Narrative & Memoir",
        "tone": "Warm, reflective, authentic first-person storytelling with natural cadence.",
        "pronouns": 'Narrator -> "tôi" consistently; keep family/colleague pronouns faithful to age and intimacy.',
        "extra": "Preserve personal voice, anecdotes, and emotional turns without flattening.",
    },
    "fiction_dialogue": {
        "label": "Fiction / Dialogue-Driven Narrative",
        "tone": "Vivid, natural spoken Vietnamese for dialogue; rhythmic, immersive narrative prose.",
        "pronouns": "Keep each character pair's Vietnamese xưng hô strictly consistent across chapters based on age, status, and intimacy.",
        "extra": "Differentiate each character's speaking style; never stiffen casual dialogue.",
    },
    "fiction_literary": {
        "label": "Fiction / Literary Prose",
        "tone": "Evocative, rhythmic literary Vietnamese preserving imagery, pacing, and subtext.",
        "pronouns": "Maintain consistent narrator perspective and character xưng hô across the entire book.",
        "extra": "Respect sentence cadence, atmosphere, and stylistic restraint.",
    },
}


TERMINOLOGY_POLICIES = {
    "translate": "Translate domain concepts into natural, consistent Vietnamese; add original English in parentheses only on first mention when genuinely helpful.",
    "keep_en_technical": (
        "KEEP established English domain terms, frameworks, knowledge areas, metrics, acronyms, and product/system/behavioral concepts "
        "(including short contextual terms like event, trigger, workflow, funnel, touchpoint, churn, onboarding, KPI, NPS, CES, CSAT) "
        "verbatim in English whenever used as specialized terminology; translate only surrounding prose into natural Vietnamese."
    ),
    "bilingual_first_use": "On first mention per section, write Vietnamese followed by the original English term in parentheses; thereafter use consistent clean Vietnamese (keep standard acronyms and code identifiers in English).",
}

STANDARD_TITLE_HINTS = (
    "babok",
    "pmbok",
    "swebok",
    "dmbok",
    "body of knowledge",
    "specification",
    "reference manual",
    "standard",
    "iso ",
    "ieee ",
    "rfc ",
    "iiba",
    "methodology",
)

THINKING_TITLE_HINTS = (
    "critical thinking",
    "reverse thinking",
    "thinking, fast",
    "socratic",
    "philosophy",
    "fallac",
    "logic",
    "cognition",
    "common knowledge",
    "beautiful question",
    "paradox",
    "stoic",
    "epistem",
    "rational",
    "six thinking hats",
)

THINKING_BODY_MARKERS = (
    "socrates",
    "aristotle",
    "plato",
    "kant",
    "hume",
    "descartes",
    "popper",
    "kahneman",
    "fallacy",
    "fallacies",
    "syllogism",
    "premise",
    "premises",
    "paradox",
    "deductive",
    "inductive",
    "thought experiment",
    "straw man",
    "ad hominem",
    "begging the question",
    "epistemology",
    "dialectic",
    "cognitive bias",
)

_THINKING_MARKER_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(m) for m in sorted(THINKING_BODY_MARKERS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def _sanitize_meta(val: str | None, max_len: int = 72) -> str:
    """Strictly sanitize OPF metadata to safe single-line text (blocks indirect prompt injection)."""
    if not val:
        return ""
    cleaned = re.sub(r"[\r\n\t\[\]\{\}<>\"`]+", " ", val)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def _extract_opf_meta(zf: zipfile.ZipFile) -> tuple[str, str]:
    title = ""
    author = ""
    opf_files = sorted(n for n in zf.namelist() if n.endswith(".opf"))
    for opf in opf_files:
        try:
            root = parse_xml_safe(zf.read(opf))
        except Exception:
            continue
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            tag = localname(el).lower()
            txt = "".join(el.itertext()).strip()
            if tag == "title" and txt and not title:
                title = _sanitize_meta(txt)
            elif tag == "creator" and txt and not author:
                author = _sanitize_meta(txt, max_len=48)
        if title:
            break
    return title, author


def analyze_book_profile(
    epub_path: str,
    genre_override: str | None = None,
    voice_override: str | None = None,
    pronouns_override: str | None = None,
    extra_note: str | None = None,
    term_policy: str = "auto",
    concept_cards_path: str | None = None,
) -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"Source EPUB not found: {epub_path}")

    para_count = 0
    heading_count = 0
    list_item_count = 0
    img_count = 0
    dialogue_paras = 0
    word_total = 0

    first_person_hits = 0
    second_person_hits = 0
    third_person_hits = 0
    practical_hits = 0
    entity_counts: Counter[str] = Counter()
    text_parts: list[str] = []

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        title, author = _extract_opf_meta(zf)
        for name in sorted(zf.namelist()):
            if not name.endswith((".xhtml", ".html", ".htm")):
                continue
            try:
                root = parse_xml_safe(zf.read(name))
            except Exception:
                continue

            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                tag = localname(el).lower()
                if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    heading_count += 1
                elif tag == "li":
                    list_item_count += 1
                elif tag in ("img", "svg"):
                    img_count += 1
                elif tag == "p":
                    txt = " ".join("".join(el.itertext()).split())
                    if len(txt) < 15:
                        continue
                    text_parts.append(txt)
                    para_count += 1
                    words = re.findall(r"\b[A-Za-z’']+\b", txt)
                    word_total += len(words)
                    if re.search(r'["“][^"”]{4,}["”]', txt):
                        dialogue_paras += 1

                    low = " " + txt.lower() + " "
                    first_person_hits += len(re.findall(r"\b(?:i|me|my|myself|we|our|us)\b", low))
                    second_person_hits += len(re.findall(r"\b(?:you|your|yourself|yourselves)\b", low))
                    third_person_hits += len(re.findall(r"\b(?:he|him|his|she|her|hers|they|them|their)\b", low))
                    if re.search(
                        r"\b(?:tip|remember|exercise|step\s+\d|for\s+dummies|warning|example|chapter\s+\d|try\s+this|key\s+takeaway)\b",
                        low,
                    ):
                        practical_hits += 1

                    # Extract mid-sentence capitalized proper names (avoid sentence-initial common words)
                    for m in re.finditer(
                        r"(?<=[a-z,;:])\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)\b",
                        txt,
                    ):
                        cand = m.group(1).strip()
                        parts = cand.split()
                        if parts[0] in COMMON_STARTERS or any(w in NON_PROPER_TITLE_WORDS for w in parts):
                            continue
                        if any(w.endswith("ing") for w in parts):
                            continue
                        if len(cand) >= 4:
                            entity_counts[cand] += 1

    denom_paras = max(1, para_count)
    denom_pron = max(1, first_person_hits + second_person_hits + third_person_hits)
    dialogue_ratio = round(dialogue_paras / denom_paras, 4)
    heading_ratio = round(heading_count / denom_paras, 4)
    list_ratio = round(list_item_count / denom_paras, 4)
    first_ratio = round(first_person_hits / denom_pron, 4)
    second_ratio = round(second_person_hits / denom_pron, 4)
    third_ratio = round(third_person_hits / denom_pron, 4)
    practical_ratio = round(practical_hits / denom_paras, 4)

    # Deterministic genre & voice classification
    title_low = title.lower()
    author_low = author.lower()
    is_technical_standard = (
        any(k in title_low or k in author_low for k in STANDARD_TITLE_HINTS)
        or (third_ratio >= 0.70 and second_ratio < 0.12 and heading_ratio >= 0.03)
    )
    thinking_marker_hits = [m.group(0).lower() for m in _THINKING_MARKER_RE.finditer("\n".join(text_parts))]
    is_thinking_philosophy = (
        any(k in title_low for k in THINKING_TITLE_HINTS)
        or (len(set(thinking_marker_hits)) >= 4 and len(thinking_marker_hits) >= 20)
    )
    is_dummies_or_guide = any(
        k in title_low for k in ("for dummies", "handbook", "playbook", "guide", "how to", "skills", "prompts", "principles")
    )
    if genre_override and genre_override in VOICE_PRESETS:
        detected_genre = genre_override
    elif is_technical_standard:
        detected_genre = "technical_standard"
    elif is_thinking_philosophy:
        detected_genre = "thinking_philosophy"
    elif is_dummies_or_guide or (list_ratio >= 0.08 and second_ratio >= 0.20) or (practical_ratio >= 0.06 and second_ratio >= 0.15):
        detected_genre = "nonfiction_practical"
    elif heading_ratio >= 0.045 or list_ratio >= 0.06:
        if first_ratio >= 0.42 and second_ratio < 0.18:
            detected_genre = "nonfiction_memoir"
        elif second_ratio >= 0.25:
            detected_genre = "nonfiction_practical"
        else:
            detected_genre = "nonfiction_academic"
    elif dialogue_ratio >= 0.22:
        detected_genre = "fiction_dialogue"
    elif first_ratio >= 0.45 and heading_ratio >= 0.02:
        detected_genre = "nonfiction_memoir"
    else:
        detected_genre = "fiction_literary" if third_ratio >= 0.45 else "nonfiction_practical"

    resolved_term_policy = (
        term_policy
        if term_policy in TERMINOLOGY_POLICIES
        else ("keep_en_technical" if detected_genre == "technical_standard" else "translate")
    )

    preset = VOICE_PRESETS[detected_genre]
    tone_line = _sanitize_meta(voice_override, max_len=160) if voice_override else preset["tone"]
    pronoun_line = _sanitize_meta(pronouns_override, max_len=160) if pronouns_override else preset["pronouns"]
    term_line = TERMINOLOGY_POLICIES[resolved_term_policy]
    extra_line = _sanitize_meta(extra_note, max_len=160) if extra_note else preset["extra"]

    # Build compact, prompt-injection-safe [BOOK CONTEXT] card (5 lines)
    book_line = f"{title} ({author})" if (title and author) else (title or os.path.splitext(os.path.basename(epub_path))[0])
    book_line = _sanitize_meta(book_line, max_len=90)
    card_lines = [
        BOOK_CONTEXT_START,
        f"- Book & Genre: {book_line} — {preset['label']}.",
        f"- Voice & Rhythm: {tone_line}",
        f"- Global Pronouns (xưng hô): {pronoun_line}",
        f"- Terminology Policy ({resolved_term_policy}): {term_line}",
        f"- Editorial Focus: {extra_line}",
    ]
    concept_summary = format_approved_cards_for_book_context(load_concept_cards(concept_cards_path)) if concept_cards_path else {"summary": "", "selected": [], "skipped_unverified": 0, "chars_used": 0}
    if concept_summary["summary"]:
        card_lines.append(concept_summary["summary"])
    card_lines.append(BOOK_CONTEXT_END)
    book_context_card = "\n".join(card_lines)

    top_entities = [{"name": k, "count": v} for k, v in entity_counts.most_common(12) if v >= 5]
    detected_domain_packs, _ = select_domain_packs("\n".join(text_parts), domains_spec="auto")

    return {
        "epub": epub_path,
        "title": title,
        "author": author,
        "detected_genre": detected_genre,
        "genre_label": preset["label"],
        "terminology_policy": resolved_term_policy,
        "detected_domain_packs": detected_domain_packs,
        "signals": {
            "paragraphs": para_count,
            "words": word_total,
            "headings": heading_count,
            "list_items": list_item_count,
            "images": img_count,
            "dialogue_ratio": dialogue_ratio,
            "heading_ratio": heading_ratio,
            "list_ratio": list_ratio,
            "practical_ratio": practical_ratio,
            "pronoun_share": {"first": first_ratio, "second": second_ratio, "third": third_ratio},
        },
        "recurring_entities": top_entities,
        "book_context_card": book_context_card,
        "card_chars": len(book_context_card),
        "concept_cards_summary": concept_summary,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Generate a compact offline [BOOK CONTEXT] voice & pronoun card for Calibre Ebook Translator."
    )
    parser.add_argument("epub_path", help="Path to source EPUB.")
    parser.add_argument(
        "--genre",
        choices=tuple(VOICE_PRESETS.keys()),
        default=None,
        help="Optional genre override.",
    )
    parser.add_argument("--voice", default=None, help="Optional custom voice/rhythm instruction.")
    parser.add_argument("--pronouns", default=None, help="Optional explicit Vietnamese xưng hô rule.")
    parser.add_argument(
        "--term-policy",
        choices=("auto", "translate", "keep_en_technical", "bilingual_first_use"),
        default="auto",
        help="Terminology policy independent of voice genre (default: auto).",
    )
    parser.add_argument("--note", default=None, help="Optional editorial focus note.")
    parser.add_argument(
        "--apply-calibre",
        action="store_true",
        help="Inject this [BOOK CONTEXT] card into Calibre DeepSeek prompt (preserves api_keys).",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    parser.add_argument("--concept-cards", default=None, help="Optional approved concept-card JSON path.")
    args = parser.parse_args()

    res = analyze_book_profile(
        args.epub_path,
        genre_override=args.genre,
        voice_override=args.voice,
        pronouns_override=args.pronouns,
        extra_note=args.note,
        term_policy=args.term_policy,
        concept_cards_path=args.concept_cards,
    )
    if args.apply_calibre:
        patch_res = apply_plugin_config_patch(book_context=res["book_context_card"])
        res["calibre_applied"] = patch_res

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(res["book_context_card"])


if __name__ == "__main__":
    main()
