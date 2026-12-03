"""100% offline structural, flow, numbering, punctuation, and TOC parity comparator between source and translated books."""

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members

EBOOK_CONVERT = "/Applications/calibre.app/Contents/MacOS/ebook-convert"
NS_X = {"x": XHTML_NS}
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
LEAF_BLOCKS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6", "p", "figcaption"})
CONTAINER_BLOCKS = frozenset({"li", "blockquote", "td", "th", "dd", "dt", "ul", "ol"})
ALL_BLOCK_TAGS = LEAF_BLOCKS | CONTAINER_BLOCKS
SKIP_SUBTREE_TAGS = frozenset({"script", "style", "svg", "nav"})


def _percent_decode(text: str) -> str:
    return re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), text)


def _single_line_preview(text: str, limit: int = 60, from_end: bool = False) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    if from_end:
        return "..." + clean[-(limit - 3) :]
    return clean[: limit - 3] + "..."


def _collect_blocks(el) -> list[tuple[str, object]]:
    """Collect non-overlapping block elements in document reading order."""
    out = []
    if not isinstance(el.tag, str):
        return out
    tag = localname(el).lower()
    if tag in SKIP_SUBTREE_TAGS:
        return out
    if tag in LEAF_BLOCKS:
        out.append((tag, el))
        return out
    if tag in CONTAINER_BLOCKS:
        has_nested_block = any(
            isinstance(d.tag, str) and localname(d).lower() in ALL_BLOCK_TAGS
            for d in el.iterdescendants()
        )
        if not has_nested_block:
            out.append((tag, el))
            return out
    for ch in el:
        out.extend(_collect_blocks(ch))
    return out


def _has_vi_lang(el, body) -> bool:
    cur = el
    while cur is not None:
        if cur.get("lang") == "vi" or cur.get("{http://www.w3.org/XML/1998/namespace}lang") == "vi":
            return True
        if cur is body:
            break
        cur = cur.getparent()
    return False


def _resolve_spine_and_ncx(zf: zipfile.ZipFile, namelist: set[str]) -> tuple[list[str], list[str]]:
    html_fallback = sorted(n for n in namelist if n.endswith((".xhtml", ".html", ".htm")))
    ncx_fallback = sorted(n for n in namelist if n.endswith(".ncx"))

    opf_path = None
    if "META-INF/container.xml" in namelist:
        try:
            c_root = parse_xml_safe(zf.read("META-INF/container.xml"))
            for el in c_root.iter():
                if isinstance(el.tag, str) and localname(el) == "rootfile":
                    fp = _percent_decode((el.get("full-path") or "").strip())
                    if fp in namelist:
                        opf_path = fp
                        break
        except Exception:
            pass

    if not opf_path:
        opfs = sorted(n for n in namelist if n.endswith(".opf"))
        opf_path = opfs[0] if opfs else None

    if not opf_path:
        return html_fallback, ncx_fallback

    try:
        opf_root = parse_xml_safe(zf.read(opf_path))
    except Exception:
        return html_fallback, ncx_fallback

    opf_dir = posixpath.dirname(opf_path)
    manifest = {}
    ncx_files = []
    for el in opf_root.iter():
        if not isinstance(el.tag, str):
            continue
        if localname(el) == "item":
            item_id = el.get("id")
            href = _percent_decode((el.get("href") or "").split("#", 1)[0].strip())
            if not item_id or not href:
                continue
            resolved = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else posixpath.normpath(href)
            if resolved in namelist:
                manifest[item_id] = resolved
                if (el.get("media-type") or "").strip() == "application/x-dtbncx+xml" or resolved.endswith(".ncx"):
                    ncx_files.append(resolved)

    spine_files = []
    seen = set()
    for el in opf_root.iter():
        if isinstance(el.tag, str) and localname(el) == "itemref":
            idref = el.get("idref")
            target = manifest.get(idref)
            if target and target.endswith((".xhtml", ".html", ".htm")) and target not in seen:
                spine_files.append(target)
                seen.add(target)

    return (spine_files or html_fallback), (ncx_files or ncx_fallback)


def _extract_toc(zf: zipfile.ZipFile, ncx_files: list[str], spine_files: list[str]) -> list[dict]:
    entries = []
    if ncx_files:
        try:
            ncx_root = parse_xml_safe(zf.read(ncx_files[0]))
            nav_map = ncx_root.find(f"{{{NCX_NS}}}navMap")
            if nav_map is not None:
                def walk_np(node, depth: int):
                    for np in node.findall(f"{{{NCX_NS}}}navPoint"):
                        lbl_el = np.find(f"{{{NCX_NS}}}navLabel/{{{NCX_NS}}}text")
                        lbl = " ".join("".join(lbl_el.itertext()).split()) if lbl_el is not None else ""
                        if lbl:
                            entries.append({"depth": depth, "label": lbl})
                        walk_np(np, depth + 1)

                walk_np(nav_map, 1)
        except Exception:
            pass

    if entries:
        return entries

    # Fallback: EPUB3 <nav epub:type="toc">
    for sp in spine_files:
        try:
            root = parse_xml_safe(zf.read(sp))
        except Exception:
            continue
        for el in root.iter():
            if not isinstance(el.tag, str) or localname(el) != "nav":
                continue
            epub_type = (el.get("{http://www.idpf.org/2007/ops}type") or el.get("type") or "").lower()
            if "toc" in epub_type or el.get("role") == "doc-toc":
                for a in el.iter():
                    if isinstance(a.tag, str) and localname(a) == "a":
                        lbl = " ".join("".join(a.itertext()).split())
                        if lbl:
                            entries.append({"depth": 1, "label": lbl})
                if entries:
                    return entries
    return entries


def extract_epub_model(epub_path: str, role: str, mode: str = "only") -> dict:
    """Extract structural, numeric, punctuation, and TOC metrics from an EPUB without retaining prose."""
    chapters = []
    all_block_lengths = []
    years_and_pcts = set()
    sequence_gaps = []
    abrupt_endings = []
    quote_imbalanced_chapters = []
    total_chars = 0
    total_blocks = 0
    total_headings = 0
    total_imgs = 0
    total_tables = 0
    total_questions = 0
    total_exclamations = 0
    long_prose_count = 0

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        namelist = set(zf.namelist())
        spine_files, ncx_files = _resolve_spine_and_ncx(zf, namelist)
        toc_entries = _extract_toc(zf, ncx_files, spine_files)

        for fname in spine_files:
            try:
                root = parse_xml_safe(zf.read(fname))
            except Exception:
                continue
            body = root.find("./x:body", namespaces=NS_X)
            if body is None:
                continue

            blocks = _collect_blocks(body)
            ch_chars = 0
            ch_blocks = 0
            ch_open_q = 0
            ch_close_q = 0
            toc_items_in_file = 0
            seq_candidates = []

            ch_imgs = sum(1 for el in body.iter() if isinstance(el.tag, str) and localname(el) in ("img", "image"))
            ch_tables = sum(1 for el in body.iter() if isinstance(el.tag, str) and localname(el) == "table")
            total_imgs += ch_imgs
            total_tables += ch_tables

            b_idx = 0
            for tag, el in blocks:
                if role == "translated" and mode == "bilingual" and not _has_vi_lang(el, body):
                    continue
                txt = " ".join("".join(el.itertext()).split())
                if not txt:
                    continue

                cls = (el.get("class") or "").lower()
                if "toc-" in cls:
                    toc_items_in_file += 1

                ch_blocks += 1
                total_blocks += 1
                t_len = len(txt)
                ch_chars += t_len
                total_chars += t_len
                all_block_lengths.append(t_len)

                if tag in ("h1", "h2", "h3", "h4", "h5", "h6") or "heading" in cls or "subheading" in cls:
                    total_headings += 1

                total_questions += txt.count("?")
                total_exclamations += txt.count("!")
                ch_open_q += txt.count("“")
                ch_close_q += txt.count("”")

                for y in re.findall(r"\b(?:18|19|20)\d{2}\b", txt):
                    years_and_pcts.add(y)
                for pct in re.findall(r"\b\d+(?:[.,]\d+)?\s*%", txt):
                    years_and_pcts.add(re.sub(r"\s+", "", pct).replace(",", "."))

                m_seq = re.match(r"^(\d{1,2})\.\s+\S", txt)
                if m_seq and "toc-" not in cls:
                    seq_candidates.append((b_idx, int(m_seq.group(1))))

                if role == "translated" and tag == "p" and t_len >= 120:
                    if not any(k in cls for k in ("toc", "heading", "subheading", "list-", "caption", "glossary")):
                        if not re.search(r"https?://\S+$", txt):
                            long_prose_count += 1
                            ends_ok = (
                                txt.endswith((".", "?", "!", "…", ":", ";", "”", '"', "’", ")", "]", "}"))
                                or txt[-1].isdigit()
                                or bool(re.search(r"[A-ZĐ]{2,}$", txt))
                            )
                            if not ends_ok:
                                abrupt_endings.append({"chapter": fname, "ending": _single_line_preview(txt, 45, from_end=True)})

                b_idx += 1

            # Check list sequence gaps inside non-TOC chapters
            if toc_items_in_file < 5 and len(seq_candidates) >= 2:
                for k in range(1, len(seq_candidates)):
                    prev_idx, prev_n = seq_candidates[k - 1]
                    curr_idx, curr_n = seq_candidates[k]
                    if (curr_idx - prev_idx) <= 4 and curr_n > prev_n and 1 < (curr_n - prev_n) <= 3:
                        sequence_gaps.append({"chapter": fname, "from": prev_n, "to": curr_n})

            if abs(ch_open_q - ch_close_q) >= 4:
                quote_imbalanced_chapters.append({"chapter": fname, "open": ch_open_q, "close": ch_close_q})

            chapters.append({
                "file": fname,
                "chars": ch_chars,
                "blocks": ch_blocks,
                "imgs": ch_imgs,
            })

    return {
        "toc": toc_entries,
        "chapters": chapters,
        "block_lengths": all_block_lengths,
        "total_chars": total_chars,
        "total_blocks": total_blocks,
        "total_headings": total_headings,
        "img_count": total_imgs,
        "table_count": total_tables,
        "question_marks": total_questions,
        "exclamation_marks": total_exclamations,
        "years_and_pcts_set": years_and_pcts,
        "sequence_gaps": sequence_gaps,
        "abrupt_endings": abrupt_endings,
        "long_prose_count": long_prose_count,
        "quote_imbalanced_chapters": quote_imbalanced_chapters,
    }


def _compute_segment_flow(src: dict, trn: dict) -> tuple[list[dict], list[dict]]:
    truncated = []
    bloated = []

    if len(src["chapters"]) == len(trn["chapters"]) and len(src["chapters"]) > 0:
        for sc, tc in zip(src["chapters"], trn["chapters"]):
            if sc["chars"] < 500:
                continue
            ratio = round(tc["chars"] / sc["chars"], 3)
            entry = {"src_file": sc["file"], "trn_file": tc["file"], "src_chars": sc["chars"], "trn_chars": tc["chars"], "ratio": ratio}
            if ratio < 0.48:
                truncated.append(entry)
            elif ratio > 2.30:
                bloated.append(entry)
        return truncated, bloated

    # Align proportionally across text blocks when file split boundaries differ between PDF and EPUB
    sb = src["block_lengths"]
    tb = trn["block_lengths"]
    if sb and tb:
        n_segs = min(10, len(sb), len(tb))
        for k in range(n_segs):
            s_sum = sum(sb[int(k * len(sb) / n_segs) : int((k + 1) * len(sb) / n_segs)])
            t_sum = sum(tb[int(k * len(tb) / n_segs) : int((k + 1) * len(tb) / n_segs)])
            if s_sum < 500:
                continue
            ratio = round(t_sum / s_sum, 3)
            entry = {"segment": k + 1, "src_chars": s_sum, "trn_chars": t_sum, "ratio": ratio}
            if ratio < 0.48:
                truncated.append(entry)
            elif ratio > 2.30:
                bloated.append(entry)
    return truncated, bloated


def compare_books(source_path: str, translated_path: str, mode: str = "only") -> dict:
    """Compare original EPUB/PDF against translated EPUB across TOC, flow, numbering, and punctuation parity."""
    if not os.path.exists(source_path):
        raise FileNotFoundError(f"Source book not found: {source_path}")
    if not os.path.exists(translated_path):
        raise FileNotFoundError(f"Translated EPUB not found: {translated_path}")

    converted_tmp_dir = None
    src_epub = source_path
    try:
        if source_path.lower().endswith(".pdf"):
            if not os.path.exists(EBOOK_CONVERT):
                raise FileNotFoundError(f"Calibre ebook-convert not found at {EBOOK_CONVERT}")
            converted_tmp_dir = tempfile.TemporaryDirectory(prefix="ebook_vn_src_")
            src_epub = os.path.join(converted_tmp_dir.name, "source_converted.epub")
            res = subprocess.run(
                [EBOOK_CONVERT, source_path, src_epub],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=180,
                check=False,
            )
            if res.returncode != 0 or not os.path.exists(src_epub):
                err_tail = res.stderr.decode("utf-8", errors="ignore")[-300:]
                raise RuntimeError(f"ebook-convert failed on source PDF: {err_tail}")

        src = extract_epub_model(src_epub, role="source", mode="only")
        trn = extract_epub_model(translated_path, role="translated", mode=mode)
    finally:
        if converted_tmp_dir is not None:
            converted_tmp_dir.cleanup()

    # 1. TOC parity
    src_n = len(src["toc"])
    trn_n = len(trn["toc"])
    untranslated_toc = []
    for entry in trn["toc"]:
        lbl = entry["label"]
        ascii_words = re.findall(r"\b[A-Za-z]{4,}\b", lbl)
        has_vi_diacritics = bool(re.search(r"[àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵÀ-ỸĐ]", lbl))
        if len(ascii_words) >= 4 and not has_vi_diacritics:
            untranslated_toc.append(_single_line_preview(lbl, 55))
    toc_ok = True if src_n == 0 else (trn_n >= max(1, int(src_n * 0.80)) and (len(untranslated_toc) / max(1, trn_n)) <= 0.25)

    # 2. Flow & paragraph completeness
    book_char_ratio = round(trn["total_chars"] / max(1, src["total_chars"]), 3)
    truncated_chapters, bloated_chapters = _compute_segment_flow(src, trn)
    flow_ok = (
        0.65 <= book_char_ratio <= 1.85
        and len(truncated_chapters) == 0
        and (src["img_count"] < 3 or trn["img_count"] > 0)
    )

    # 3. Numbering & numeric parity
    src_nums = src["years_and_pcts_set"]
    trn_nums = trn["years_and_pcts_set"]
    token_recall = round(len(src_nums & trn_nums) / len(src_nums), 3) if len(src_nums) >= 5 else 1.0
    missing_sample = sorted(src_nums - trn_nums)[:8]
    excess_seq_gaps = max(0, len(trn["sequence_gaps"]) - len(src["sequence_gaps"]))
    numbering_ok = token_recall >= 0.75 and excess_seq_gaps <= 2

    # 4. Punctuation & dialogue parity
    abrupt_rate = round(len(trn["abrupt_endings"]) / max(1, trn["long_prose_count"]), 4)
    q_retention = round(trn["question_marks"] / src["question_marks"], 3) if src["question_marks"] >= 10 else 1.0
    punct_ok = abrupt_rate <= 0.05 and q_retention >= 0.60

    checks = {
        "toc_parity": {
            "ok": toc_ok,
            "source_toc_entries": src_n,
            "translated_toc_entries": trn_n,
            "untranslated_toc_count": len(untranslated_toc),
            "untranslated_samples": untranslated_toc[:5],
        },
        "flow_completeness": {
            "ok": flow_ok,
            "source_chars": src["total_chars"],
            "translated_chars": trn["total_chars"],
            "book_char_ratio": book_char_ratio,
            "source_blocks": src["total_blocks"],
            "translated_blocks": trn["total_blocks"],
            "source_images": src["img_count"],
            "translated_images": trn["img_count"],
            "truncated_chapters": truncated_chapters[:5],
            "bloated_chapters": bloated_chapters[:5],
        },
        "numbering_and_data_parity": {
            "ok": numbering_ok,
            "source_year_pct_tokens": len(src_nums),
            "token_recall": token_recall,
            "missing_token_samples": missing_sample,
            "sequence_gaps_count": len(trn["sequence_gaps"]),
            "sequence_gap_samples": trn["sequence_gaps"][:5],
        },
        "punctuation_and_dialogue_parity": {
            "ok": punct_ok,
            "long_prose_count": trn["long_prose_count"],
            "abrupt_endings_count": len(trn["abrupt_endings"]),
            "abrupt_rate": abrupt_rate,
            "abrupt_samples": trn["abrupt_endings"][:5],
            "source_questions": src["question_marks"],
            "translated_questions": trn["question_marks"],
            "question_retention": q_retention,
            "quote_imbalanced_chapters": trn["quote_imbalanced_chapters"][:5],
        },
    }

    return {
        "source": source_path,
        "translated": translated_path,
        "mode": mode,
        "checks": checks,
        "passed": all(c["ok"] for c in checks.values()),
    }


def main():
    parser = argparse.ArgumentParser(description="Offline parity comparison between source EPUB/PDF and translated Vietnamese EPUB.")
    parser.add_argument("--source", required=True, help="Path to original English EPUB or PDF.")
    parser.add_argument("--translated", required=True, help="Path to translated Vietnamese EPUB.")
    parser.add_argument("--mode", choices=("only", "bilingual"), default="only", help="Translated edition mode.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if parity check fails.")
    parser.add_argument("--json", action="store_true", help="Print JSON parity report.")
    args = parser.parse_args()

    res = compare_books(args.source, args.translated, mode=args.mode)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("PARITY_PASSED:" if res["passed"] else "PARITY_FAILED:", json.dumps(res, ensure_ascii=False))
    if args.strict and not res["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
