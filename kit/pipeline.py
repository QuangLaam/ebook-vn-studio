"""End-to-end post-translation EPUB repair pipeline with Design 101 layout, parity checks, and atomic rollback."""

import argparse
import json
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.epub_gate import run_epub_gate
from kit.fix_toc import inspect_and_repair_toc
from kit.heal_images import heal_epub_images
from kit.polish_typography import polish_epub


def run_pipeline(
    epub_path: str,
    mode: str = "only",
    css_only_typography: bool = False,
    profile: str = "auto",
    source_path: str | None = None,
    tone_style: str = "old",
) -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"EPUB not found: {epub_path}")

    bak_path = epub_path + ".pipeline.bak"
    shutil.copy2(epub_path, bak_path)
    try:
        img_res = heal_epub_images(epub_path, bilingual=(mode == "bilingual"))
        typo_res = polish_epub(
            epub_path,
            css_only=(css_only_typography or mode == "bilingual"),
            profile=profile,
            source_path=source_path,
            tone_style=tone_style,
        )
        toc_res = inspect_and_repair_toc(epub_path, repair_broken_anchors=True)
        gate_tone = tone_style if tone_style in ("old", "new") else "old"
        gate_res = run_epub_gate(epub_path, mode=mode, source_path=source_path, tone_style=gate_tone)
    except Exception:
        shutil.copy2(bak_path, epub_path)
        os.remove(bak_path)
        raise

    os.remove(bak_path)
    return {
        "epub": epub_path,
        "mode": mode,
        "profile": typo_res["resolved_profile"],
        "images": {"stitched": img_res["stitched_count"], "dedup": img_res["bilingual_dedup_count"]},
        "typography": typo_res,
        "toc_repaired": {
            "ncx": len(toc_res["repaired_ncx"]),
            "html": len(toc_res["repaired_html_links"]),
            "nav_toc": toc_res.get("rebuilt_nav_toc", 0),
        },
        "gate": gate_res,
        "passed": gate_res["passed"],
    }


def main():
    parser = argparse.ArgumentParser(description="Run full post-translation repair & 9-gate verification pipeline.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--mode", choices=("only", "bilingual"), default="only", help="Edition mode.")
    parser.add_argument("--css-only-typography", action="store_true", help="Keep paragraph structure untouched and apply Design 101 CSS/micro-typography only.")
    parser.add_argument("--profile", choices=("auto", "nonfiction", "fiction"), default="auto", help="Editorial rhythm profile.")
    parser.add_argument("--source", default=None, help="Optional original EPUB/PDF for 1-1 parity verification.")
    parser.add_argument(
        "--tone-style",
        choices=("old", "new", "keep"),
        default="old",
        help="Vietnamese oa/oe/uy tone placement style (default: old).",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON summary.")
    args = parser.parse_args()

    res = run_pipeline(
        args.epub_path,
        mode=args.mode,
        css_only_typography=args.css_only_typography,
        profile=args.profile,
        source_path=args.source,
        tone_style=args.tone_style,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("PIPELINE_PASSED:" if res["passed"] else "PIPELINE_FAILED:", json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res["passed"] else 1)


if __name__ == "__main__":
    main()
