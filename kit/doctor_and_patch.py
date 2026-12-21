"""Diagnostic & repair tool for Calibre Ebook Translator plugin, DeepSeek config, and Calibre global defaults."""

import argparse
import json
import os
import shutil
import sys
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

PLUGIN_ZIP = os.path.expanduser("~/Library/Preferences/calibre/plugins/Ebook Translator.zip")
PLUGIN_CFG = os.path.expanduser("~/Library/Preferences/calibre/plugins/ebook_translator.json")
PLUGIN_BACKUP_DIR = os.path.expanduser("~/Library/Preferences/calibre/plugins/ebook-translator")
DEFAULT_GLOSSARY_PATH = os.path.join(PLUGIN_BACKUP_DIR, "glossary.txt")
PATCHED_ELEMENT_ASSET = os.path.join(REPO_ROOT, "kit", "assets", "patched_element.py")

REQUIRED_ELEMENT_MARKERS = (
    "def _dp_align",
    "def _preserve_descendant_ids",
    "def remove_merged_original",
    "def _polish_vi_inline_markup",
    "def _normalize_vi_tones_old",
    r"[^\W\d_]",
    "self.original_color",
    "'dd', 'dl', 'dt', 'li', 'menu'",
    "'samp', 'tt'",
)

BOOK_CONTEXT_START = "[BOOK CONTEXT]"
BOOK_CONTEXT_END = "[/BOOK CONTEXT]"

BASE_RECOMMENDED_PROMPT = (
    "You are a master book translator specializing in literary fiction and non-fiction. "
    "Translate the given content from <slang> into natural, publication-grade <tlang>. Rules:\n"
    "1. Natural Vietnamese fluency, voice & anti-AI-slop: Preserve the author's voice, tone, and rhythm. "
    "Inside the same paragraph, freely reorder clauses or split/merge sentences so the Vietnamese reads "
    "like a real Vietnamese editor wrote it—never stiff word-for-word English syntax or dangling clauses. "
    "Unpack abstract English -ity/-ness/-tion noun chains into active Vietnamese verbs and clear cause-effect clauses "
    "instead of stacking \"tính...\", \"sự...\", \"việc...\", \"của/trong/cho việc...\", \"một cách...\", or passive "
    "\"được/bị ... bởi\". "
    "Avoid overusing robotic AI clichés (\"không chỉ... mà còn...\", \"điều đáng chú ý là\", \"về bản chất\", "
    "\"đóng vai trò then chốt\", mechanical rule-of-three padding, or uniform sentence lengths) unless the "
    "source truly calls for them. In non-fiction, translate generic \"he/she\" into natural Vietnamese "
    "(e.g., \"khách hàng\", \"người dùng\", \"họ\") instead of stiff \"anh ta/cô ta\".\n"
    "2. Global pronoun & tone consistency: Follow the [BOOK CONTEXT] block if provided; otherwise infer "
    "narrator/reader or character age, intimacy, and hierarchy from context and keep xưng hô consistent.\n"
    "3. Fidelity & zero omission: Translate every sentence, fact, number, and nuance completely without "
    "summarizing, omitting, or softening the author's intent. Preserve URLs and addresses as is.\n"
    "4. Placeholders & structure: Keep every placeholder (such as {{id_0}}, {{id_1}}, {{id_000000}}) "
    "and line breaks in their exact positions—never delete, merge, or alter them. Output ONLY the "
    "translation, with no explanations, notes, or markdown wrappers.\n"
    "5. Strict 1-to-1 paragraph count (CRITICAL): Input paragraphs are separated by blank lines (\\n\\n). "
    "Output the EXACT same number of \\n\\n-separated paragraphs in 1-to-1 order—even if a sentence is split "
    "mid-way across two paragraphs, translate each part in its own paragraph and NEVER merge two "
    "\\n\\n-separated paragraphs into one.\n"
    "6. Terminology, semantic unpacking & wordplay fidelity: Strictly follow any Terminology Policy in [BOOK CONTEXT]—if it "
    "directs Keep-English for technical terms, frameworks, or practices, keep those English terms verbatim "
    "while translating surrounding prose naturally. Never translate established academic, logic, or technical "
    "idioms word-for-word, and apply semantic unpacking to coined concepts, metaphors, or cross-disciplinary terms "
    "instead of creating opaque Sino-Vietnamese or literal compounds (e.g., never render \"lateral reasoning\" as "
    "\"suy luận bên\", \"moral governor\" as \"thống đốc đạo đức\", or split \"antifragile\" across competing literal variants). "
    "Express their real functional meaning in clear Vietnamese (with a concise clarifying gloss or original English term in "
    "parentheses only when helpful on first mention—never repeat it mechanically on every occurrence), lock ONE consistent "
    "Vietnamese term across TOC and chapters, and use natural Vietnamese sentence case in headings (never English Mid-Sentence "
    "Title Case). For English wordplay, riddles, or captions referencing English text inside images, keep the original "
    "English phrase in parentheses alongside its natural Vietnamese meaning.\n"
    "7. Editorial punctuation, tone marks & emphasis: Use em-dash (—) for clause breaks or dialogue, "
    "unspaced en-dash (–) for numeric or year ranges (e.g., 1990–2000), single spaces after sentence punctuation, "
    "and traditional Vietnamese tone placement (hòa, hóa, khỏe, thủy, tùy, ngụy) consistently. "
    "Never write whole phrases in ALL CAPS or underline for emphasis—use natural wording or italics."
)

RECOMMENDED_PROMPT = BASE_RECOMMENDED_PROMPT


def build_recommended_prompt(book_context: str | None = None) -> str:
    """Build the distilled DeepSeek prompt, optionally anchoring a compact [BOOK CONTEXT] card."""
    if not book_context or not book_context.strip():
        return BASE_RECOMMENDED_PROMPT
    card = book_context.strip()
    if BOOK_CONTEXT_START not in card:
        card = f"{BOOK_CONTEXT_START}\n{card}\n{BOOK_CONTEXT_END}"
    return f"{BASE_RECOMMENDED_PROMPT}\n\n{card}"

RECOMMENDED_EXTRA_CSS = (
    "body { line-height: 1.65; widows: 2; orphans: 2; }\n"
    "img:not(.inline):not([class^=\"inline\"]):not([class*=\" inline\"]), svg {\n"
    "  max-width: 100% !important;\n"
    "  max-height: 82vh !important;\n"
    "  object-fit: contain;\n"
    "  page-break-inside: avoid !important;\n"
    "  break-inside: avoid !important;\n"
    "}\n"
    "h1, h2, h3 { page-break-after: avoid; break-after: avoid; }\n"
    "blockquote, blockquote p, th, td, p.callout-box {\n"
    "  text-align: left !important;\n"
    "  hyphens: none !important;\n"
    "  -webkit-hyphens: none !important;\n"
    "}\n"
    "figcaption, p.caption { font-size: 0.86em !important; line-height: 1.45 !important; }\n"
    "body p u, body li u, body blockquote u { text-decoration: none !important; font-style: italic; }\n"
    "body p:not(.heading_s4a), body li, body blockquote { text-transform: none; letter-spacing: normal; }"
)


def check_plugin_zip() -> dict:
    if not os.path.exists(PLUGIN_ZIP):
        return {"ok": False, "error": f"Missing plugin zip: {PLUGIN_ZIP}"}
    with zipfile.ZipFile(PLUGIN_ZIP, "r") as zf:
        if "lib/element.py" not in zf.namelist():
            return {"ok": False, "error": "lib/element.py missing inside plugin zip"}
        src = zf.read("lib/element.py").decode("utf-8", errors="replace")
    missing = [m for m in REQUIRED_ELEMENT_MARKERS if m not in src]
    compiles = True
    compile_err = None
    try:
        compile(src, "lib/element.py", "exec")
    except SyntaxError as exc:
        compiles = False
        compile_err = str(exc)
    return {
        "ok": (len(missing) == 0 and compiles),
        "missing_markers": missing,
        "compiles": compiles,
        "compile_error": compile_err,
    }


def apply_plugin_zip_patch() -> dict:
    if not os.path.exists(PATCHED_ELEMENT_ASSET):
        raise FileNotFoundError(f"Missing patched_element asset: {PATCHED_ELEMENT_ASSET}")
    os.makedirs(PLUGIN_BACKUP_DIR, exist_ok=True)
    bak_path = os.path.join(PLUGIN_BACKUP_DIR, "Ebook Translator.zip.bak")
    shutil.copy2(PLUGIN_ZIP, bak_path)

    with open(PATCHED_ELEMENT_ASSET, "r", encoding="utf-8") as f:
        patched_src = f.read()
    compile(patched_src, "lib/element.py", "exec")

    with zipfile.ZipFile(PLUGIN_ZIP, "r") as zin:
        raw_orig = zin.read("lib/element.py")
        crlf = b"\r\n" in raw_orig
        out_bytes = (patched_src.replace("\n", "\r\n") if crlf else patched_src).encode("utf-8")
        tmp_zip = PLUGIN_ZIP + ".tmp"
        with zipfile.ZipFile(tmp_zip, "w") as zout:
            for item in zin.infolist():
                if item.filename == "lib/element.py":
                    zout.writestr(item, out_bytes)
                else:
                    zout.writestr(item, zin.read(item.filename))
    shutil.move(tmp_zip, PLUGIN_ZIP)
    shutil.copy2(PATCHED_ELEMENT_ASSET, os.path.join(PLUGIN_BACKUP_DIR, "patched_element.py"))
    return {"patched": True, "backup": bak_path}


def _count_glossary_entries(path: str | None) -> int:
    if not path or not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read().strip().lstrip("\ufeff")
    except Exception:
        return 0
    if not raw:
        return 0
    return len([b for b in raw.split("\n\n") if b.strip()])


def check_plugin_config() -> dict:
    if not os.path.exists(PLUGIN_CFG):
        return {"ok": False, "error": f"Missing config: {PLUGIN_CFG}"}
    with open(PLUGIN_CFG, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    ds = (cfg.get("engine_preferences") or {}).get("DeepSeek") or {}
    prompt = ds.get("prompt") or ""
    issues = []
    if cfg.get("translate_engine") != "DeepSeek":
        issues.append("translate_engine != DeepSeek")
    if cfg.get("merge_enabled") is not True:
        issues.append("merge_enabled != True")
    if int(cfg.get("merge_length") or 0) != 3000:
        issues.append("merge_length != 3000")
    if float(ds.get("temperature") or 1.0) > 0.5:
        issues.append("temperature > 0.5")
    if float(ds.get("request_timeout") or 0) < 120:
        issues.append("request_timeout < 120")
    if "<slang>" not in prompt or "<tlang>" not in prompt:
        issues.append("prompt missing <slang> or <tlang>")
    if "Terminology" not in prompt or "wordplay fidelity" not in prompt:
        issues.append("prompt missing Rule 6 (Terminology & wordplay fidelity)")
    if "semantic unpacking" not in prompt:
        issues.append("prompt missing Rule 6 semantic unpacking directive")
    if "split/merge sentences" not in prompt:
        issues.append("prompt missing v2.1 sentence-level flexibility rule (Rule 1)")
    if "anti-AI-slop" not in prompt:
        issues.append("prompt missing v2.3 Vietnamese anti-AI-slop rule (Rule 1)")
    if "traditional Vietnamese tone placement" not in prompt:
        issues.append("prompt missing Rule 7 (Editorial punctuation, tone marks & emphasis)")
    has_book_context = BOOK_CONTEXT_START in prompt and BOOK_CONTEXT_END in prompt
    glossary_enabled = bool(cfg.get("glossary_enabled"))
    glossary_path = cfg.get("glossary_path") or DEFAULT_GLOSSARY_PATH
    glossary_entries = _count_glossary_entries(glossary_path)
    if not glossary_enabled:
        issues.append("glossary_enabled != True")
    if glossary_entries == 0:
        issues.append(f"glossary file empty or missing ({glossary_path}); run extract_glossary.py first")
    has_api_key = bool([k for k in (ds.get("api_keys") or []) if str(k).strip()])
    return {
        "ok": len(issues) == 0,
        "issues": issues,
        "translate_engine": cfg.get("translate_engine"),
        "merge_enabled": cfg.get("merge_enabled"),
        "merge_length": cfg.get("merge_length"),
        "translation_position": cfg.get("translation_position"),
        "glossary_enabled": glossary_enabled,
        "glossary_path": glossary_path,
        "glossary_entries": glossary_entries,
        "has_book_context": has_book_context,
        "temperature": ds.get("temperature"),
        "request_timeout": ds.get("request_timeout"),
        "has_api_key": has_api_key,
    }


def apply_plugin_config_patch(book_context: str | None = None, preserve_book_context: bool = True) -> dict:
    with open(PLUGIN_CFG, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    shutil.copy2(PLUGIN_CFG, PLUGIN_CFG + ".bak")
    cfg["cache_enabled"] = True
    cfg["translate_engine"] = "DeepSeek"
    cfg["merge_enabled"] = True
    cfg["merge_length"] = 3000
    cfg["glossary_enabled"] = True
    cfg["glossary_path"] = cfg.get("glossary_path") or DEFAULT_GLOSSARY_PATH
    os.makedirs(os.path.dirname(cfg["glossary_path"]), exist_ok=True)
    if not os.path.exists(cfg["glossary_path"]):
        with open(cfg["glossary_path"], "w", encoding="utf-8") as gf:
            gf.write("")
    ep = cfg.setdefault("engine_preferences", {})
    ds = ep.setdefault("DeepSeek", {})
    existing_prompt = ds.get("prompt") or ""
    effective_context = book_context
    if effective_context is None and preserve_book_context:
        if BOOK_CONTEXT_START in existing_prompt and BOOK_CONTEXT_END in existing_prompt:
            s_idx = existing_prompt.index(BOOK_CONTEXT_START)
            e_idx = existing_prompt.index(BOOK_CONTEXT_END) + len(BOOK_CONTEXT_END)
            effective_context = existing_prompt[s_idx:e_idx]
    # Never alter or expose api_keys
    ds.setdefault("model", "deepseek-chat")
    ds["sampling"] = "temperature"
    ds["temperature"] = 0.4
    ds["top_p"] = 1.0
    ds["stream"] = True
    ds["concurrency_limit"] = 3
    ds["request_interval"] = 0.5
    ds["request_attempt"] = 3
    ds["request_timeout"] = 120.0
    ds["max_error_count"] = 10
    ds["target_lang"] = "Vietnamese"
    ds["prompt"] = build_recommended_prompt(effective_context)
    with open(PLUGIN_CFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return {"config_updated": True, "has_book_context": bool(effective_context)}


def check_calibre_common_options() -> dict:
    try:
        from calibre.ebooks.conversion import config as ccfg
    except Exception as exc:
        return {"ok": False, "error": f"Run via calibre-debug to inspect Calibre options: {exc}"}

    ps = ccfg.load_defaults("page_setup")
    lf = ccfg.load_defaults("look_and_feel")
    issues = []
    if ps.get("output_profile") != "tablet":
        issues.append(f"output_profile={ps.get('output_profile')} (expected tablet)")
    for mkey in ("margin_top", "margin_bottom", "margin_left", "margin_right"):
        if float(ps.get(mkey) or 0) < 16.0:
            issues.append(f"{mkey}={ps.get(mkey)} < 16")
    if float(lf.get("minimum_line_height") or 0) < 150.0:
        issues.append(f"minimum_line_height={lf.get('minimum_line_height')} < 150")
    if not lf.get("insert_blank_line"):
        issues.append("insert_blank_line is False")
    extra_css = lf.get("extra_css") or ""
    if "max-width: 100%" not in extra_css:
        issues.append("extra_css missing max-width: 100%")
    if "hyphens: none" not in extra_css or "font-style: italic" not in extra_css:
        issues.append("extra_css missing Design 101 anti-river / emphasis rules")
    return {
        "ok": len(issues) == 0,
        "issues": issues,
        "output_profile": ps.get("output_profile"),
        "margins": {k: ps.get(k) for k in ("margin_top", "margin_bottom", "margin_left", "margin_right")},
        "minimum_line_height": lf.get("minimum_line_height"),
        "insert_blank_line": lf.get("insert_blank_line"),
    }


def apply_calibre_common_options() -> dict:
    from calibre.ebooks.conversion import config as ccfg

    ps = ccfg.load_defaults("page_setup")
    ps.update({
        "output_profile": "tablet",
        "margin_top": 18.0,
        "margin_bottom": 18.0,
        "margin_left": 16.0,
        "margin_right": 16.0,
    })
    ccfg.save_defaults("page_setup", ps)

    lf = ccfg.load_defaults("look_and_feel")
    lf.update({
        "minimum_line_height": 160.0,
        "insert_blank_line": True,
        "insert_blank_line_size": 0.8,
        "extra_css": RECOMMENDED_EXTRA_CSS,
    })
    ccfg.save_defaults("look_and_feel", lf)
    return {"calibre_defaults_updated": True}


def main():
    parser = argparse.ArgumentParser(description="Check or repair Calibre Ebook Translator & global defaults.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check current status without modifying files (default).")
    mode.add_argument("--apply", action="store_true", help="Apply plugin patch, DeepSeek config, and Calibre defaults.")
    parser.add_argument("--json", action="store_true", help="Print JSON output.")
    args = parser.parse_args()

    applied = {}
    if args.apply:
        applied["plugin_zip"] = apply_plugin_zip_patch()
        applied["plugin_config"] = apply_plugin_config_patch()
        applied["calibre_options"] = apply_calibre_common_options()

    report = {
        "plugin_zip": check_plugin_zip(),
        "plugin_config": check_plugin_config(),
        "calibre_common_options": check_calibre_common_options(),
    }
    if applied:
        report["applied"] = applied
    report["passed"] = (
        report["plugin_zip"]["ok"]
        and report["plugin_config"]["ok"]
        and report["calibre_common_options"]["ok"]
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("PASSED:" if report["passed"] else "NEEDS_ATTENTION:", json.dumps(report, ensure_ascii=False))
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
