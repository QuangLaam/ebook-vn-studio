"""End-to-end post-translation EPUB repair pipeline with Design 101 layout, parity checks, exception audit, and transactional candidate rollback."""

import argparse
import json
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.audit_exceptions import audit_epub_exceptions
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
    require_source: bool = False,
    tone_style: str = "old",
    keep_en_path: str | None = None,
    keep_failed_output: bool = False,
    strict_audit: bool = False,
) -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"EPUB not found: {epub_path}")

    candidate_path = epub_path + ".pipeline.candidate.epub"
    failed_candidate_path = epub_path + ".failed-candidate.epub"
    shutil.copy2(epub_path, candidate_path)
    try:
        img_res = heal_epub_images(candidate_path, bilingual=(mode == "bilingual"))
        typo_res = polish_epub(
            candidate_path,
            css_only=(css_only_typography or mode == "bilingual"),
            profile=profile,
            source_path=source_path,
            tone_style=tone_style,
            is_bilingual=(mode == "bilingual"),
        )
        toc_res = inspect_and_repair_toc(candidate_path, repair_broken_anchors=True, source_path=source_path)
        gate_tone = tone_style if tone_style in ("old", "new") else "old"
        gate_res = run_epub_gate(
            candidate_path,
            mode=mode,
            source_path=source_path,
            require_source=require_source,
            tone_style=gate_tone,
            keep_en_path=keep_en_path,
            stitched_strips_merged=img_res.get("strips_merged", 0),
        )
        audit_res = audit_epub_exceptions(
            candidate_path,
            source_path=source_path,
            mode=mode,
            keep_en_path=keep_en_path,
        )
    except Exception:
        if os.path.exists(candidate_path):
            os.remove(candidate_path)
        raise

    release_passed = gate_res["passed"] and (audit_res["clean_pass"] if strict_audit else True)
    rolled_back = False
    saved_candidate = None
    if release_passed or keep_failed_output:
        shutil.move(candidate_path, epub_path)
        if os.path.exists(failed_candidate_path):
            os.remove(failed_candidate_path)
    else:
        shutil.move(candidate_path, failed_candidate_path)
        rolled_back = True
        saved_candidate = failed_candidate_path

    gate_res["epub"] = epub_path if not rolled_back else failed_candidate_path
    audit_res["epub"] = epub_path if not rolled_back else failed_candidate_path

    return {
        "epub": epub_path,
        "mode": mode,
        "profile": typo_res["resolved_profile"],
        "verification_status": gate_res["verification_status"],
        "rolled_back": rolled_back,
        "failed_candidate_path": saved_candidate,
        "images": {
            "stitched": img_res["stitched_count"],
            "strips_merged": img_res.get("strips_merged", 0),
            "dedup": img_res["bilingual_dedup_count"],
            "eink_optimized": img_res.get("eink_optimized", {}),
        },
        "typography": typo_res,
        "toc_repaired": {
            "ncx": len(toc_res["repaired_ncx"]),
            "html": len(toc_res["repaired_html_links"]),
            "degraded_anchors": toc_res.get("degraded_anchors_count", 0),
            "nav_toc": toc_res.get("rebuilt_nav_toc", 0),
            "inbook_toc": toc_res.get("rebuilt_inbook_toc", 0),
            "flattened_html_toc_restored": toc_res.get("restored_flattened_html_toc", 0),
            "empty_lists_removed": toc_res.get("empty_lists_removed", 0),
            "toc_tree_fixes": toc_res.get("toc_tree_fixes", 0),
        },
        "gate": gate_res,
        "audit": audit_res["summary"],
        "audit_clean_pass": audit_res["clean_pass"],
        "passed": release_passed,
    }


def main():
    parser = argparse.ArgumentParser(description="Run full post-translation repair, exception audit & 9-gate verification pipeline.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--mode", choices=("only", "bilingual"), default="only", help="Edition mode.")
    parser.add_argument("--css-only-typography", action="store_true", help="Keep paragraph structure untouched and apply Design 101 CSS/micro-typography only.")
    parser.add_argument("--profile", choices=("auto", "nonfiction", "fiction"), default="auto", help="Editorial rhythm profile.")
    parser.add_argument("--source", default=None, help="Optional original EPUB/PDF for 1-1 parity verification.")
    parser.add_argument("--require-source", action="store_true", help="Fail gate if --source is omitted.")
    parser.add_argument(
        "--tone-style",
        choices=("old", "new", "keep"),
        default="old",
        help="Vietnamese oa/oe/uy tone placement style (default: old).",
    )
    parser.add_argument(
        "--keep-en",
        default=None,
        help="Optional file of intentionally kept English terms excluded from untranslated_en_check and P0 leaks.",
    )
    parser.add_argument(
        "--strict-audit",
        action="store_true",
        help="Also require zero P0_CRITICAL audit exceptions before committing candidate output.",
    )
    parser.add_argument(
        "--keep-failed-output",
        action="store_true",
        help="Overwrite target EPUB even when verification fails (default: keep target untouched and write .failed-candidate.epub).",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON summary.")
    args = parser.parse_args()

    res = run_pipeline(
        args.epub_path,
        mode=args.mode,
        css_only_typography=args.css_only_typography,
        profile=args.profile,
        source_path=args.source,
        require_source=args.require_source,
        tone_style=args.tone_style,
        keep_en_path=args.keep_en,
        keep_failed_output=args.keep_failed_output,
        strict_audit=args.strict_audit,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("PIPELINE_PASSED:" if res["passed"] else "PIPELINE_FAILED:", json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res["passed"] else 1)


if __name__ == "__main__":
    main()
