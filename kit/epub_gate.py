"""Deterministic 7-gate security, integrity, layout, and TOC verifier for Vietnamese EPUBs."""

import argparse
import io
import json
import os
import re
import sys
import zipfile
from PIL import Image

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.fix_toc import inspect_and_repair_toc
from kit.heal_images import ink_spans, resolve_img_path, spans_overlap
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


def run_epub_gate(epub_path: str, mode: str = "only") -> dict:
    if not os.path.exists(epub_path):
        raise FileNotFoundError(f"EPUB not found: {epub_path}")

    digest = sha256_file(epub_path)
    xml_errors = []
    threats = []
    raw_placeholders = 0
    total_paras = 0
    vi_paras = 0
    en_prose_paras = []
    mega_blobs = []
    sliced_pairs = []
    img_meta_cache = {}

    with zipfile.ZipFile(epub_path, "r") as zf:
        validate_zip_members(zf)
        namelist = set(zf.namelist())

        def get_meta(zp):
            if zp not in img_meta_cache:
                im = Image.open(io.BytesIO(zf.read(zp)))
                img_meta_cache[zp] = ink_spans(im)
            return img_meta_cache[zp]

        for name in sorted(namelist):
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

                    # Check sliced image strips
                    ch = list(el)
                    for k in range(len(ch) - 1):
                        if isinstance(ch[k].tag, str) and isinstance(ch[k + 1].tag, str) and localname(ch[k]) == "img" and localname(ch[k + 1]) == "img":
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
                    if p.get("lang") == "vi":
                        vi_paras += 1
                        br_count = len(p.findall(f".//{{{XHTML_NS}}}br"))
                        if br_count >= 4 and len(txt) >= 500:
                            mega_blobs.append({"file": name, "br_count": br_count, "len": len(txt), "preview": txt[:80]})
                    elif mode == "only":
                        no_urls = re.sub(r"https?://\S+", "", txt)
                        alpha_words = re.findall(r"\b[A-Za-z]{4,}\b", no_urls)
                        if len(alpha_words) >= 5:
                            en_prose_paras.append({"file": name, "preview": txt[:90]})

    toc_report = inspect_and_repair_toc(epub_path, repair_broken_anchors=False)
    en_ratio_ok = (len(en_prose_paras) <= 5) or (total_paras > 0 and (len(en_prose_paras) / total_paras) < 0.01)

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
            "ok": toc_report["passed"] and toc_report["ncx_files"] >= 1,
            "broken_ncx": toc_report["broken_ncx"][:5],
            "broken_html_links": toc_report["broken_html_links"][:5],
        },
    }

    passed = all(g["ok"] for g in gates.values())
    return {
        "epub": epub_path,
        "sha256": digest,
        "metrics": {"total_paras": total_paras, "vi_paras": vi_paras},
        "gates": gates,
        "passed": passed,
    }


def main():
    parser = argparse.ArgumentParser(description="Run 7-gate security & quality check on Vietnamese EPUB.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--mode", choices=("only", "bilingual"), default="only", help="Expected edition mode.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any gate fails.")
    parser.add_argument("--json", action="store_true", help="Print JSON report.")
    args = parser.parse_args()

    report = run_epub_gate(args.epub_path, mode=args.mode)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("GATE_PASSED:" if report["passed"] else "GATE_FAILED:", json.dumps(report, ensure_ascii=False))
    if args.strict and not report["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
