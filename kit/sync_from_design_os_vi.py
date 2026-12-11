"""Compile machine-readable domain glossaries and calque traps from design-os-vietnamese into a self-contained offline JSON pack."""

import argparse
import glob
import json
import os
import re
import sys
import unicodedata

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.extract_glossary import _is_safe_substring_term
from kit.vi_linguistics import DEFAULT_TONE_STYLE, normalize_tone_style

DEFAULT_SRC_SKILLS = os.path.expanduser("~/.gemini/config/plugins/design-os-vietnamese/skills")
DEFAULT_OUT_JSON = os.path.join(REPO_ROOT, "kit", "assets", "domain_packs_vi.json")

GENERIC_UI_TERMS = frozenset({
    "get started", "learn more", "read more", "click here", "sign up", "log in", "contact us"
})

KEEP_CAP_LEADING = frozenset({
    "Commit", "Deploy", "Pull", "Merge", "Review", "Rebase", "Checkout", "Cherry-pick",
    "DOM", "API", "SQL", "SSO", "MFA", "JD", "SLA", "ROI", "KPI", "OKR", "SaaS", "B2B", "B2C",
})

ALLOWED_CALQUE_LEVELS = frozenset({"error", "eng-readme", "universal"})
MARKDOWN_MARKER = "<!-- machine-readable: glossary -->"


def _strip_cell(cell: str) -> str:
    txt = cell.strip()
    if txt.startswith("`") and txt.endswith("`") and len(txt) >= 2:
        txt = txt[1:-1].strip()
    txt = txt.replace("`", "").strip()
    return re.sub(r"\s+", " ", txt)


def _extract_glossary_table_rows(md_text: str) -> list[list[str]]:
    lines = md_text.splitlines()
    marker_idx = None
    for idx, ln in enumerate(lines):
        if MARKDOWN_MARKER in ln:
            marker_idx = idx
            break
    if marker_idx is None:
        return []

    rows: list[list[str]] = []
    started = False
    header_seen = False
    for ln in lines[marker_idx + 1 :]:
        s = ln.strip()
        if s.startswith("## "):
            break
        if not s:
            if started:
                break
            continue
        if not s.startswith("|"):
            if started:
                break
            continue
        started = True
        if re.match(r"^\|\s*[-:| ]+\|$", s):
            header_seen = True
            continue
        if not header_seen:
            # Header row
            continue
        parts = [_strip_cell(p) for p in s.strip("|").split("|")]
        if len(parts) >= 4:
            rows.append(parts)
    return rows


def _clean_vi_target(vi_raw: str, tone_style: str) -> str:
    no_parens = re.sub(r"\s*\([^)]*\)", "", vi_raw.strip())
    first_opt = re.split(r"\s*/\s*", no_parens)[0].strip()
    cleaned = re.sub(r"\s*\([^)]*$", "", first_opt).strip()
    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned, _ = normalize_tone_style(cleaned, style=tone_style)
    return re.sub(r"\s+", " ", cleaned).strip()


def _clean_calque_phrase(raw: str, tone_style: str) -> str:
    cleaned = re.sub(r"\s*\([A-Za-z0-9/_-]{2,15}\)\s*$", "", raw.strip()).strip()
    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned, _ = normalize_tone_style(cleaned, style=tone_style)
    return re.sub(r"\s+", " ", cleaned).strip()


def _format_vi_case(vi_clean: str, capitalize: bool) -> str:
    if not vi_clean:
        return vi_clean
    if capitalize:
        return vi_clean[0].upper() + vi_clean[1:]
    first_tok = vi_clean.split()[0]
    if first_tok in KEEP_CAP_LEADING or (first_tok.isupper() and first_tok.isascii() and len(first_tok) >= 2):
        return vi_clean
    return vi_clean[0].lower() + vi_clean[1:]


def build_domain_packs(src_skills_dir: str, tone_style: str = DEFAULT_TONE_STYLE) -> dict:
    src_dir = os.path.expanduser(src_skills_dir)
    glossary_files = sorted(glob.glob(os.path.join(src_dir, "vietnamese-*", "references", "glossary.md")))
    if not glossary_files:
        raise FileNotFoundError(f"No vietnamese-*/references/glossary.md found under: {src_dir}")

    domain_glossaries: dict[str, list[dict]] = {}
    calque_traps: list[dict] = []
    seen_calques: set[str] = set()

    for gpath in glossary_files:
        domain = os.path.basename(os.path.dirname(os.path.dirname(gpath))).replace("vietnamese-", "")
        if domain == "landing-copy":
            continue

        with open(gpath, "r", encoding="utf-8") as f:
            rows = _extract_glossary_table_rows(f.read())

        pairs_map: dict[str, str] = {}
        for row in rows:
            en_raw = row[0]
            wrong_raw = row[1]
            vi_raw = row[2]
            level = row[-1].strip().lower()

            vi_clean = _clean_vi_target(vi_raw, tone_style)

            if "(" in en_raw or ")" in en_raw or not vi_clean:
                continue

            if level in ALLOWED_CALQUE_LEVELS and wrong_raw:
                for wrong_part in re.split(r"\s*/\s*", wrong_raw):
                    calque = _clean_calque_phrase(wrong_part, tone_style)
                    c_low = calque.lower()
                    if (
                        len(calque.split()) >= 3
                        and len(calque) >= 10
                        and c_low != "bảng cân đối kế toán"
                        and (not vi_clean or c_low not in vi_clean.lower())
                        and c_low not in seen_calques
                    ):
                        seen_calques.add(c_low)
                        calque_traps.append({
                            "calque": c_low,
                            "suggest": vi_clean,
                            "en": en_raw,
                            "domain": domain,
                        })

            for en_cand in re.split(r"\s*/\s*", en_raw):
                en_cand = en_cand.strip()
                if not en_cand or en_cand.lower() in GENERIC_UI_TERMS:
                    continue
                if vi_clean.lower() == en_cand.lower():
                    continue
                if not _is_safe_substring_term(en_cand):
                    continue

                if en_cand.isupper():
                    pairs_map.setdefault(en_cand, _format_vi_case(vi_clean, capitalize=True))
                else:
                    en_cap = en_cand[0].upper() + en_cand[1:]
                    en_low = en_cand[0].lower() + en_cand[1:]
                    pairs_map.setdefault(en_cap, _format_vi_case(vi_clean, capitalize=True))
                    if en_low != en_cap:
                        pairs_map.setdefault(en_low, _format_vi_case(vi_clean, capitalize=False))

        sorted_pairs = [
            {"en": en_k, "vi": vi_v}
            for en_k, vi_v in sorted(pairs_map.items(), key=lambda kv: (-len(kv[0]), kv[0]))
        ]
        domain_glossaries[domain] = sorted_pairs

    calque_traps.sort(key=lambda x: (-len(x["calque"]), x["calque"]))
    return {
        "source": "design-os-vietnamese",
        "tone_style": tone_style,
        "domains_count": len(domain_glossaries),
        "total_glossary_entries": sum(len(v) for v in domain_glossaries.values()),
        "calque_traps_count": len(calque_traps),
        "domain_glossaries": domain_glossaries,
        "calque_traps": calque_traps,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Sync 14 domain glossaries and calque traps from design-os-vietnamese into offline JSON."
    )
    parser.add_argument("--src", default=DEFAULT_SRC_SKILLS, help="Path to design-os-vietnamese/skills directory.")
    parser.add_argument("--out", default=DEFAULT_OUT_JSON, help="Output JSON pack path.")
    parser.add_argument("--tone-style", choices=("old", "new"), default=DEFAULT_TONE_STYLE, help="Target Vietnamese tone style.")
    parser.add_argument("--json", action="store_true", help="Print JSON summary.")
    args = parser.parse_args()

    pack = build_domain_packs(args.src, tone_style=args.tone_style)
    out_path = os.path.abspath(os.path.expanduser(args.out))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, indent=2)

    summary = {
        "out": out_path,
        "tone_style": pack["tone_style"],
        "domains_count": pack["domains_count"],
        "total_glossary_entries": pack["total_glossary_entries"],
        "calque_traps_count": pack["calque_traps_count"],
        "domains": {k: len(v) for k, v in pack["domain_glossaries"].items()},
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"SYNCED_OK: {summary['domains_count']} domains, {summary['total_glossary_entries']} entries, {summary['calque_traps_count']} calque traps -> {out_path}")


if __name__ == "__main__":
    main()
