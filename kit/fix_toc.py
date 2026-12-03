"""Validate and repair EPUB toc.ncx and internal HTML TOC links and missing anchors."""

import argparse
import json
import os
import posixpath
import shutil
import sys
import zipfile
from lxml import etree

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from kit.security import XHTML_NS, localname, parse_xml_safe, validate_zip_members

NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"


def inspect_and_repair_toc(epub_path: str, repair_broken_anchors: bool = False) -> dict:
    tmp_path = epub_path + ".tocfix.tmp"
    repaired_ncx = []
    repaired_html_links = []
    broken_ncx = []
    broken_html_links = []

    with zipfile.ZipFile(epub_path, "r") as zin:
        validate_zip_members(zin)
        namelist = sorted(zin.namelist())
        html_map = {}
        id_map = {}
        for n in namelist:
            if n.endswith((".xhtml", ".html", ".htm")):
                r = parse_xml_safe(zin.read(n))
                html_map[n] = r
                id_map[n] = {el.get("id") for el in r.iter() if isinstance(el.tag, str) and el.get("id")}

        ncx_paths = [n for n in namelist if n.endswith("toc.ncx")]
        updated = {}

        for ncx_path in ncx_paths:
            ncx_root = parse_xml_safe(zin.read(ncx_path))
            ncx_dir = posixpath.dirname(ncx_path)
            ncx_changed = False
            if ncx_root.get("{http://www.w3.org/XML/1998/namespace}lang") != "vi":
                ncx_root.set("{http://www.w3.org/XML/1998/namespace}lang", "vi")
                ncx_changed = True

            for np in ncx_root.findall(f".//{{{NCX_NS}}}navPoint"):
                content_el = np.find(f"{{{NCX_NS}}}content")
                if content_el is None:
                    continue
                src = content_el.get("src") or ""
                fname, _, frag = src.partition("#")
                target_file = posixpath.normpath(posixpath.join(ncx_dir, fname)) if ncx_dir else posixpath.normpath(fname)
                lbl_el = np.find(f"{{{NCX_NS}}}navLabel/{{{NCX_NS}}}text")
                label = lbl_el.text if lbl_el is not None else ""

                if target_file not in html_map:
                    broken_ncx.append({"label": label, "src": src, "reason": "missing_file"})
                elif frag and frag not in id_map[target_file]:
                    if repair_broken_anchors:
                        content_el.set("src", fname)
                        repaired_ncx.append({"label": label, "old": src, "new": fname})
                        ncx_changed = True
                    else:
                        broken_ncx.append({"label": label, "src": src, "reason": "missing_anchor"})

            if repair_broken_anchors and ncx_changed:
                updated[ncx_path] = etree.tostring(ncx_root, encoding="utf-8", xml_declaration=True, pretty_print=True)

        # Check internal <a href="..."> links across HTML files
        for hname, root in html_map.items():
            hdir = posixpath.dirname(hname)
            hchanged = False
            for a in root.iter():
                if not isinstance(a.tag, str) or localname(a) != "a":
                    continue
                href = (a.get("href") or "").strip()
                if not href or href.startswith(("http://", "https://", "mailto:", "tel:")):
                    continue
                if href.startswith("#"):
                    frag = href[1:]
                    if frag and frag not in id_map[hname]:
                        broken_html_links.append({"file": hname, "href": href, "reason": "missing_local_anchor"})
                    continue
                fname, _, frag = href.partition("#")
                target_file = posixpath.normpath(posixpath.join(hdir, fname)) if hdir else posixpath.normpath(fname)
                if target_file not in html_map:
                    broken_html_links.append({"file": hname, "href": href, "reason": "missing_file"})
                elif frag and frag not in id_map[target_file]:
                    if repair_broken_anchors:
                        a.set("href", fname)
                        repaired_html_links.append({"file": hname, "old": href, "new": fname})
                        hchanged = True
                    else:
                        broken_html_links.append({"file": hname, "href": href, "reason": "missing_anchor"})
            if repair_broken_anchors and hchanged:
                updated[hname] = etree.tostring(root, encoding="utf-8", xml_declaration=True)

        if repair_broken_anchors and updated:
            with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    if item.filename in updated:
                        zout.writestr(item, updated[item.filename])
                    else:
                        zout.writestr(item, zin.read(item.filename))

    if repair_broken_anchors and updated:
        shutil.move(tmp_path, epub_path)

    return {
        "epub": epub_path,
        "ncx_files": len(ncx_paths),
        "broken_ncx": broken_ncx,
        "broken_html_links": broken_html_links,
        "repaired_ncx": repaired_ncx,
        "repaired_html_links": repaired_html_links,
        "passed": len(broken_ncx) == 0 and len(broken_html_links) == 0,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate and optionally repair EPUB TOC & internal anchor links.")
    parser.add_argument("epub_path", help="Path to target EPUB file.")
    parser.add_argument("--check", action="store_true", help="Check only (default).")
    parser.add_argument("--repair-broken-anchors", action="store_true", help="Strip unresolvable #fragment anchors when target HTML file exists.")
    parser.add_argument("--json", action="store_true", help="Output JSON report.")
    args = parser.parse_args()

    res = inspect_and_repair_toc(args.epub_path, repair_broken_anchors=args.repair_broken_anchors)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("TOC_OK:" if res["passed"] else "TOC_ISSUES:", json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res["passed"] else 1)


if __name__ == "__main__":
    main()
