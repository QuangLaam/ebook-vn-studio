"""Deterministic 9-gate security, integrity, Design 101 layout, TOC, and source-parity verifier for Vietnamese EPUBs."""

import argparse
import io
import json
import os
import re
import sys
import unicodedata
import zipfile
from PIL import Image

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.code_guard import extract_prose_without_code, is_bibliography_or_citation, is_code_element
from kit.compare_books import compare_books
from kit.css_foundation import is_dark_neutral_color, is_light_neutral_color
from kit.epub_conformance import run_epub_conformance
from kit.extract_glossary import load_keep_en_terms
from kit.fix_toc import inspect_and_repair_toc
from kit.heal_images import MAX_EINK_GATE_MP, MAX_EINK_GATE_SIDE, ink_spans, resolve_img_path, spans_overlap
from kit.polish_typography import COLOR_CLEAN_TAGS
from kit.security import (
    DANGEROUS_TAGS,
    DANGEROUS_URI_PREFIXES,
    XHTML_NS,
    XLINK_HREF,
    localname,
    parse_xml_safe,
    sha256_file,
    validate_zip_members,
)
from kit.vi_linguistics import DEFAULT_TONE_STYLE, inspect_epub_embedded_fonts, inspect_tone_and_encoding


def _has_hardcoded_bw_style(style: str) -> bool:
    for decl in style.split(";"):
        part = decl.strip()
        if ":" not in part:
            continue
        prop, val = part.split(":", 1)
        p_l = prop.strip().lower()
        v_l = re.sub(r"\s*!important\s*$", "", val.strip().lower())
        if p_l == "color" and is_dark_neutral_color(v_l):
            return True
        if p_l in ("background", "background-color") and is_light_neutral_color(v_l):
            return True
    return False


def _has_editorial_inline_trap(tag: str, cls: str, style: str) -> bool:
    if tag not in ("p", "li", "blockquote") or "heading_s4a" in cls:
        return False
    for decl in style.split(";"):
        part = decl.strip()
        if ":" not in part:
            continue
        prop, val = part.split(":", 1)
        p_l = prop.strip().lower()
        v_l = re.sub(r"\s*!important\s*$", "", val.strip().lower())
        if p_l == "text-transform" and v_l == "uppercase":
            return True
        if p_l == "letter-spacing" and v_l.startswith("-"):
            return True
        if p_l in ("transform", "-webkit-transform") and "skewx(" in v_l:
            return True
    return False


def run_epub_gate(
    epub_path: str,
    mode: str = "only",
    source_path: str | None = None,
    require_source: bool = False,
    tone_style: str = DEFAULT_TONE_STYLE,
    keep_en_path: str | None = None,
    require_epubcheck: bool = False,
    skip_epubcheck: bool = False,
    stitched_strips_merged: int = 0,
) -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"EPUB not found: {epub_path}")

    keep_en_terms = sorted(load_keep_en_terms(keep_en_path), key=len, reverse=True)
    keep_en_re = (
        re.compile(r"(?<!\w)(?:" + "|".join(re.escape(t) for t in keep_en_terms) + r")(?!\w)", re.IGNORECASE)
        if keep_en_terms
        else None
    )

    digest = sha256_file(epub_path)
    xml_errors = []
    threats = []
    raw_placeholders = 0
    total_paras = 0
    vi_paras = 0
    code_paras_skipped = 0
    en_prose_paras = []
    mega_blobs = []
    sliced_pairs = []
    img_meta_cache = {}
    has_editorial_css = False
    has_page_margins = False
    hardcoded_bw_inline_styles = 0
    editorial_inline_traps = 0
    non_nfc_paras = 0
    detached_punct_paras = 0
    flattened_lists = 0
    mojibake_paras = 0
    ocr_gibberish_paras = 0
    ocr_stutter_words = 0
    oversized_eink_images = []
    non_conforming_tone_words = 0
    _vi_lo = "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
    _vi_up = _vi_lo.upper()
    _ocr_gibberish_re = re.compile(rf"(?:[{_vi_lo}][{_vi_up}][{_vi_lo}{_vi_up}]+|[{_vi_lo}{_vi_up}]+[{_vi_up}][{_vi_lo}])")
    _cons_lo = "bcdfghklmnpqrstvwxzđ"
    _cons_up = _cons_lo.upper()
    _vi_lo_all = "a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
    _ocr_stutter_re = re.compile(
        rf"(?<!\w)(?:[{_cons_lo}][{_cons_up}]|[{_cons_up}][{_cons_lo}])[{_vi_lo_all}]+|(?<!\w)([{_cons_up}])\1[{_vi_lo_all}]{{2,}}"
    )
    css_texts = []

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        namelist = set(zf.namelist())

        def get_meta(zp):
            if zp not in img_meta_cache:
                im = Image.open(io.BytesIO(zf.read(zp)))
                img_meta_cache[zp] = ink_spans(im)
            return img_meta_cache[zp]

        for name in sorted(namelist):
            if name.endswith(".css"):
                css_txt = zf.read(name).decode("utf-8", errors="ignore")
                css_texts.append(css_txt)
                if "Editorial Design 101" in css_txt or "Editorial Vietnamese Ebook Typography" in css_txt:
                    has_editorial_css = True
                if "@page" in css_txt:
                    has_page_margins = True
                continue

            if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                bname_l = os.path.basename(name).lower()
                if "cover" not in bname_l:
                    try:
                        with Image.open(io.BytesIO(zf.read(name))) as im_chk:
                            iw, ih = im_chk.size
                            mp = (iw * ih) / 1_000_000.0
                            if max(iw, ih) > MAX_EINK_GATE_SIDE or mp > MAX_EINK_GATE_MP:
                                oversized_eink_images.append({"file": name, "size": [iw, ih], "mp": round(mp, 2)})
                    except Exception:
                        pass
                continue

            if name.endswith((".xhtml", ".html", ".htm", ".ncx", ".opf")):
                raw = zf.read(name)
                try:
                    root = parse_xml_safe(raw)
                except Exception as exc:
                    xml_errors.append({"file": name, "error": str(exc)})
                    continue

                if not name.endswith((".xhtml", ".html", ".htm")):
                    continue

                raw_txt = raw.decode("utf-8", errors="ignore")
                raw_placeholders += len(re.findall(r"\{\{id_[^}]+\}\}", raw_txt))

                for el in root.iter():
                    if not isinstance(el.tag, str):
                        continue
                    tag = localname(el).lower()
                    if tag in DANGEROUS_TAGS:
                        threats.append({"file": name, "type": f"tag:{tag}"})
                    if tag == "meta" and (el.get("http-equiv") or "").strip().lower() == "refresh":
                        threats.append({"file": name, "type": "meta-refresh"})
                    if tag in ("ul", "ol"):
                        in_nav = any(isinstance(anc.tag, str) and localname(anc).lower() == "nav" for anc in el.iterancestors())
                        has_li = any(isinstance(c.tag, str) and localname(c).lower() == "li" for c in el)
                        if not in_nav and not has_li and len("".join(el.itertext()).strip()) >= 20:
                            flattened_lists += 1
                    if tag in COLOR_CLEAN_TAGS:
                        st = el.get("style") or ""
                        if st and _has_hardcoded_bw_style(st):
                            hardcoded_bw_inline_styles += 1
                        if st and _has_editorial_inline_trap(tag, el.get("class") or "", st):
                            editorial_inline_traps += 1

                    for attr_name, attr_val in el.attrib.items():
                        al = attr_name.lower()
                        vl = (attr_val or "").strip().lower()
                        if al.startswith("on"):
                            threats.append({"file": name, "type": f"attr:{attr_name}"})
                        elif attr_name in ("href", "src", XLINK_HREF):
                            if any(vl.startswith(p) for p in DANGEROUS_URI_PREFIXES):
                                threats.append({"file": name, "type": f"uri:{vl[:24]}"})
                            elif tag == "img" and attr_name == "src" and vl.startswith(("http://", "https://")):
                                threats.append({"file": name, "type": f"remote_img:{vl[:40]}"})

                    ch = list(el)
                    for k in range(len(ch) - 1):
                        if (
                            isinstance(ch[k].tag, str)
                            and isinstance(ch[k + 1].tag, str)
                            and localname(ch[k]) == "img"
                            and localname(ch[k + 1]) == "img"
                        ):
                            if not (ch[k].tail and ch[k].tail.strip()):
                                pa = resolve_img_path(name, ch[k].get("src", ""))
                                pb = resolve_img_path(name, ch[k + 1].get("src", ""))
                                if pa in namelist and pb in namelist:
                                    wa, ha, _, ba = get_meta(pa)
                                    wb, hb, tb, _ = get_meta(pb)
                                    if wa == wb and abs(ha - hb) <= 6 and spans_overlap(ba, tb):
                                        sliced_pairs.append({"file": name, "a": pa, "b": pb})

                for p in root.findall(f".//{{{XHTML_NS}}}p"):
                    txt = "".join(p.itertext()).strip()
                    if not txt:
                        continue
                    total_paras += 1
                    if is_code_element(p):
                        code_paras_skipped += 1
                        continue
                    prose_txt = extract_prose_without_code(p)
                    no_urls = re.sub(r"https?://\S+", "", prose_txt)
                    if (p.get("lang") or "").lower().startswith("vi") or (
                        bool(
                            re.search(
                                r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]",
                                prose_txt,
                                re.IGNORECASE,
                            )
                        )
                    ):
                        vi_paras += 1
                        if not unicodedata.is_normalized("NFC", prose_txt):
                            non_nfc_paras += 1
                        if re.search(r"[\wÀ-ỹ][ \t]+[?!;]", no_urls):
                            detached_punct_paras += 1
                        ling = inspect_tone_and_encoding(prose_txt, expected_style=tone_style)
                        if ling["mojibake_hits"] > 0:
                            mojibake_paras += 1
                        if _ocr_gibberish_re.search(prose_txt):
                            ocr_gibberish_paras += 1
                        for m_st in _ocr_stutter_re.finditer(prose_txt):
                            tok_st = m_st.group(0)
                            tok_lo = tok_st.lower()
                            if tok_lo in ("mmm", "hmm", "zzz", "zzzz", "shhh", "brrr", "xxx"):
                                continue
                            if tok_st[0].lower() == tok_st[1].lower() and not (
                                tok_st[0] == "L" and tok_st[1] == "l" and tok_st[2:].lower().startswith(("oyd", "an", "ama", "ava", "ewe", "ora"))
                            ):
                                ocr_stutter_words += 1
                        non_conforming_tone_words += ling["non_conforming_tone_words"]
                        br_count = len(p.findall(f".//{{{XHTML_NS}}}br"))
                        if br_count >= 4 and len(txt) >= 500:
                            mega_blobs.append({"file": name, "br_count": br_count, "len": len(txt), "preview": txt[:60]})
                    elif mode == "only":
                        if is_bibliography_or_citation(prose_txt):
                            continue
                        cleaned_en = keep_en_re.sub(" ", no_urls) if keep_en_re else no_urls
                        alpha_words = re.findall(r"\b[A-Za-z]{4,}\b", cleaned_en)
                        if len(alpha_words) >= 5:
                            en_prose_paras.append({"file": name, "preview": txt[:60]})

        font_report = inspect_epub_embedded_fonts(zf)

    # --- List consistency audit (catches double bullets, 1. 1), • (1), ▪ runs, 1) runs, negative indents) ---
    list_issues = {
        "li_manual_symbols": 0,
        "ol_double_numbers": 0,
        "ul_paren_number_runs": 0,
        "p_square_bullet_items": 0,
        "p_rparen_number_items": 0,
        "css_list_negative_indents": 0,
    }
    list_samples: list[dict] = []
    _li_sym_re = re.compile(r"^[•■▪●◦□◆◇▸‣⁃][\s\u00a0]*")
    _p_sq_re = re.compile(r"^[▪■][\s\u00a0]+")
    _p_rp_re = re.compile(r"^\d+\)\s+")

    for css_txt in css_texts:
        for blk in re.findall(r"[^{}]+\{[^}]*\}", css_txt):
            if ".list" in blk and ".toc" not in blk.lower():
                if re.search(r"margin(?:-left)?\s*:[^;]*-\d+(?:\.\d+)?em", blk):
                    list_issues["css_list_negative_indents"] += 1

    with zipfile.ZipFile(epub_path, "r") as zf_lst:
        for lname in sorted(zf_lst.namelist()):
            if not lname.lower().endswith((".xhtml", ".html", ".htm")):
                continue
            low_l = lname.lower()
            if "nav." in low_l or "toc." in low_l:
                continue
            try:
                lroot = parse_xml_safe(zf_lst.read(lname))
            except Exception:
                continue
            for el in lroot.iter():
                if not isinstance(el.tag, str) or is_code_element(el):
                    continue
                ltg = localname(el).lower()
                if ltg == "ul":
                    lis = [c for c in el if isinstance(c.tag, str) and localname(c).lower() == "li"]
                    if len(lis) >= 2:
                        seq_paren = True
                        for idx_l, li in enumerate(lis, 1):
                            lt = re.sub(r"\s+", " ", "".join(li.itertext())).strip()
                            if not re.match(rf"^\({idx_l}\)\s+", lt):
                                seq_paren = False
                                break
                        if seq_paren:
                            list_issues["ul_paren_number_runs"] += 1
                            if len(list_samples) < 5:
                                list_samples.append({"file": lname, "kind": "ul_paren_number_run", "count": len(lis)})
                    for li in lis:
                        lt = re.sub(r"\s+", " ", "".join(li.itertext())).strip()
                        if _li_sym_re.match(lt):
                            list_issues["li_manual_symbols"] += 1
                            if len(list_samples) < 5:
                                list_samples.append({"file": lname, "kind": "li_manual_symbol", "preview": lt[:55]})
                elif ltg == "ol":
                    lis = [c for c in el if isinstance(c.tag, str) and localname(c).lower() == "li"]
                    if len(lis) >= 2:
                        seq_ol = True
                        for idx_l, li in enumerate(lis, 1):
                            lt = re.sub(r"\s+", " ", "".join(li.itertext())).strip()
                            if not re.match(rf"^(?:\({idx_l}\)|{idx_l}[\.\)])\s+", lt):
                                seq_ol = False
                                break
                        if seq_ol:
                            list_issues["ol_double_numbers"] += len(lis)
                            if len(list_samples) < 5:
                                list_samples.append({"file": lname, "kind": "ol_double_number", "count": len(lis)})
                elif ltg not in ("li", "p"):
                    kids = list(el)
                    i_k = 0
                    while i_k < len(kids):
                        ck = kids[i_k]
                        if isinstance(ck.tag, str) and localname(ck).lower() == "p":
                            tk = re.sub(r"\s+", " ", "".join(ck.itertext())).strip()
                            if _p_sq_re.match(tk):
                                rlen = 0
                                while i_k < len(kids) and isinstance(kids[i_k].tag, str) and localname(kids[i_k].tag).lower() == "p":
                                    tk2 = re.sub(r"\s+", " ", "".join(kids[i_k].itertext())).strip()
                                    if not _p_sq_re.match(tk2):
                                        break
                                    rlen += 1
                                    i_k += 1
                                if rlen >= 2:
                                    list_issues["p_square_bullet_items"] += rlen
                                    if len(list_samples) < 5:
                                        list_samples.append({"file": lname, "kind": "p_square_bullet_run", "count": rlen})
                                continue
                            if _p_rp_re.match(tk):
                                rlen = 0
                                while i_k < len(kids) and isinstance(kids[i_k].tag, str) and localname(kids[i_k].tag).lower() == "p":
                                    tk2 = re.sub(r"\s+", " ", "".join(kids[i_k].itertext())).strip()
                                    if not _p_rp_re.match(tk2):
                                        break
                                    rlen += 1
                                    i_k += 1
                                if rlen >= 2:
                                    list_issues["p_rparen_number_items"] += rlen
                                    if len(list_samples) < 5:
                                        list_samples.append({"file": lname, "kind": "p_rparen_number_run", "count": rlen})
                                continue
                        i_k += 1

    font_face_blocks = [
        blk.lower()
        for css_txt in css_texts
        for blk in re.findall(r"@font-face\s*\{[^}]*\}", css_txt, flags=re.IGNORECASE | re.DOTALL)
    ]
    active_incomplete_vi_fonts = 0
    for f_info in font_report["incomplete_fonts"]:
        bname = os.path.basename(f_info["file"]).lower()
        if any(bname in blk for blk in font_face_blocks):
            active_incomplete_vi_fonts += 1

    toc_report = inspect_and_repair_toc(epub_path, repair_broken_anchors=False, source_path=source_path)
    en_ratio_ok = (len(en_prose_paras) <= 5) or (total_paras > 0 and (len(en_prose_paras) / total_paras) < 0.01)
    detached_ratio_ok = (detached_punct_paras / max(1, vi_paras)) <= 0.02
    tone_ratio_ok = (non_conforming_tone_words / max(1, vi_paras)) <= 0.005

    gates = {
        "zip_and_xml_valid": {"ok": len(xml_errors) == 0, "errors": xml_errors},
        "zero_active_threats": {"ok": len(threats) == 0, "threats": threats[:10]},
        "zero_raw_placeholders": {"ok": raw_placeholders == 0, "count": raw_placeholders},
        "untranslated_en_check": {
            "ok": True if mode == "bilingual" else en_ratio_ok,
            "mode": mode,
            "count": len(en_prose_paras),
            "samples": en_prose_paras[:5],
        },
        "zero_mega_blobs": {"ok": len(mega_blobs) == 0, "count": len(mega_blobs), "samples": mega_blobs[:5]},
        "zero_sliced_strips": {"ok": len(sliced_pairs) == 0, "count": len(sliced_pairs), "samples": sliced_pairs[:5]},
        "toc_integrity": {
            "ok": toc_report["passed"] and (toc_report["ncx_files"] >= 1 or toc_report.get("nav_toc_files", 0) >= 1),
            "broken_ncx": toc_report["broken_ncx"][:5],
            "broken_html_links": toc_report["broken_html_links"][:5],
        },
        "design_101_layout": {
            "ok": (
                has_editorial_css
                and hardcoded_bw_inline_styles == 0
                and editorial_inline_traps == 0
                and non_nfc_paras == 0
                and detached_ratio_ok
                and flattened_lists == 0
                and mojibake_paras == 0
                and ocr_gibberish_paras == 0
                and ocr_stutter_words == 0
                and len(oversized_eink_images) == 0
                and tone_ratio_ok
                and active_incomplete_vi_fonts == 0
            ),
            "has_editorial_css": has_editorial_css,
            "has_page_margins": has_page_margins,
            "hardcoded_bw_inline_styles": hardcoded_bw_inline_styles,
            "editorial_inline_traps": editorial_inline_traps,
            "non_nfc_paras": non_nfc_paras,
            "detached_punct_paras": detached_punct_paras,
            "flattened_lists": flattened_lists,
            "tone_style": tone_style,
            "mojibake_paras": mojibake_paras,
            "ocr_gibberish_paras": ocr_gibberish_paras,
            "ocr_stutter_words": ocr_stutter_words,
            "oversized_eink_images": len(oversized_eink_images),
            "oversized_eink_samples": oversized_eink_images[:5],
            "non_conforming_tone_words": non_conforming_tone_words,
            "embedded_fonts_checked": font_report["fonts_checked"],
            "active_incomplete_vi_fonts": active_incomplete_vi_fonts,
        },
    }

    if source_path:
        cmp = compare_books(
            source_path,
            epub_path,
            mode=mode,
            stitched_strips_merged=stitched_strips_merged,
        )
        gates["source_parity"] = {
            "ok": cmp["passed"],
            "status": "PASS" if cmp["passed"] else "FAIL",
            "skipped": False,
            "book_char_ratio": cmp["checks"]["flow_completeness"]["book_char_ratio"],
            "failed_dimensions": [k for k, v in cmp["checks"].items() if not v["ok"]],
            "checks": cmp["checks"],
        }
        if "pdf_intake" in cmp:
            gates["source_parity"]["pdf_intake"] = cmp["pdf_intake"]
    else:
        gates["source_parity"] = {
            "ok": not require_source,
            "status": "FAIL" if require_source else "UNVERIFIED",
            "skipped": True,
            "note": "Pass --source <orig.epub|pdf> to run 1-1 source-vs-translation parity check",
        }

    list_issue_total = sum(list_issues.values())
    gates["list_consistency"] = {
        "ok": list_issue_total == 0,
        "status": "PASS" if list_issue_total == 0 else "FAIL",
        "total_issues": list_issue_total,
        "details": list_issues,
        "samples": list_samples,
    }

    gates["epub_conformance"] = run_epub_conformance(
        epub_path,
        require_epubcheck=require_epubcheck,
        skip_epubcheck=skip_epubcheck,
    )

    passed = all(g["ok"] for g in gates.values())
    if not passed:
        verification_status = "FAIL"
    elif not source_path:
        verification_status = "UNVERIFIED_NO_SOURCE"
    else:
        verification_status = "PASS"
    return {
        "epub": epub_path,
        "sha256": digest,
        "metrics": {
            "total_paras": total_paras,
            "vi_paras": vi_paras,
            "code_paras_skipped": code_paras_skipped,
        },
        "gates": gates,
        "verification_status": verification_status,
        "passed": passed,
    }


def main():
    parser = argparse.ArgumentParser(description="Run 10-gate security, Design 101, EPUBCheck conformance, and source-parity check on Vietnamese EPUB.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--mode", choices=("only", "bilingual"), default="only", help="Expected edition mode.")
    parser.add_argument("--source", default=None, help="Optional original EPUB/PDF for 1-1 parity verification.")
    parser.add_argument("--require-source", action="store_true", help="Fail gate if --source is omitted.")
    parser.add_argument("--require-epubcheck", action="store_true", help="Fail gate if official W3C epubcheck binary is not installed.")
    parser.add_argument("--skip-epubcheck", action="store_true", help="Skip external W3C epubcheck binary and run offline conformance checks only.")
    parser.add_argument(
        "--tone-style",
        choices=("old", "new"),
        default=DEFAULT_TONE_STYLE,
        help="Expected Vietnamese oa/oe/uy tone placement style (default: old).",
    )
    parser.add_argument(
        "--keep-en",
        default=None,
        help="Optional file of intentionally kept English terms excluded from untranslated_en_check.",
    )
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any gate fails.")
    parser.add_argument("--json", action="store_true", help="Print JSON report.")
    args = parser.parse_args()

    report = run_epub_gate(
        args.epub_path,
        mode=args.mode,
        source_path=args.source,
        require_source=args.require_source,
        tone_style=args.tone_style,
        keep_en_path=args.keep_en,
        require_epubcheck=args.require_epubcheck,
        skip_epubcheck=args.skip_epubcheck,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("GATE_PASSED:" if report["passed"] else "GATE_FAILED:", json.dumps(report, ensure_ascii=False))
    if args.strict and not report["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
