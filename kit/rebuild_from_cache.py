"""Rebuild a Vietnamese-only or bilingual EPUB strictly from existing Calibre SQLite translation cache (zero API calls)."""

import argparse
import json
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def rebuild_from_cache(input_path: str, output_path: str, mode: str = "only", title: str | None = None) -> dict:
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Source file not found: {input_path}")

    import calibre.customize.ui as cui  # noqa: F401
    from calibre.ebooks.metadata.meta import get_metadata, set_metadata
    from calibre_plugins.ebook_translator.lib.cache import TranslationCache
    from calibre_plugins.ebook_translator.lib.config import Configuration, get_config
    from calibre_plugins.ebook_translator.lib.conversion import convert_item
    from calibre_plugins.ebook_translator.lib.utils import uid

    cfg = get_config()
    engine_name = cfg.get("translate_engine") or "DeepSeek"
    merge_length = str(cfg.get("merge_length") or 3000)
    cid = uid(input_path + engine_name + "Vietnamese" + merge_length + "")
    cache_file = os.path.join(TranslationCache.cache_path, f"{cid}.db")
    if not os.path.exists(cache_file):
        raise FileNotFoundError(
            f"Refusing to run: SQLite cache missing ({cache_file}). Translate in Calibre first so zero API calls occur here."
        )

    orig_get = Configuration.get

    def patched_get(self, key, default=None):
        if key == "translation_position":
            return mode
        if key == "original_color":
            return None if mode == "only" else "#888888"
        return orig_get(self, key, default)

    Configuration.get = patched_get
    base, ext = os.path.splitext(output_path)
    tmp_out = f"{base}.rebuild{ext or '.epub'}"
    if os.path.exists(tmp_out):
        os.remove(tmp_out)

    book_title = title or os.path.splitext(os.path.basename(input_path))[0]
    try:
        convert_item(
            ebook_title=book_title,
            input_path=input_path,
            output_path=tmp_out,
            source_lang="Auto detect",
            target_lang="Vietnamese",
            cache_only=True,
            is_batch=False,
            format="epub",
            encoding="utf-8",
            direction="auto",
            notification=lambda p, m="": None,
        )

        with open(tmp_out, "r+b") as f:
            mi = get_metadata(f, "epub")
            if title:
                mi.title = title
            elif "[Vietnamese]" not in (mi.title or "") and "[Tiếng Việt]" not in (mi.title or ""):
                suffix = "[Tiếng Việt]" if mode == "only" else "[Vietnamese]"
                mi.title = f"{mi.title} {suffix}"
            mi.language = "vi"
            tag = "Translated by Ebook Translator: https://translator.bookfere.com"
            if tag not in (mi.tags or []):
                mi.tags = list(mi.tags or []) + [tag]
            set_metadata(f, mi, "epub")

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        shutil.move(tmp_out, output_path)
    finally:
        Configuration.get = orig_get
        if os.path.exists(tmp_out):
            os.remove(tmp_out)

    return {
        "input_path": input_path,
        "output_path": output_path,
        "mode": mode,
        "cache_db": cache_file,
        "size_bytes": os.path.getsize(output_path),
    }


def main():
    parser = argparse.ArgumentParser(description="Rebuild EPUB from existing Ebook Translator cache (zero API calls).")
    parser.add_argument("--input", required=True, help="Original source EPUB or PDF path.")
    parser.add_argument("--output", required=True, help="Destination EPUB path.")
    parser.add_argument("--mode", choices=("only", "below"), default="only", help="Translation position mode.")
    parser.add_argument("--title", default=None, help="Optional custom output title.")
    parser.add_argument("--json", action="store_true", help="Output JSON summary.")
    args = parser.parse_args()

    res = rebuild_from_cache(args.input, args.output, mode=args.mode, title=args.title)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("REBUILT_FROM_CACHE:", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
